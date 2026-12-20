"""规划域多 Agent 协作图：需求理解 → 偏好召回 → 规划拆解，共享 PlanState。

- 三个节点各自有独立职责、提示词与输出契约，通过共享状态传递结构化结果；
- 进度追踪与复盘偏好沉淀由 services.planning.tracker / preferences 承担，
  对应任务书中的四类职能 Agent（需求理解、规划拆解、进度追踪、优化复盘）；
- 图本身只产出草案，不直接写任务，任务落库必须经用户确认（REST 或 chat 审批）。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.data.models import now_utc
from app.planning_schemas import Requirement
from app.services import personal_tasks
from app.services.planning.common import iso
from app.services.planning.planner import plan_draft
from app.services.planning.preferences import recall_preferences
from app.services.planning.requirement import extract_requirement

logger = logging.getLogger(__name__)


class PlanningState(TypedDict, total=False):
    user_id: int
    raw_input: str
    timezone: str
    goal_id: int | None
    now_iso: str
    requirement: dict
    preferences: list[dict]
    existing_tasks: list[dict]
    plan_draft: dict


def build_planning_graph(model):
    async def understand(state: PlanningState) -> dict:
        now = datetime.fromisoformat(state['now_iso']) if state.get('now_iso') else None
        timezone = state.get('timezone') or 'Asia/Shanghai'
        requirement = await extract_requirement(
            model, state['raw_input'], timezone=timezone, now=now or now_utc())
        return {'requirement': requirement.model_dump(mode='json')}

    async def recall(state: PlanningState, config=None) -> dict:
        configurable = (config or {}).get('configurable', {})
        db = configurable.get('db')
        embed_client = configurable.get('embed_client')
        user_id = state.get('user_id')
        if db is None or user_id is None:
            return {'preferences': []}
        requirement = state.get('requirement') or {}
        parts = [state.get('raw_input', ''), str(requirement.get('goal', ''))]
        parts.extend(str(item) for item in (requirement.get('constraints') or []))
        query = ' '.join(part for part in parts if part)[:500]
        try:
            async with db.sessions() as session:
                hits = await recall_preferences(session, int(user_id), query, embed_client, top_k=5)
        except Exception as exc:  # noqa: BLE001 - 偏好召回失败不阻塞规划
            logger.warning('planning preference recall failed: %s', exc)
            return {'preferences': []}
        preferences = [
            {
                'id': pref.id,
                'category': pref.category,
                'content': pref.content,
                'similarity': round(1 - distance, 4) if distance is not None else None,
                'embedding': distance is not None,
            }
            for pref, distance in hits
        ]
        return {'preferences': preferences}

    async def decompose(state: PlanningState, config=None) -> dict:
        configurable = (config or {}).get('configurable', {})
        db = configurable.get('db')
        user_id = state.get('user_id')
        existing: list[dict] = []
        if db is not None and user_id is not None:
            try:
                async with db.sessions() as session:
                    tasks = await personal_tasks.list_tasks(
                        session, int(user_id), open_only=True, limit=20)
                existing = [
                    {'title': task.title, 'due_at': iso(task.due_at), 'board_status': task.board_status}
                    for task in tasks
                ]
            except Exception as exc:  # noqa: BLE001
                logger.warning('planning existing task load failed: %s', exc)
        now = datetime.fromisoformat(state['now_iso']) if state.get('now_iso') else None
        requirement = Requirement.model_validate(state['requirement'])
        draft = await plan_draft(
            model,
            requirement,
            state.get('preferences') or [],
            existing,
            now=now or now_utc(),
            timezone=state.get('timezone') or 'Asia/Shanghai',
        )
        return {'plan_draft': draft.model_dump(mode='json')}

    builder = StateGraph(PlanningState)
    builder.add_node('understand', understand)
    builder.add_node('recall', recall)
    builder.add_node('decompose', decompose)
    builder.add_edge(START, 'understand')
    builder.add_edge('understand', 'recall')
    builder.add_edge('recall', 'decompose')
    builder.add_edge('decompose', END)
    return builder.compile()


async def run_planning_graph(db, embed_client, model, *, user_id: int, raw_input: str,
                             timezone: str = 'Asia/Shanghai', now: datetime | None = None) -> dict:
    from app.data.models import now_utc

    graph = build_planning_graph(model)
    initially = {
        'user_id': user_id,
        'raw_input': raw_input,
        'timezone': timezone,
        'now_iso': (now or now_utc()).isoformat(),
    }
    config = {'configurable': {'db': db, 'embed_client': embed_client}}
    return await graph.ainvoke(initially, config=config)
