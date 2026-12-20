import asyncio
import json
import logging
from collections import deque
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from openai import APITimeoutError, OpenAIError
from pydantic import Field, ValidationError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.agent.chat_input import input_message, latest_image_message, pack_input
from app.agent.graph import initial_input
from app.logging_config import REQUEST_ID
from app.middleware import get_request_id
from app.observability import langfuse_callbacks
from app.schemas import ChatRequest, ResumeRequest
from app.services import chat_images
from app.services.summary import is_summarizable
from app.tools.context import _USER_ID, _USER_ROLE

router = APIRouter(prefix='/api', tags=['chat'])
logger = logging.getLogger(__name__)


def _interrupt_values(snapshot):
    return [inter.value for task in snapshot.tasks for inter in task.interrupts
            if isinstance(inter.value, dict)]


async def _shared_stream(request, thread_id, lease, graph_input, seen_start):
    from app.services.coordination import coordinated_response
    settings = request.app.state.settings
    response = stream_graph(
        request.app.state.graph, graph_input, thread_id, request.app.state.checkpointer,
        seen_start=seen_start,
        runtime={'coordinator': request.app.state.coordinator},
        user_id=request.state.user_id, request_id=get_request_id(request),
        max_steps=settings.max_steps, run_timeout=settings.run_timeout_seconds,
        max_tool_calls=settings.max_tool_calls_per_run,
        user_role=getattr(request.state, 'role', None))
    return await coordinated_response(response, lease)


async def _shared_chat(session_id, message, request):
    coordinator = request.app.state.coordinator
    thread_id = f'u{request.state.user_id}:{session_id or uuid4().hex}'
    # Persist before trying the lock: busy requests and process crashes cannot lose accepted input.
    await coordinator.enqueue(thread_id, message)
    lease = await coordinator.acquire(thread_id)
    if lease is None:
        return {'queued': True, 'message': '已保存，将在当前任务的下一个检查点追加。'}
    try:
        graph = request.app.state.graph
        config = {'configurable': {'thread_id': thread_id}}
        snapshot = await graph.aget_state(config)
        if any(v.get('kind') == 'tool_approval' for v in _interrupt_values(snapshot)):
            await lease.close()
            return {'queued': True, 'message': '已保存，审批恢复后追加。'}
        # An interrupted/crashed run must finish before new input replaces its state.
        if snapshot.next:
            interrupts = _interrupt_values(snapshot)
            graph_input = (Command(resume={'new_input': None})
                           if any(v.get('kind') == 'input_checkpoint' for v in interrupts) else None)
        else:
            applied = list(snapshot.values.get('applied_input_ids', []))
            pending = await coordinator.pending(thread_id, applied)
            if snapshot.values.get('messages'):
                history = await _trim_history_with_summary(
                    snapshot.values['messages'], thread_id, request.state.user_id,
                    request.app.state.summary_manager, request.app.state.settings.history_window_size)
            else:
                history = initial_input(thread_id, pending[0][1])['messages'][:-1]
            graph_input = {
                'messages': [*history, *(input_message(content) for _, content in pending)],
                'applied_input_ids': [*applied, *(mid for mid, _ in pending)],
                'tool_calls_done': 0,
            }
        return await _shared_stream(request, thread_id, lease, graph_input,
                                    len(snapshot.values.get('events', [])))
    except BaseException:
        await lease.close()
        raise


async def _shared_resume(run_id, payload, request):
    if not run_id.startswith(f'u{request.state.user_id}:'):
        raise HTTPException(404, '运行不存在')
    coordinator = request.app.state.coordinator
    lease = await coordinator.acquire(run_id)
    if lease is None:
        raise HTTPException(409, '该会话正在执行，请稍后重试')
    try:
        graph = request.app.state.graph
        snapshot = await graph.aget_state({'configurable': {'thread_id': run_id}})
        if not snapshot.values:
            raise HTTPException(404, '运行不存在')
        decision = {'decision': payload.decision, 'approval_id': payload.approval_id}
        if payload.edited_args is not None:
            decision['edited_args'] = payload.edited_args
        matching = [v for v in _interrupt_values(snapshot)
                    if v.get('approval_id') == payload.approval_id]
        if not matching:
            # Only a previously accepted, identical decision can recover a post-resume crash.
            async with coordinator.db.engine.connect() as conn:
                from sqlalchemy import text
                saved = await conn.scalar(text('SELECT decision FROM agent_decisions '
                                               'WHERE thread_id=:thread AND approval_id=:approval'),
                                          {'thread': run_id, 'approval': payload.approval_id})
            if saved is None:
                raise HTTPException(409, '运行未等待此审批')
            await coordinator.decision(run_id, payload.approval_id, decision)
            if not snapshot.next:
                await lease.close()
                return {'completed': True, 'run_id': run_id}
            # A different approval may now be pending; never consume it with this decision.
            if any(v.get('kind') == 'tool_approval' for v in _interrupt_values(snapshot)):
                raise HTTPException(409, '该审批已处理，运行正在等待新的审批')
            graph_input = (Command(resume={'new_input': None})
                           if _interrupt_values(snapshot) else None)
        else:
            ttl = request.app.state.settings.approval_ttl_seconds
            created = matching[0].get('created_at')
            if ttl and created and payload.decision != 'reject':
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(created)).total_seconds()
                if age > ttl:
                    raise HTTPException(410, '审批已过期，请拒绝该操作或新建会话')
            await coordinator.decision(run_id, payload.approval_id, decision)
            graph_input = Command(resume=decision)
        return await _shared_stream(request, run_id, lease, graph_input,
                                    len(snapshot.values.get('events', [])))
    except BaseException:
        await lease.close()
        raise

