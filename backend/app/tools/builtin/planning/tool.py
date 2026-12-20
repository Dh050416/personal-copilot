"""Chat tools for the planning closed loop (acquired by the personal subgraph)."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import HTTPException
from langchain_core.tools import tool
from pydantic import Field

from app.agent.planning_graph import run_planning_graph
from app.errors import ToolError
from app.personal_schemas import Input, PositiveId
from app.planning_schemas import (
    Category,
    PlanDraft,
    PlanList,
    PlanRevisionView,
    PlanView,
    PreferenceList,
    PreferenceView,
    Requirement,
)
from app.services.planning import planner, preferences, tracker
from app.tools.builtin.personal.tool import write_personal
from app.tools.context import current_user_id


class GeneratePlanArgs(Input):
    raw_input: Annotated[str, Field(min_length=2, max_length=2000)]
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = 'Asia/Shanghai'
    goal_id: PositiveId | None = None


class ListPlansArgs(Input):
    status: Literal['draft', 'active', 'completed', 'archived'] | None = None
    limit: Annotated[int, Field(ge=1, le=20)] = 10


class PlanIdArgs(Input):
    plan_id: PositiveId


class ActivatePlanArgs(Input):
    plan_id: PositiveId
    version: Annotated[int, Field(ge=1)]


class ReplanArgs(Input):
    plan_id: PositiveId
    hint: Annotated[str, Field(max_length=500)] | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class ApplyReplanArgs(Input):
    plan_id: PositiveId
    revision_id: PositiveId
    plan_version: Annotated[int, Field(ge=1)] | None = None


class ListPreferencesArgs(Input):
    limit: Annotated[int, Field(ge=1, le=50)] = 20


class SavePreferenceArgs(Input):
    category: Category = 'other'
    content: Annotated[str, Field(min_length=1, max_length=400)]


def _planning_error(exc: HTTPException) -> ToolError:
    return ToolError('PLANNING_FAILED', str(exc.detail), stage='business', retryable=False)


def _resolve_model(planning_model):
    if callable(planning_model):
        return planning_model()
    return planning_model


def build_planning_tools(db, embedding_client=None, *, planning_model=None, runtime=None):
    def ensure_enabled():
        if runtime is not None and not runtime.get('planning_enabled', True):
            raise ToolError('PLANNING_DISABLED', '智能规划功能已关闭，请联系管理员', stage='policy')

    @tool('generate_plan', args_schema=GeneratePlanArgs, response_format='content_and_artifact')
    async def generate_plan(**kwargs):
        """根据用户的一整段自然语言事务需求生成规划草案：需求理解→偏好召回→任务树拆解。

        只生成草案（status=draft），不创建任务；向用户展示草案，确认后用 activate_plan 并带上 version。
        raw_input 必须保留用户原始需求（目标、截止时间、可用时间与限制）。
        """
        ensure_enabled()
        args = GeneratePlanArgs.model_validate(kwargs)
        user_id = current_user_id()
        try:
            state = await run_planning_graph(
                db, embedding_client, _resolve_model(planning_model),
                user_id=user_id, raw_input=args.raw_input, timezone=args.timezone,
            )
            requirement = Requirement.model_validate(state['requirement'])
            draft = PlanDraft.model_validate(state['plan_draft'])
            used = [
                {
                    'id': item.get('id'), 'category': item.get('category'),
                    'content': item.get('content'), 'similarity': item.get('similarity'),
                }
                for item in (state.get('preferences') or [])
            ]
            async with db.sessions.begin() as session:
                plan = await planner.create_plan(
                    session, user_id, raw_input=args.raw_input, requirement=requirement,
                    draft=draft, preferences_used=used, timezone=args.timezone,
                    goal_id=args.goal_id, source='chat',
                )
                view = await planner.get_plan_view(session, user_id, plan.id)
        except HTTPException as exc:
            raise _planning_error(exc) from exc
        lines = [f'已生成规划草案 #{view.id}「{view.title}」（版本 {view.version}，共 {len(view.items)} 项）：']
        for index, item in enumerate(view.items, start=1):
            prefix = '  └ ' if item.get('parent_key') else ''
            estimate = f'｜预计 {item["estimate_minutes"]} 分钟' if item.get('estimate_minutes') else ''
            due = f'｜截止 {item["due_at"]}' if item.get('due_at') else ''
            lines.append(f'{prefix}{index}. {item.get("title")}{estimate}{due}')
        if view.requirement.get('clarify_questions'):
            lines.append('需要确认：' + '；'.join(view.requirement['clarify_questions']))
        lines.append('草案尚未创建任务；用户确认后再调用 activate_plan。')
        return '\n'.join(lines), view

    @tool('list_plans', args_schema=ListPlansArgs, response_format='content_and_artifact')
    async def list_plans(**kwargs):
        """列出个人事务规划（草案/执行中/已完成/已归档）。查看详情用 get_plan_detail。"""
        args = ListPlansArgs.model_validate(kwargs)
        async with db.sessions() as session:
            items = await planner.list_plans(
                session, current_user_id(), status=args.status, limit=args.limit)
        result = PlanList(items=items)
        if not items:
            return '没有符合条件的规划。', result
        text = '\n'.join(
            f'#{item.id} {item.title}｜状态 {item.status}｜进度 {item.task_done}/{item.task_total}'
            f'｜版本 {item.version}｜更新 {item.updated_at.isoformat()}'
            for item in items
        )
        return text, result

    @tool('get_plan_detail', args_schema=PlanIdArgs, response_format='content_and_artifact')
    async def get_plan_detail(**kwargs):
        """查看某个规划的完整信息：结构化需求、任务树、进度与版本。"""
        args = PlanIdArgs.model_validate(kwargs)
        try:
            async with db.sessions() as session:
                view = await planner.get_plan_view(session, current_user_id(), args.plan_id)
        except HTTPException as exc:
            raise _planning_error(exc) from exc
        text = (f'规划 #{view.id}「{view.title}」｜状态 {view.status}｜版本 {view.version}｜'
                f'进度 {view.task_done}/{view.task_total}\n原始需求：{view.raw_input}')
        for item in view.items:
            indent = '  └ ' if item.get('parent_key') else '- '
            status = item.get('board_status') or '未落库'
            text += f'\n{indent}{item.get("title")}（{status}）'
        return text, view

    @tool('activate_plan', args_schema=ActivatePlanArgs, response_format='content_and_artifact')
    async def activate_plan(**kwargs):
        """确认规划草案并创建个人任务（写操作，需用户确认）。必须带 plan_id 与最新 version。"""
        ensure_enabled()
        args = ActivatePlanArgs.model_validate(kwargs)

        async def execute(session, user, _key):
            plan = await planner.activate_plan(session, user, args.plan_id, args.version)
            view = await planner.get_plan_view(session, user, plan.id)
            return f'已确认规划「{view.title}」，创建了 {view.task_total} 个任务。', view

        return await write_personal(db, 'plan_activate', PlanView, execute)

    @tool('replan_plan', args_schema=ReplanArgs, response_format='content_and_artifact')
    async def replan_plan(**kwargs):
        """对执行中的规划做进度追踪与重规划：识别逾期/延期风险，生成待确认的调整建议（不直接改任务）。

        用户确认建议后，再调用 apply_replan 并带 plan_id、revision_id。
        """
        ensure_enabled()
        args = ReplanArgs.model_validate(kwargs)
        user_id = current_user_id()
        try:
            async with db.sessions.begin() as session:
                revision = await tracker.propose_revision(
                    session, user_id, args.plan_id,
                    model=_resolve_model(planning_model), embed_client=embedding_client,
                    hint=args.hint, timezone=args.timezone,
                )
                payload = revision.after_snapshot or {}
                view = PlanRevisionView(
                    id=revision.id, plan_id=revision.plan_id, trigger=revision.trigger,
                    reason=revision.reason, status=revision.status,
                    before_snapshot=revision.before_snapshot or [],
                    after_snapshot=payload, created_at=revision.created_at,
                    applied_at=revision.applied_at,
                )
        except HTTPException as exc:
            raise _planning_error(exc) from exc
        lines = [f'已生成重规划建议 #{view.id}：{view.reason}']
        for change in (payload.get('changes') or []):
            due = change.get('new_due_at') or '不变'
            lines.append(f'- 任务 #{change.get("task_id")} → 新截止 {due}（{change.get("reason", "")}）')
        lines.append('建议尚未生效，用户确认后再调用 apply_replan。')
        return '\n'.join(lines), view

    @tool('apply_replan', args_schema=ApplyReplanArgs, response_format='content_and_artifact')
    async def apply_replan(**kwargs):
        """应用一条重规划建议（写操作，需用户确认）：按建议调整任务截止与时间安排。"""
        ensure_enabled()
        args = ApplyReplanArgs.model_validate(kwargs)

        async def execute(session, user, _key):
            plan = await tracker.apply_revision(
                session, user, args.plan_id, args.revision_id, args.plan_version)
            view = await planner.get_plan_view(session, user, plan.id)
            return f'已应用重规划建议，更新了规划「{view.title}」的时间安排。', view

        return await write_personal(db, 'plan_apply_replan', PlanView, execute)

    @tool('list_preferences', args_schema=ListPreferencesArgs, response_format='content_and_artifact')
    async def list_preferences(**kwargs):
        """查看用户的长期偏好（时间习惯、优先级、任务风格、回避项等）。"""
        args = ListPreferencesArgs.model_validate(kwargs)
        async with db.sessions() as session:
            rows = await preferences.list_preferences(session, current_user_id(), limit=args.limit)
        items = [PreferenceView.model_validate(preferences.preference_to_dict(row)) for row in rows]
        result = PreferenceList(items=items)
        if not rows:
            return '还没有沉淀个人偏好。', result
        text = '\n'.join(f'#{row.id} [{row.category}] {row.content}（来源 {row.source}）' for row in rows)
        return text, result

    @tool('save_preference', args_schema=SavePreferenceArgs, response_format='content_and_artifact')
    async def save_preference(**kwargs):
        """记录用户明确表达的长期偏好（时间安排、任务粒度、优先级、回避项等）。只记录用户明说的内容。"""
        args = SavePreferenceArgs.model_validate(kwargs)
        user_id = current_user_id()
        async with db.sessions.begin() as session:
            pref, _ = await preferences.add_preference(
                session, user_id, category=args.category, content=args.content,
                source='chat', confidence=1.0, embed_client=embedding_client)
            await session.flush()
            view = PreferenceView.model_validate(preferences.preference_to_dict(pref))
        return f'已记住偏好：{view.content}', view

    return [
        generate_plan, list_plans, get_plan_detail, activate_plan, replan_plan,
        apply_replan, list_preferences, save_preference,
    ]
