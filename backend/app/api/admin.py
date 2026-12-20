"""管理员后台 API：用户与角色管理、运行时模型/Agent 配置、运营统计、备份信息。"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select

from app.account import delete_user_data
from app.admin_schemas import (
    AdminOverview,
    AdminSettingsUpdate,
    AdminUserView,
    BackupInfo,
    UserRoleUpdate,
)
from app.auth import require_admin
from app.data.models import (
    AgentMemory,
    Bill,
    KnowledgeDocument,
    PersonalPlan,
    PersonalPreference,
    PersonalReview,
    PersonalTask,
    ScheduleEvent,
    User,
    now_utc,
)
from app.runtime_settings import apply_runtime, load_overrides, normalize, save_overrides

router = APIRouter(prefix='/api/admin', tags=['admin'], dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix='/api/runtime', tags=['runtime'])
logger = logging.getLogger(__name__)


def _count(value) -> int:
    return int(value or 0)


@router.get('/overview', response_model=AdminOverview)
async def overview(request: Request):
    async with request.app.state.db.sessions() as session:
        async def scalar(stmt) -> int:
            return _count(await session.scalar(stmt))

        users = await scalar(select(func.count()).select_from(User))
        admins = await scalar(select(func.count()).select_from(User).where(User.role == 'admin'))
        tasks = await scalar(select(func.count()).select_from(PersonalTask))
        open_tasks = await scalar(
            select(func.count()).select_from(PersonalTask).where(
                PersonalTask.board_status != 'done', PersonalTask.archived_at.is_(None)))
        plans = await scalar(select(func.count()).select_from(PersonalPlan))
        active_plans = await scalar(
            select(func.count()).select_from(PersonalPlan).where(PersonalPlan.status == 'active'))
        preferences = await scalar(select(func.count()).select_from(PersonalPreference))
        reviews = await scalar(select(func.count()).select_from(PersonalReview))
        bills = await scalar(select(func.count()).select_from(Bill))
        events = await scalar(select(func.count()).select_from(ScheduleEvent))
        documents = await scalar(select(func.count()).select_from(KnowledgeDocument))
        memories = await scalar(select(func.count()).select_from(AgentMemory))
    return AdminOverview(
        users=users, admins=admins, tasks=tasks, open_tasks=open_tasks, plans=plans,
        active_plans=active_plans, preferences=preferences, reviews=reviews, bills=bills,
        events=events, knowledge_documents=documents, memories=memories,
        updated_at=now_utc(),
    )


@router.get('/users', response_model=list[AdminUserView])
async def list_users(request: Request):
    async with request.app.state.db.sessions() as session:
        users = list(await session.scalars(select(User).order_by(User.id)))
        task_counts = dict((await session.execute(
            select(PersonalTask.user_id, func.count()).group_by(PersonalTask.user_id))).all())
        plan_counts = dict((await session.execute(
            select(PersonalPlan.user_id, func.count()).group_by(PersonalPlan.user_id))).all())
        pref_counts = dict((await session.execute(
            select(PersonalPreference.user_id, func.count()).group_by(PersonalPreference.user_id))).all())
    return [
        AdminUserView(
            id=u.id, username=u.username, role=u.role or 'user', created_at=u.created_at,
            task_count=_count(task_counts.get(u.id)),
            plan_count=_count(plan_counts.get(u.id)),
            preference_count=_count(pref_counts.get(u.id)),
        )
        for u in users
    ]


@router.patch('/users/{user_id}/role', response_model=AdminUserView)
async def update_user_role(user_id: int, payload: UserRoleUpdate, request: Request,
                           admin_id: int = Depends(require_admin)):
    async with request.app.state.db.sessions() as session:
        async with session.begin():
            user = await session.get(User, user_id)
            if user is None:
                raise HTTPException(404, '用户不存在')
            if user.role == 'admin' and payload.role != 'admin':
                admin_count = _count(await session.scalar(
                    select(func.count()).select_from(User).where(User.role == 'admin')))
                if admin_count <= 1:
                    raise HTTPException(409, '至少需要保留一名管理员')
            user.role = payload.role
            await session.flush()
            return AdminUserView(
                id=user.id, username=user.username, role=user.role, created_at=user.created_at,
            )


@router.delete('/users/{user_id}', status_code=204)
async def delete_user(user_id: int, request: Request, admin_id: int = Depends(require_admin)):
    if user_id == admin_id:
        raise HTTPException(409, '不能注销当前登录的管理员账号')
    async with request.app.state.db.sessions() as session:
        async with session.begin():
            user = await session.get(User, user_id)
            if user is None:
                raise HTTPException(404, '用户不存在')
            if user.role == 'admin':
                admin_count = _count(await session.scalar(
                    select(func.count()).select_from(User).where(User.role == 'admin')))
                if admin_count <= 1:
                    raise HTTPException(409, '至少需要保留一名管理员')
            await delete_user_data(session, user_id)
    return Response(status_code=204)


@router.get('/settings')
async def get_settings(request: Request):
    """当前生效的运行时配置（默认值叠加已保存覆盖项）。"""
    runtime = getattr(request.app.state, 'runtime', None)
    if runtime is None:
        runtime = await load_overrides(request.app.state.db)
    return normalize(runtime)


@router.put('/settings')
async def update_settings(payload: AdminSettingsUpdate, request: Request,
                          admin_id: int = Depends(require_admin)):
    """保存运行时配置并立即应用到当前进程（模型实例/Agent 上限即时生效）。"""
    data = payload.model_dump()
    async with request.app.state.db.sessions() as session:
        async with session.begin():
            merged = await save_overrides(session, data, admin_id)
    applied = apply_runtime(request.app, merged)
    return normalize(applied)


def _backup_dir(request: Request) -> Path:
    path = Path(request.app.state.settings.data_dir) / 'backups'
    path.mkdir(parents=True, exist_ok=True)
    return path


@router.get('/backups', response_model=list[BackupInfo])
async def list_backups(request: Request):
    path = _backup_dir(request)
    items = []
    for file in sorted(path.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True):
        if not file.is_file():
            continue
        stat = file.stat()
        items.append(BackupInfo(
            name=file.name, size=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        ))
    return items


@router.post('/backups', response_model=BackupInfo, status_code=201)
async def create_backup(request: Request, admin_id: int = Depends(require_admin)):
    """执行一次数据库备份（pg_dump 自定义格式），输出到 data/backups/。"""
    settings = request.app.state.settings
    parsed = urlparse(settings.database_url.replace('+asyncpg', ''))
    if parsed.scheme not in ('postgresql', 'postgres'):
        raise HTTPException(400, '当前数据库不支持 pg_dump 备份')
    directory = _backup_dir(request)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    target = directory / f'personalcopilot-{stamp}.dump'
    env = dict(os.environ)
    if parsed.password:
        env['PGPASSWORD'] = parsed.password
    command = [
        'pg_dump',
        '-h', parsed.hostname or '127.0.0.1',
        '-p', str(parsed.port or 5432),
        '-U', parsed.username or 'postgres',
        '-d', parsed.path.lstrip('/'),
        '-Fc', '-f', str(target),
    ]
    try:
        process = await asyncio.create_subprocess_exec(
            *command, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, stderr = await process.communicate()
    except FileNotFoundError as exc:
        raise HTTPException(503, '服务器未安装 pg_dump，无法执行数据库备份') from exc
    if process.returncode != 0 or not target.exists():
        message = (stderr or b'').decode('utf-8', errors='replace')[:500]
        logger.warning('admin.backup.failed', extra={'admin_id': admin_id, 'error': message})
        if target.exists():
            target.unlink(missing_ok=True)
        raise HTTPException(500, f'备份失败：{message or "pg_dump 返回非零状态"}')
    stat = target.stat()
    return BackupInfo(name=target.name, size=stat.st_size,
                      created_at=datetime.now(timezone.utc))


@public_router.get('')
async def public_runtime(request: Request):
    """公开的运行时开关与公告（登录页/顶栏展示，无需管理员权限）。"""
    runtime = getattr(request.app.state, 'runtime', None) or {}
    return {
        'announcement': runtime.get('announcement', ''),
        'planning_enabled': runtime.get('planning_enabled', True),
    }