# 模型生成期间的心跳文案（轮换，避免长时间"卡住"的观感）
HEARTBEAT_TEXT = ['正在思考…', '正在分析账单…', '正在组织回答…']

# 续轮输入的历史保留上限：防止单会话上下文无限增长导致模型超限
MAX_HISTORY_MESSAGES = 30


def get_runtime(app_state) -> dict:
    """获取某 thread 的运行时状态（单进程内存）：active=执行中 / pending=追加输入队列 /
    waiting_approval=审批挂起。检查点注入（执行中可追加任务）依赖它：
    用户在执行中发送的消息进 pending 队列，循环 runner 在每个输入检查点消费并注入。"""
    rt = getattr(app_state, 'thread_runtime', None)
    if rt is None:
        rt = {}
        app_state.thread_runtime = rt
    return rt


def _thread_runtime(app_state, thread_id: str) -> dict:
    rt = get_runtime(app_state)
    if thread_id not in rt:
        rt[thread_id] = {'active': False, 'pending': deque(), 'waiting_approval': False}
    return rt[thread_id]


def _release_runtime_lock(rt: dict, reason: str, *, request_id=None, thread_id=None) -> None:
    """异常/拒绝路径释放 thread 锁，避免会话永久假忙。

    active 只在 runner() 的 finally 里复位（chat.py 下方），而 runner 位于
    StreamingResponse 的生成器内部：端点在置位之后、SSE 流被迭代之前抛任何异常，
    那段 finally 都不会执行，锁就永久泄漏——此后该会话所有消息只进 pending 队列。
    本函数补上这段窗口的复位；幂等，正常结束时 runner 会再复位一次，无副作用。

    注意只清 active / waiting_approval，不动 pending：排队的用户消息仍需在下一轮合并。
    """
    if rt.get('active') or rt.get('waiting_approval'):
        logger.warning('runtime.lock_released', extra={
            'request_id': request_id, 'thread_id': thread_id, 'reason': reason,
        })
    rt['active'] = False
    rt['waiting_approval'] = False


def _repair_pairs(msgs):
    """工具调用配对修复：丢弃孤立的 ToolMessage 与未配对完整的 AI(tool_calls)，
    保证发给模型的每条 tool 消息都有前置 tool_calls、每个 tool_calls 都有对应响应。"""
    # pass1：丢弃开头/中间孤立的 ToolMessage（截断可能切掉其前置 AI(tool_calls)）
    pending = 0
    p1 = []
    for m in msgs:
        if isinstance(m, ToolMessage):
            if pending <= 0:
                continue
            p1.append(m)
            pending -= 1
        else:
            p1.append(m)
            calls = getattr(m, 'tool_calls', None) or []
            if calls:
                pending += len(calls)
    # pass2：丢弃未配对完整的 AI(tool_calls)（含其部分 Tool 段，避免残留孤儿），
    # 并裁剪多余的 Tool（OpenAI 要求每个 tool 消息响应一个 tool_call）
    result = []
    i = 0
    while i < len(p1):
        m = p1[i]
        calls = getattr(m, 'tool_calls', None) or []
        if not calls:
            result.append(m)
            i += 1
            continue
        j = i + 1
        while j < len(p1) and isinstance(p1[j], ToolMessage):
            j += 1
        responded = j - i - 1
        if responded < len(calls):
            i = j
            continue
        result.append(m)
        result.extend(p1[i + 1:i + 1 + len(calls)])
        i = j
    return result


