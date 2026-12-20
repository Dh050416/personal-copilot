"""智能规划 REST API：需求生成草案、确认落库、风险检查、重规划、偏好记忆。"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import ValidationError

from app.agent.planning_graph import run_planning_graph
from app.data.models import PersonalPlan
from app.planning_schemas import (
    PlanDraft,
    PlanGenerateRequest,
    PlanRevisionView,
    PlanStatus,
    PlanVersioned,
    PlanView,
    PreferenceCreate,
    PreferenceRecallItem,
    PreferenceRecallRequest,
    PreferenceView,
    ReplanRequest,
    Requirement,
    RevisionApplyRequest,
    RiskView,
)
from app.services.personal_common import owned
from app.services.planning import planner, preferences, tracker

router = APIRouter(prefix='/api/planning', tags=['planning'])
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def _runtime(request: Request) -> dict:
    return getattr(request.app.state, 'runtime', None) or {}


def _ensure_planning_enabled(request: Request) -> None:
    if not _runtime(request).get('planning_enabled', True):
        raise HTTPException(409, '智能规划功能已关闭，请联系管理员')


def _planning_model(request: Request):
    model = getattr(request.app.state, 'planning_model', None)
    if model is None:
        raise HTTPException(503, '规划模型未配置，请检查模型设置')
    return model


def _embedding_client(request: Request):
    return getattr(request.app.state, 'embedding_client', None)


def _revision_view(revision) -> PlanRevisionView:
    return PlanRevisionView(
        id=revision.id,
        plan_id=revision.plan_id,
        trigger=revision.trigger,
        reason=revision.reason,
        status=revision.status,
        before_snapshot=revision.before_snapshot or [],
        after_snapshot=revision.after_snapshot or {},
        created_at=revision.created_at,
        applied_at=revision.applied_at,
    )


@router.post('/plans/generate', response_model=PlanView)
async def generate_plan(payload: PlanGenerateRequest, request: Request):
    """需求理解 → 偏好召回 → 规划拆解，生成草案（不创建任务）。"""
    _ensure_planning_enabled(request)
    db = request.app.state.db
    try:
        state = await run_planning_graph(
            db, _embedding_client(request), _planning_model(request),
            user_id=request.state.user_id, raw_input=payload.raw_input, timezone=payload.timezone,
        )
        requirement = Requirement.model_validate(state['requirement'])
        draft = PlanDraft.model_validate(state['plan_draft'])
    except HTTPException:
        raise
    except (ValueError, KeyError, ValidationError) as exc:
        raise HTTPException(502, '规划结果格式异常，请重试') from exc
    used = [
        {
            'id': item.get('id'),
            'category': item.get('category'),
            'content': item.get('content'),
            'similarity': item.get('similarity'),
        }
        for item in (state.get('preferences') or [])
    ]
    async with db.sessions.begin() as session:
        plan = await planner.create_plan(
            session, request.state.user_id, raw_input=payload.raw_input,
            requirement=requirement, draft=draft, preferences_used=used,
            timezone=payload.timezone, goal_id=payload.goal_id, source='api',
        )
        return await planner.get_plan_view(session, request.state.user_id, plan.id)


@router.get('/plans', response_model=list[PlanView])
async def list_plans(request: Request, status: PlanStatus | None = None,
                     limit: Limit = 50, offset: Offset = 0):
    async with request.app.state.db.sessions() as session:
        return await planner.list_plans(session, request.state.user_id, status=status, limit=limit, offset=offset)


@router.get('/plans/{plan_id}', response_model=PlanView)
async def get_plan(plan_id: int, request: Request):
    async with request.app.state.db.sessions() as session:
        return await planner.get_plan_view(session, request.state.user_id, plan_id)


@router.post('/plans/{plan_id}/activate', response_model=PlanView)
async def activate_plan(plan_id: int, payload: PlanVersioned, request: Request):
    _ensure_planning_enabled(request)
    async with request.app.state.db.sessions.begin() as session:
        plan = await planner.activate_plan(session, request.state.user_id, plan_id, payload.version)
        return await planner.get_plan_view(session, request.state.user_id, plan.id)


@router.post('/plans/{plan_id}/archive', response_model=PlanView)
async def archive_plan(plan_id: int, payload: PlanVersioned, request: Request):
    async with request.app.state.db.sessions.begin() as session:
        plan = await planner.set_plan_archived(
            session, request.state.user_id, plan_id, payload.version, archive=True)
        return await planner.get_plan_view(session, request.state.user_id, plan.id)


@router.post('/plans/{plan_id}/restore', response_model=PlanView)
async def restore_plan(plan_id: int, payload: PlanVersioned, request: Request):
    async with request.app.state.db.sessions.begin() as session:
        plan = await planner.set_plan_archived(
            session, request.state.user_id, plan_id, payload.version, archive=False)
        return await planner.get_plan_view(session, request.state.user_id, plan.id)


@router.get('/plans/{plan_id}/risks', response_model=RiskView)
async def plan_risks(plan_id: int, request: Request):
    async with request.app.state.db.sessions() as session:
        plan = await owned(session, PersonalPlan, request.state.user_id, plan_id)
        tasks = await planner.plan_tasks(session, request.state.user_id, plan_id)
        timezone = (plan.requirement or {}).get('timezone') or 'Asia/Shanghai'
        risks = tracker.compute_risks(plan, tasks, tracker.now_utc(), timezone)
        return RiskView(**risks)


@router.post('/plans/{plan_id}/replan', response_model=PlanRevisionView)
async def replan_plan(plan_id: int, payload: ReplanRequest, request: Request):
    """进度追踪 Agent：识别风险并生成待确认的重规划建议（不直接改任务）。"""
    _ensure_planning_enabled(request)
    async with request.app.state.db.sessions.begin() as session:
        revision = await tracker.propose_revision(
            session, request.state.user_id, plan_id,
            model=_planning_model(request), embed_client=_embedding_client(request),
            hint=payload.hint, timezone=payload.timezone,
        )
        return _revision_view(revision)


@router.get('/plans/{plan_id}/revisions', response_model=list[PlanRevisionView])
async def list_plan_revisions(plan_id: int, request: Request, limit: Limit = 20):
    async with request.app.state.db.sessions() as session:
        await owned(session, PersonalPlan, request.state.user_id, plan_id)
        rows = await tracker.list_revisions(session, request.state.user_id, plan_id, limit=limit)
        return [_revision_view(row) for row in rows]


@router.post('/plans/{plan_id}/revisions/{revision_id}/apply', response_model=PlanView)
async def apply_plan_revision(plan_id: int, revision_id: int, request: Request,
                              payload: RevisionApplyRequest | None = None):
    _ensure_planning_enabled(request)
    plan_version = payload.plan_version if payload is not None else None
    async with request.app.state.db.sessions.begin() as session:
        plan = await tracker.apply_revision(
            session, request.state.user_id, plan_id, revision_id, plan_version=plan_version)
        return await planner.get_plan_view(session, request.state.user_id, plan.id)


@router.post('/plans/{plan_id}/revisions/{revision_id}/dismiss', response_model=PlanRevisionView)
async def dismiss_plan_revision(plan_id: int, revision_id: int, request: Request):
    async with request.app.state.db.sessions.begin() as session:
        revision = await tracker.dismiss_revision(
            session, request.state.user_id, plan_id, revision_id)
        return _revision_view(revision)


@router.get('/preferences', response_model=list[PreferenceView])
async def list_preferences(request: Request, limit: Limit = 200, offset: Offset = 0):
    async with request.app.state.db.sessions() as session:
        rows = await preferences.list_preferences(
            session, request.state.user_id, limit=limit, offset=offset)
        return [PreferenceView.model_validate(preferences.preference_to_dict(row)) for row in rows]


@router.post('/preferences', response_model=PreferenceView, status_code=201)
async def create_preference(payload: PreferenceCreate, request: Request):
    async with request.app.state.db.sessions.begin() as session:
        pref, _ = await preferences.add_preference(
            session, request.state.user_id, category=payload.category, content=payload.content,
            source='api', confidence=1.0, embed_client=_embedding_client(request),
        )
        view = PreferenceView.model_validate(preferences.preference_to_dict(pref))
    return view


@router.delete('/preferences/{preference_id}', status_code=204)
async def delete_preference(preference_id: int, request: Request):
    async with request.app.state.db.sessions.begin() as session:
        await preferences.delete_preference(session, request.state.user_id, preference_id)
    return Response(status_code=204)


@router.post('/preferences/recall', response_model=list[PreferenceRecallItem])
async def recall_preferences(payload: PreferenceRecallRequest, request: Request):
    async with request.app.state.db.sessions() as session:
        hits = await preferences.recall_preferences(
            session, request.state.user_id, payload.query, _embedding_client(request),
            top_k=payload.top_k, max_distance=payload.max_distance,
        )
        return [
            PreferenceRecallItem(
                id=pref.id, category=pref.category, content=pref.content,
                similarity=round(1 - distance, 4) if distance is not None else None,
            )
            for pref, distance in hits
        ]
