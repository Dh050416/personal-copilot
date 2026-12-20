"""账号数据导出与注销：个人数据可携带（JSON）与彻底删除（按用户隔离）。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, select

from app.data.models import (
    AgentDecision,
    AgentInput,
    AgentMemory,
    Bill,
    BillCategoryRule,
    BillImportJob,
    BillRefundLink,
    ConversationSummary,
    IdempotencyRecord,
    ImportBatch,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeUpload,
    PersonalGoal,
    PersonalGoalMilestone,
    PersonalGoalProgressEntry,
    PersonalPlan,
    PersonalPlanRevision,
    PersonalPreference,
    PersonalReview,
    PersonalTask,
    PersonalTaskCheckItem,
    PersonalTaskEvent,
    PersonalTaskReminder,
    ScheduleEvent,
    TrackingCard,
    User,
)

_PRIVATE_FIELDS = {'password_hash', 'embedding'}


def _row(row, *, exclude: set[str] | None = None) -> dict:
    data = {}
    for column in row.__table__.columns:
        name = column.name
        if name in _PRIVATE_FIELDS:
            continue
        if exclude and name in exclude:
            continue
        value = getattr(row, name)
        if isinstance(value, (datetime, date)):
            value = value.isoformat()
        elif isinstance(value, Decimal):
            value = str(value)
        elif isinstance(value, (bytes, bytearray)):
            value = f'<binary {len(value)} bytes>'
        data[name] = value
    return data


async def _rows(session, model, user_id: int, order_by='id') -> list:
    stmt = select(model).where(model.user_id == user_id)
    column = getattr(model, order_by, None)
    if column is not None:
        stmt = stmt.order_by(column)
    return list(await session.scalars(stmt))


async def export_user_data(db, user_id: int) -> dict:
    """导出当前用户的全部业务数据（不含密码哈希与向量明文）。"""
    async with db.sessions() as session:
        user = await session.get(User, user_id)
        tasks = await _rows(session, PersonalTask, user_id)
        task_ids = [t.id for t in tasks]
        goals = await _rows(session, PersonalGoal, user_id)
        goal_ids = [g.id for g in goals]
        plans = await _rows(session, PersonalPlan, user_id)
        reviews = await _rows(session, PersonalReview, user_id)
        preferences = await _rows(session, PersonalPreference, user_id)
        events = await _rows(session, ScheduleEvent, user_id)
        cards = await _rows(session, TrackingCard, user_id)
        memories = list(await session.scalars(
            select(AgentMemory).where(AgentMemory.user_id == user_id).order_by(AgentMemory.key)))
        bills = await _rows(session, Bill, user_id)
        docs = await _rows(session, KnowledgeDocument, user_id)
        entries = await _rows(session, PersonalGoalProgressEntry, user_id, order_by='occurred_at')
        milestones = await _rows(session, PersonalGoalMilestone, user_id, order_by='position')
        revisions = await _rows(session, PersonalPlanRevision, user_id, order_by='created_at')
        check_items = (await _rows(session, PersonalTaskCheckItem, user_id, order_by='task_id')
                       if task_ids else [])
        task_events = (await _rows(session, PersonalTaskEvent, user_id, order_by='occurred_at')
                       if task_ids else [])
        reminders = (await _rows(session, PersonalTaskReminder, user_id, order_by='created_at')
                     if task_ids else [])
        return {
            'exported_at': datetime.utcnow().isoformat() + 'Z',
            'profile': {
                'id': user.id, 'username': user.username,
                'role': user.role, 'created_at': user.created_at.isoformat() if user.created_at else None,
            } if user is not None else None,
            'tasks': [_row(t) for t in tasks],
            'task_check_items': [_row(x) for x in check_items],
            'task_events': [_row(x) for x in task_events],
            'task_reminders': [_row(x) for x in reminders],
            'goals': [_row(g) for g in goals],
            'goal_milestones': [_row(m) for m in milestones],
            'goal_progress_entries': [_row(e) for e in entries],
            'reviews': [_row(r) for r in reviews],
            'plans': [_row(p) for p in plans],
            'plan_revisions': [_row(r) for r in revisions],
            'preferences': [_row(p) for p in preferences],
            'memories': [_row(m) for m in memories],
            'events': [_row(e) for e in events],
            'tracking_cards': [_row(c) for c in cards],
            'bills': [_row(b) for b in bills],
            'knowledge_documents': [_row(d) for d in docs],
        }


async def delete_user_data(session, user_id: int) -> None:
    """删除用户及其全部业务数据（按外键依赖顺序）。调用方负责事务与提交。"""
    # 个人任务体系（子表 → 任务 → 规划 → 目标 → 复盘）
    await session.execute(delete(PersonalTaskCheckItem).where(PersonalTaskCheckItem.user_id == user_id))
    await session.execute(delete(PersonalTaskEvent).where(PersonalTaskEvent.user_id == user_id))
    await session.execute(delete(PersonalTaskReminder).where(PersonalTaskReminder.user_id == user_id))
    await session.execute(delete(PersonalTask).where(PersonalTask.user_id == user_id))
    await session.execute(delete(PersonalPlanRevision).where(PersonalPlanRevision.user_id == user_id))
    await session.execute(delete(PersonalPlan).where(PersonalPlan.user_id == user_id))
    await session.execute(delete(PersonalGoalProgressEntry).where(PersonalGoalProgressEntry.user_id == user_id))
    await session.execute(delete(PersonalGoalMilestone).where(PersonalGoalMilestone.user_id == user_id))
    await session.execute(delete(PersonalGoal).where(PersonalGoal.user_id == user_id))
    await session.execute(delete(PersonalReview).where(PersonalReview.user_id == user_id))
    await session.execute(delete(PersonalPreference).where(PersonalPreference.user_id == user_id))
    # 知识库（块 → 文档 → 上传记录）
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.user_id == user_id))
    await session.execute(delete(KnowledgeDocument).where(KnowledgeDocument.user_id == user_id))
    upload_ids = list(await session.scalars(
        select(KnowledgeUpload.id).where(KnowledgeUpload.user_id == user_id)))
    if upload_ids:
        await session.execute(delete(KnowledgeUpload).where(KnowledgeUpload.id.in_(upload_ids)))
    # 账单与卡片
    await session.execute(delete(TrackingCard).where(TrackingCard.user_id == user_id))
    bill_ids = list(await session.scalars(select(Bill.id).where(Bill.user_id == user_id)))
    if bill_ids:
        await session.execute(
            delete(BillRefundLink).where(
                (BillRefundLink.refund_bill_id.in_(bill_ids)) | (BillRefundLink.original_bill_id.in_(bill_ids))
            )
        )
    await session.execute(delete(Bill).where(Bill.user_id == user_id))
    await session.execute(delete(BillCategoryRule).where(BillCategoryRule.user_id == user_id))
    await session.execute(delete(BillImportJob).where(BillImportJob.user_id == user_id))
    await session.execute(delete(ImportBatch).where(ImportBatch.user_id == user_id))
    # 日程、记忆、幂等、摘要、对话记录
    await session.execute(delete(ScheduleEvent).where(ScheduleEvent.user_id == user_id))
    await session.execute(delete(AgentMemory).where(AgentMemory.user_id == user_id))
    await session.execute(delete(IdempotencyRecord).where(IdempotencyRecord.user_id == user_id))
    await session.execute(delete(ConversationSummary).where(ConversationSummary.user_id == user_id))
    prefix = f'u{user_id}:%'
    await session.execute(delete(AgentInput).where(AgentInput.thread_id.like(prefix)))
    await session.execute(delete(AgentDecision).where(AgentDecision.thread_id.like(prefix)))
    await session.execute(delete(User).where(User.id == user_id))