def _trim_history(messages):
    """截断续轮输入的历史：清理异常消息（残缺流式 chunk、失败自愈提示），
    保留 System 前缀 + 最近 N 条，并修复截断产生的孤立工具消息，
    控制模型上下文规模与合法性。"""
    clean = []
    for m in messages:
        # 残缺的流式工具调用：tool_call_chunks 未解析成完整 tool_calls 且无后续结果 → 丢弃
        if isinstance(m, AIMessageChunk) and getattr(m, 'tool_call_chunks', None) \
                and not getattr(m, 'tool_calls', None):
            continue
        # 失败自愈提示（旧版本写入历史的污染）→ 丢弃
        if isinstance(m, SystemMessage) and '模型调用失败' in str(m.content):
            continue
        clean.append(m)
    # 截断：保留 System + 最近 N 条；首条 Human（初始任务目标）永不截断——
    # 任务型对话的目标一旦被截掉，模型后续会忘记最初目的（多步任务漂移）
    if len(clean) > MAX_HISTORY_MESSAGES:
        attached = latest_image_message(clean)
        first_human = next((m for m in clean if isinstance(m, HumanMessage)), None)
        if isinstance(clean[0], SystemMessage):
            tail = clean[-(MAX_HISTORY_MESSAGES - 1):]
            if first_human is not None and not any(m is first_human for m in tail):
                tail = [first_human, *tail[:MAX_HISTORY_MESSAGES - 2]]
            clean = [clean[0], *tail]
        else:
            clean = clean[-MAX_HISTORY_MESSAGES:]
        if attached is not None and not any(m is attached for m in clean):
            insert_at = 0
            if isinstance(clean[0], SystemMessage):
                insert_at = 2 if clean[1] is first_human else 1
            clean.insert(insert_at, attached)
    # 工具调用配对修复（截断与历史残缺都可能产生孤立/未配对消息）
    return _repair_pairs(clean)


async def _trim_history_with_summary(messages, thread_id, user_id, summary_manager,
                                     window_size):
    """滑动窗口 + 递进摘要的历史裁剪（替代 _trim_history 的升级版）。

    在原有「清理异常消息 + 保留 System + 最近 N 条 + 配对修复」基础上，
    把「被挤出窗口的普通文本消息」增量合并进对话摘要（不直接丢弃），
    摘要文本注入回 System 消息，使模型仍能感知早期上下文。

    - 只有「普通文本消息」（Human/AI 纯文本、无 tool_calls）参与摘要；
      工具调用、审批、系统事件等结构化消息不摘要（否则破坏幂等/恢复语义）。
    - 摘要只在消息数超窗口时增量更新；未超时零开销（不查库不写库）。
    - window_size <= 0 时退化为旧的全量截断（不启用摘要）。
    """
    if window_size is None or window_size <= 0:
        return _trim_history(messages)

    # 先做原有清理（丢弃残缺/污染消息）
    clean = []
    for m in messages:
        if isinstance(m, AIMessageChunk) and getattr(m, 'tool_call_chunks', None) \
                and not getattr(m, 'tool_calls', None):
            continue
        if isinstance(m, SystemMessage) and '模型调用失败' in str(m.content):
            continue
        clean.append(m)

    # 分离 System 前缀与正文；首条 Human 永不截断
    system_msgs = [m for m in clean if isinstance(m, SystemMessage)]
    body = [m for m in clean if not isinstance(m, SystemMessage)]
    first_human = next((m for m in body if isinstance(m, HumanMessage)), None)

    # 计算正文超出窗口的部分
    if len(body) > window_size:
        keep_from = len(body) - window_size
        attached = latest_image_message(body)
        evicted = body[:keep_from]
        protected = [m for m in evicted if m is first_human or m is attached]
        kept = [*protected, *body[keep_from:]]
        evicted = [m for m in evicted if m is not first_human and m is not attached]
        # 从被挤出的消息里挑出可摘要的文本消息
        summarizable = [str(m.content) for m in evicted if is_summarizable(m)]
        # 增量合并摘要（只在有可摘要消息时调用）
        summary_text = None
        if summarizable and summary_manager is not None:
            try:
                summary_text = await summary_manager.update(thread_id, user_id, summarizable)
            except Exception:
                summary_text = None
        # 重建 body = 摘要(注入 system) + 窗口内正文
        if summary_text:
            system_msgs = list(system_msgs)
            if system_msgs:
                system_msgs[0] = SystemMessage(
                    content=f'{system_msgs[0].content}\n\n【对话摘要】{summary_text}')
            else:
                system_msgs.insert(0, SystemMessage(content=f'【对话摘要】{summary_text}'))
        clean = [*system_msgs, *kept]
    else:
        clean = [*system_msgs, *body]

    return _repair_pairs(clean)


