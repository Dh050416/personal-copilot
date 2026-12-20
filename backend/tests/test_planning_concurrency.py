"""P0 智能规划并发安全测试（只写代码，待统一运行）。

验证点：
1. 同一规划草案被并发确认（activate_plan）时，只有一个请求成功创建任务，另一个被拒绝且不产生重复任务；
2. 同一条重规划建议被并发应用（apply_revision）时，只有一个请求生效，另一个被拒绝；
3. 并发激活失败不得留下半成品任务。
"""
import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.data.models import PersonalPlan, PersonalPlanRevision, PersonalTask, User
from app.planning_schemas import PlanDraft, PlanItem, Requirement
from app.services.planning import planner, tracker

USER_ID = 1


@pytest.fixture
async def seeded_plan(db):
    async with db.sessions.begin() as session:
        session.add(User(id=USER_ID, username='concurrency', password_hash='unused', role='user'))
        await session.flush()
        requirement = Requirement(goal='两周内完成课程设计')
        draft = PlanDraft(
            title='课程设计计划',
            rationale='先调研再实现',
            items=[
                PlanItem(key='t1', title='需求调研', category='学习', estimate_minutes=60),
                PlanItem(key='t2', parent_key='t1', title='整理调研笔记', category='学习',
                         estimate_minutes=30),
                PlanItem(key='t3', title='编码实现', category='学习', estimate_minutes=120),
            ],
        )
        plan = await planner.create_plan(
            session, USER_ID, raw_input='两周内完成课程设计', requirement=requirement,
            draft=draft, preferences_used=[], timezone='Asia/Shanghai', source='api',
        )
        plan_id = plan.id
    return plan_id


async def _activate(db, plan_id, version=1):
    async with db.sessions.begin() as session:
        return await planner.activate_plan(session, USER_ID, plan_id, version)


@pytest.mark.asyncio
async def test_concurrent_activate_plan_creates_tasks_once(db, seeded_plan):
    results = await asyncio.gather(
        _activate(db, seeded_plan), _activate(db, seeded_plan), return_exceptions=True,
    )
    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(successes) == 1, f'并发确认应只有一个成功，实际：{results}'
    assert len(failures) == 1
    assert isinstance(failures[0], HTTPException)
    assert failures[0].status_code in (409, 422)
    async with db.sessions() as session:
        tasks = list(await session.scalars(select(PersonalTask).where(PersonalTask.user_id == USER_ID)))
        plan = await session.get(PersonalPlan, seeded_plan)
    assert len(tasks) == 3, '并发激活不得重复创建任务'
    assert plan.status == 'active'


@pytest.mark.asyncio
async def test_concurrent_apply_revision_applies_once(db, seeded_plan):
    await _activate(db, seeded_plan)
    async with db.sessions() as session:
        tasks = list(await session.scalars(select(PersonalTask).where(PersonalTask.user_id == USER_ID)))
    target = tasks[0]
    async with db.sessions.begin() as session:
        revision = PersonalPlanRevision(
            user_id=USER_ID,
            plan_id=seeded_plan,
            trigger='manual',
            reason='顺延任务',
            status='proposed',
            before_snapshot=[],
            after_snapshot={
                'summary': '顺延任务',
                'changes': [{
                    'task_id': target.id,
                    'new_due_at': '2026-12-31T21:00:00+08:00',
                    'reason': '测试顺延',
                }],
            },
        )
        session.add(revision)
        await session.flush()
        revision_id = revision.id

    async def apply():
        async with db.sessions.begin() as session:
            return await tracker.apply_revision(session, USER_ID, seeded_plan, revision_id)

    results = await asyncio.gather(apply(), apply(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(successes) == 1, f'并发应用重规划应只有一个成功，实际：{results}'
    assert len(failures) == 1
    assert isinstance(failures[0], HTTPException)
    assert failures[0].status_code == 409
    async with db.sessions() as session:
        revision = await session.get(PersonalPlanRevision, revision_id)
    assert revision.status == 'applied'
    assert revision.after_snapshot.get('applied'), '应用结果应写入快照，避免重复生效'