def _sse(run_id, event):
    return f"data: {json.dumps({'run_id': run_id, **event}, ensure_ascii=False)}\n\n"


def stream_graph(graph, graph_input, run_id, checkpointer, seen_start=0, max_steps=None,
                 runtime=None, run_timeout=None, max_tool_calls=None, user_id=None,
                 request_id=None, user_role=None):
    async def stream():
        # 工具层数据隔离的 ContextVar 必须在这里设置，而不是在端点里设置：
        # 端点里的 `finally: _USER_ID.reset()` 会在 stream() 真正开始迭代前就执行，
        # 导致 runner（asyncio.create_task 跑在独立上下文）读到 None，工具抛 NO_USER。
        # request_id 同理：流式响应在独立 task 里跑，显式 set 保证整条流的所有日志
        # （含 runner 子任务）都能自动带上本次请求的 rid。
        token = _USER_ID.set(user_id) if user_id is not None else None
        role_token = _USER_ROLE.set(user_role) if user_role is not None else None
        rid_token = REQUEST_ID.set(request_id) if request_id else None
        try:
            yield_from = _stream_body()
            async for item in yield_from:
                yield item
        finally:
            if rid_token is not None:
                REQUEST_ID.reset(rid_token)
            if role_token is not None:
                _USER_ROLE.reset(role_token)
            if token is not None:
                _USER_ID.reset(token)

    async def _stream_body():
        queue: asyncio.Queue = asyncio.Queue()
        stop = asyncio.Event()

        # 流式出口：agent 节点内 astream 的 token 增量经此实时入队
        async def stream_sink(text: str) -> None:
            queue.put_nowait(_sse(run_id, {'type': 'stream', 'payload': {'delta': text}}))

        config = {'configurable': {'thread_id': run_id, 'stream_sink': stream_sink}}
        # Langfuse 追踪：每次请求新建 handler，把 request_id 作为 trace_id，
        # LangGraph 会自动沿调用链下传给每个节点内的 LLM 与工具调用，无需逐节点埋点。
        # 未启用时是空列表，此时干脆不写这个键，避免给 langgraph 传空 callbacks。
        callbacks = langfuse_callbacks(request_id)
        if callbacks:
            config['callbacks'] = callbacks
        # 同一会话的多轮请求（含审批 resume）归到同一个 Langfuse session：
        # trace_id 看「这一轮」，session_id 看「整个聊天窗口」。
        session_meta = {'langfuse_session_id': run_id}
        if user_id is not None:
            session_meta['langfuse_user_id'] = f'u{user_id}'
        config['metadata'] = session_meta
        # 步数护栏：langgraph 1.x 在运行时通过 config 传 recursion_limit，
        # 超限抛 GraphRecursionError（下方转友好 final），防止模型陷入工具循环停不下来
        if max_steps:
            config['recursion_limit'] = max_steps
        # 工具调用次数硬护栏（成本护栏）：经 configurable 传给 agent 节点，
        # 由 state.tool_calls_done 跨段/跨审批累计检查（子图内循环不产生顶层事件推送，
        # 不能在 runner 层仅靠事件计数）
        if max_tool_calls:
            config['configurable']['max_tool_calls'] = max_tool_calls

        # 心跳：模型思考/生成期间每 2.5s 推一条 progress，让前端始终有反馈
        async def heartbeat():
            i = 0
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2.5)
                    return
                except asyncio.TimeoutError:
                    if not stop.is_set():
                        queue.put_nowait(_sse(run_id, {'type': 'progress', 'payload': {
                            'text': HEARTBEAT_TEXT[i % len(HEARTBEAT_TEXT)],
                        }}))
                        i += 1

        # 图执行：循环段式 runner（检查点注入的核心）。
        # 一次 astream 跑到 interrupt 或 END 即为一"段"；段间处理 interrupt：
        # - tool_approval → 推 approval_created 后停住（等 /runs/{id}/resume，不再自动继续）
        # - input_checkpoint → 消费 thread pending 队列：有输入则 Command(resume=新输入) 继续
        #   （不重跑已完成步骤，checkpoint 保证历史在），无输入则 resume(None) 自动放行。
        # 因此「执行中追加任务」在下一轮即生效，同时仍满足串行写 checkpoint（无并发执行流）。
        # 运行时治理：
        # - run_timeout：整段 run 的墙钟时间上限（asyncio.timeout），超时推友好 final 安全停止
        #   （已完成步骤已 checkpoint 落盘，不丢进度）；
        # - max_tool_calls：工具调用硬上限（成本护栏），跨审批续跑用 thread_runtime 累计不重置。
        async def runner():
            seen = seen_start
            last_final = None
            current_input = graph_input
            loop_count = 0
            tool_calls_done = 0
            max_loops = max_steps if max_steps else 8

            async def run_segments():
                nonlocal seen, last_final, current_input, loop_count, tool_calls_done
                while True:
                    if loop_count >= max_loops:
                        queue.put_nowait(_sse(run_id, {'type': 'final', 'payload': {
                            'text': f'这次任务执行的步骤超过了上限（{max_loops} 轮），已安全停止。'
                                    '建议把任务拆小一点，或换一种更简洁的说法重试。',
                        }}))
                        return
                    interrupt_info = None
                    try:
                        async for chunk in graph.astream(current_input, config, stream_mode='updates'):
                            for node_name, payload in chunk.items():
                                if node_name == '__interrupt__':
                                    for item in payload:
                                        value = item.value
                                        if not isinstance(value, dict):
                                            continue
                                        kind = value.get('kind')
                                        if kind == 'tool_approval':
                                            interrupt_info = ('approval', value)
                                        elif kind == 'input_checkpoint':
                                            interrupt_info = ('input', value)
                                    continue
                                # updates 模式下节点返回完整累积 events，用全局 seen 去重推送增量；
                                # 注意无 events 的节点（approve/agent）不得把 seen 重置为 0
                                events = payload.get('events') or []
                                for event in events[seen:]:
                                    queue.put_nowait(_sse(run_id, event))
                                    # 工具调用次数护栏：优先用 thread_runtime 跨段累计
                                    # （审批续跑不重置），无 runtime（单测直调）退化局部计数
                                    if event.get('type') == 'tool_result':
                                        if runtime is not None:
                                            runtime['tool_calls'] = runtime.get('tool_calls', 0) + 1
                                        else:
                                            tool_calls_done += 1
                                if events:
                                    seen = len(events)
                                if payload.get('final') and payload['final'] != last_final:
                                    last_final = payload['final']
                                    queue.put_nowait(_sse(run_id, {'type': 'final',
                                                                   'payload': {'text': payload['final']}}))
                                calls_now = (runtime.get('tool_calls', 0)
                                             if runtime is not None else tool_calls_done)
                                if max_tool_calls and calls_now >= max_tool_calls:
                                    queue.put_nowait(_sse(run_id, {'type': 'final', 'payload': {
                                        'text': f'这次任务执行的工具调用次数超过了上限（{max_tool_calls} 次），'
                                                '已安全停止；继续提问会重新计数，也可以把任务拆小一点重试。',
                                    }}))
                                    return
                    except GraphRecursionError:
                        # 步数护栏触发：模型反复调用工具停不下来 → 转成友好 final，不当作崩溃
                        logger.warning('agent.recursion_limit', extra={
                            'request_id': request_id, 'run_id': run_id,
                        })
                        limit = max_steps if max_steps else '上限'
                        queue.put_nowait(_sse(run_id, {'type': 'final', 'payload': {
                            'text': f'这次任务执行的步骤超过了上限（{limit} 步），已安全停止。'
                                    '建议把任务拆小一点，或换一种更简洁的说法重试。',
                        }}))
                        return
                    except Exception as exc:
                        # 流式响应已开始推送，全局异常处理器无法再改写 HTTP 响应：
                        # 这里必须自己记完整堆栈，并把 rid 放进 error 事件让用户能报障。
                        logger.exception('agent.run_failed', extra={
                            'request_id': request_id, 'run_id': run_id,
                            'error_type': type(exc).__name__,
                        })
                        queue.put_nowait(_sse(run_id, {'type': 'error',
                                                       'payload': {'code': 'RUN_FAILED',
                                                                   'error': str(exc),
                                                                   'request_id': request_id}}))
                        return
                    if interrupt_info is None:
                        return  # 图自然跑到 END
                    kind, value = interrupt_info
                    if kind == 'approval':
                        if runtime is not None:
                            runtime['waiting_approval'] = True  # 保持 active，等 resume 端点接管
                        event = {'type': 'approval_created', 'payload': {
                            'approval_id': value['approval_id'], 'tool': value['tool'],
                            'args': value['args'], 'message': value['message'],
                        }}
                        queue.put_nowait(_sse(run_id, event))
                        return  # 本轮 SSE 结束；审批期间用户新输入继续入队，resume 后注入
                    # input_checkpoint：消费追加输入队列，逐轮注入（Codex 风格执行中追加）
                    loop_count += 1
                    new_input = None
                    message_id = None
                    coordinator = runtime.get('coordinator') if runtime else None
                    if coordinator is not None:
                        snapshot = await graph.aget_state(config)
                        pending = await coordinator.pending(run_id, snapshot.values.get('applied_input_ids', []))
                        if pending:
                            message_id, new_input = pending[0]
                    if runtime is not None and runtime.get('pending'):
                        new_input = runtime['pending'].popleft()
                    current_input = Command(resume={'new_input': new_input, 'message_id': message_id})

            try:
                if run_timeout:
                    async with asyncio.timeout(run_timeout):
                        await run_segments()
                else:
                    await run_segments()
            except TimeoutError:
                # run 墙钟超时：已完成步骤已 checkpoint 落盘，推友好 final 而非崩溃
                logger.warning('agent.run_timeout', extra={
                    'request_id': request_id, 'run_id': run_id,
                })
                queue.put_nowait(_sse(run_id, {'type': 'final', 'payload': {
                    'text': f'这次任务执行超过了时间上限（{run_timeout} 秒），已安全停止；'
                            '已完成部分已保存，可继续追加提问或换个说法重试。',
                }}))
            finally:
                stop.set()
                queue.put_nowait('__DONE__')
                # 释放 thread 运行时状态：审批挂起时保持 active（用户输入继续入队，等 resume），
                # 否则释放，允许下一次 /chat 正常发起新 run
                if runtime is not None and not runtime.get('waiting_approval'):
                    runtime['active'] = False

        hb_task = asyncio.create_task(heartbeat())
        runner_task = asyncio.create_task(runner())
        try:
            while True:
                item = await queue.get()
                if item == '__DONE__':
                    break
                yield item
        finally:
            stop.set()
            await hb_task
            if not runner_task.done():
                runner_task.cancel()
            try:
                await runner_task
            except asyncio.CancelledError:
                pass
        yield 'data: [DONE]\n\n'

    return StreamingResponse(stream(), media_type='text/event-stream')


@router.post('/chat')
async def chat(payload: ChatRequest, request: Request):
    return await _submit_chat(payload.session_id, pack_input(payload.message), request)


class ImageChatFields(ChatRequest):
    message: str = Field(default='', max_length=4000)


class ImageBodyTooLarge(MultiPartException):
    pass


@router.post('/chat/images')
async def chat_with_images(request: Request):
    if request.headers.get('content-type', '').split(';', 1)[0].lower() != 'multipart/form-data':
        raise HTTPException(415, '图片消息必须使用 multipart/form-data')

    async def bounded_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > chat_images.MAX_TOTAL_IMAGE_BYTES + 32768:
                raise ImageBodyTooLarge('所有图片合计不能超过 16 MB')
            yield chunk

    parser = MultiPartParser(request.headers, bounded_stream(), max_files=chat_images.MAX_IMAGES,
                             max_fields=2, max_part_size=16384)
    try:
        async with asyncio.timeout(30):
            form = await parser.parse()
    except ImageBodyTooLarge as exc:
        raise HTTPException(413, exc.message) from None
    except (MultiPartException, MultipartParseError):
        raise HTTPException(422, '无效的图片消息，一次最多发送 3 张图片') from None
    except TimeoutError:
        raise HTTPException(408, '图片上传超时，请重试') from None

    image_urls = []
    try:
        try:
            fields = ImageChatFields.model_validate({key: value for key, value in form.items() if key != 'images'})
        except ValidationError:
            raise HTTPException(422, '消息文字或会话编号无效') from None
        files = form.getlist('images')
        if not files or any(not isinstance(file, UploadFile) for file in files):
            raise HTTPException(422, '请至少选择一张图片')
        if sum(file.size or 0 for file in files) > chat_images.MAX_TOTAL_IMAGE_BYTES:
            raise HTTPException(413, '所有图片合计不能超过 16 MB')
        for file in files:
            data = await file.read(chat_images.MAX_IMAGE_BYTES + 1)
            if len(data) > chat_images.MAX_IMAGE_BYTES:
                raise HTTPException(413, '单张图片不能超过 8 MB')
            try:
                image_urls.append(await asyncio.to_thread(chat_images.image_data_url, data))
            except ValueError as exc:
                raise HTTPException(415, str(exc)) from None
    finally:
        await form.close()

    try:
        async with asyncio.timeout(request.app.state.settings.vision_model_timeout_seconds):
            evidence = await chat_images.read_images(request.app.state.vision_model, fields.message, image_urls)
    except (TimeoutError, APITimeoutError):
        logger.warning('chat.image_read_timeout')
        raise HTTPException(504, '图片解析超时，请重试') from None
    except (OpenAIError, ValueError, TypeError) as exc:
        logger.warning('chat.image_read_failed', extra={'error_type': type(exc).__name__})
        raise HTTPException(502, '图片解析失败，请重试或检查视觉模型配置') from None
    return await _submit_chat(fields.session_id, pack_input(fields.message, evidence), request)


async def _submit_chat(session_id, message, request):
    """多轮会话：同一 session_id 复用 thread，消息追加进 checkpoint 历史实现上下文衔接；
    首轮注入 System+Human，续轮只追加 Human。
    执行中追加（检查点注入）：thread 正忙时新消息进入 pending 队列，返回 {queued:true}；
    循环 runner 在下个输入检查点把它注入并继续，无需重跑已完成步骤。
    多用户隔离：thread_id 前缀 user_id，且工具层经 _USER_ID 上下文按用户过滤数据。"""
    if getattr(request.app.state, 'coordinator', None) is not None:
        return await _shared_chat(session_id, message, request)
    user_id = request.state.user_id
    rid = get_request_id(request)
    # 会话/线程按用户隔离：即使不同用户碰巧用同一 session_id，checkpoint 与运行时也互不串扰
    raw_session = session_id or uuid4().hex
    thread_id = f'u{user_id}:{raw_session}'
    graph = request.app.state.graph
    rt = _thread_runtime(request.app.state, thread_id)
    if rt['active']:
        # 已有执行流在跑：入队，让当前 run 的 runner 在输入检查点消费（串行，不并发写 checkpoint）
        rt['pending'].append(message)
        return {'queued': True,
                'message': '已加入队列，将在当前任务的下一个检查点追加。'}
    rt['active'] = True
    rt['waiting_approval'] = False
    rt['tool_calls'] = 0  # 新 run 重置工具调用计数（审批续跑在 resume 端点保留，累计同一任务成本）
    # 置位后到 SSE 流启动前有一段 await 窗口（读 checkpoint、查摘要）。这里的任何异常
    # 都会让 runner() 的 finally 无法执行，必须自己释放锁，否则该 thread 永久假忙。
    # 用 BaseException 是为了连客户端断连的 CancelledError 也覆盖，然后原样抛出。
    try:
        config = {'configurable': {'thread_id': thread_id}}
        snapshot = await graph.aget_state(config)
        seen_start = 0
        if snapshot.values.get('messages'):
            # 续轮：显式携带历史（AgentState.messages 无 add_messages reducer，输入会整体替换而非追加）
            # 滑动窗口 + 递进摘要：窗口内保留最近 N 条，更早的文本消息压入摘要注入 system
            summary_manager = getattr(request.app.state, 'summary_manager', None)
            window_size = getattr(getattr(request.app.state, 'settings', None),
                                  'history_window_size', None)
            history = await _trim_history_with_summary(
                snapshot.values['messages'], thread_id, user_id, summary_manager, window_size)
            messages = [*history, input_message(message)]
            seen_start = len(snapshot.values.get('events', []))
        else:
            messages = initial_input(thread_id, message)['messages']
        # 合并上一轮 END 竞态残留的排队输入（时序上晚于最后一个输入检查点到达的消息）
        leftovers = list(rt['pending'])
        rt['pending'].clear()
        for text in leftovers:
            messages.append(input_message(text))
        # 新一轮用户提问 = 新任务：必须把工具调用计数归零。
        # tool_calls_done 是 AgentState 的持久字段（写在 checkpoint 里，子图计数也会回写主图），
        # 不重置会让「每次 run 上限 N 次」的护栏退化成「每个会话终身 N 次」：
        # 触顶后 agent 节点在调用模型前就返回上限提示，之后每一轮都立刻被拦，会话永久失效。
        # 审批 resume 端点刻意不重置：同一任务跨审批续跑仍累计成本（见 /runs/{id}/resume）。
        graph_input = {'messages': messages, 'tool_calls_done': 0}
        settings = getattr(request.app.state, 'settings', None)
        return stream_graph(graph, graph_input, thread_id, request.app.state.checkpointer,
                            seen_start=seen_start, runtime=rt, user_id=user_id,
                            max_steps=getattr(settings, 'max_steps', None),
                            run_timeout=getattr(settings, 'run_timeout_seconds', None),
                            max_tool_calls=getattr(settings, 'max_tool_calls_per_run', None),
                            request_id=rid, user_role=getattr(request.state, 'role', None))
    except BaseException:  # noqa: BLE001 - 释放锁后必须原样抛出，不能吞异常
        _release_runtime_lock(rt, 'chat_setup_failed', request_id=rid, thread_id=thread_id)
        raise


@router.post('/runs/{run_id}/resume')
async def resume(run_id: str, payload: ResumeRequest, request: Request):
    if getattr(request.app.state, 'coordinator', None) is not None:
        return await _shared_resume(run_id, payload, request)
    user_id = request.state.user_id
    rid = get_request_id(request)
    # 审批 run 的 thread_id 由 chat 端点以 `u{user_id}:` 前缀生成，此处强制校验归属，
    # 防止用户 A 通过伪造 run_id 恢复/干扰用户 B 的挂起审批。
    expected_prefix = f'u{user_id}:'
    if not run_id.startswith(expected_prefix):
        raise HTTPException(404, '运行不存在')
    graph = request.app.state.graph
    config = {'configurable': {'thread_id': run_id}}
    try:
        snapshot = await graph.aget_state(config)
    except BaseException:  # noqa: BLE001 - 读 checkpoint 失败也要释放审批锁
        _release_runtime_lock(_thread_runtime(request.app.state, run_id),
                              'resume_read_failed', request_id=rid, thread_id=run_id)
        raise
    if not snapshot.values:
        # 运行已不存在：没有 resume 会来接管，锁必须在这里释放
        _release_runtime_lock(_thread_runtime(request.app.state, run_id),
                              'resume_run_missing', request_id=rid, thread_id=run_id)
        raise HTTPException(404, '运行不存在')
    pending = False
    created_at = None
    for task in snapshot.tasks:
        for inter in task.interrupts:
            value = inter.value
            if isinstance(value, dict) and value.get('approval_id') == payload.approval_id:
                pending = True
                created_at = value.get('created_at')
    if not pending:
        # 刻意不解锁：可能是 approval_id 传错，运行仍在等待另一个审批，
        # 解锁会让新 /chat 撞上 checkpoint 里未决的 interrupt，用户也无法用正确 id 重试。
        raise HTTPException(409, '运行未等待此审批')
    settings = getattr(request.app.state, 'settings', None)
    # 审批 TTL：审批创建后超过 approval_ttl_seconds 未处理视为过期，拒绝恢复并提示重新发起
    ttl = getattr(settings, 'approval_ttl_seconds', None)
    if ttl and created_at:
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(created_at)).total_seconds()
        except (ValueError, TypeError):
            age = 0
        if age > ttl:
            # 过期审批绝不允许 approve（防止延迟执行写操作）。但允许 reject 放行：
            # 让 graph 走完挂起节点，由 runner 的 finally 正常复位 active。
            # 不能只在 410 时释放 runtime 锁——checkpoint 里的 interrupt 仍在，
            # 下一条 /chat 会立刻撞上未决 interrupt 重抛 __interrupt__，模型根本不执行，
            # 变成「解锁了却仍用不了」的假恢复（已用最小 LangGraph 图实测）。
            if payload.decision != 'reject':
                raise HTTPException(
                    410, f'审批已过期（超过 {ttl} 秒）：请点「拒绝」放弃该操作，或新建会话')
            logger.info('runtime.expired_approval_rejected', extra={
                'request_id': rid, 'thread_id': run_id,
            })
    decision = {'decision': payload.decision, 'approval_id': payload.approval_id}
    if payload.edited_args is not None:
        decision['edited_args'] = payload.edited_args
    seen_start = len(snapshot.values.get('events', [])) if snapshot.values else 0
    # 审批期间用户追加的输入在 pending 队列里，resume 后由循环 runner 在下一检查点注入
    rt = _thread_runtime(request.app.state, run_id)
    rt['active'] = True
    rt['waiting_approval'] = False
    # 注意：不重置 rt['tool_calls']——审批续跑与同一任务累计成本，工具调用次数护栏跨段生效
    try:
        return stream_graph(graph, Command(resume=decision), run_id,
                            request.app.state.checkpointer,
                            seen_start=seen_start, runtime=rt, user_id=user_id,
                            max_steps=getattr(settings, 'max_steps', None),
                            run_timeout=getattr(settings, 'run_timeout_seconds', None),
                            max_tool_calls=getattr(settings, 'max_tool_calls_per_run', None),
                            request_id=rid, user_role=getattr(request.state, 'role', None))
    except BaseException:  # noqa: BLE001 - 同上，置位后流启动前的窗口
        _release_runtime_lock(rt, 'resume_setup_failed', request_id=rid, thread_id=run_id)
        raise
