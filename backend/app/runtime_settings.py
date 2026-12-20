"""运行时配置：管理员后台可修改的模型/Agent 参数，落库 system_settings 并即时应用到进程。

只暴露安全的运行时参数（不涉及 API Key、数据库连接等启动级配置）：
- 规划/复盘模型名与采样参数；
- Agent 步数、工具调用上限；
- 规划与偏好抽取功能开关；
- 全站公告文案。
"""
from __future__ import annotations

import logging
from copy import deepcopy

from sqlalchemy import select

from app.data.models import SystemSetting, now_utc

logger = logging.getLogger(__name__)

DEFAULTS: dict = {
    'planning_model_name': '',
    'review_model_name': '',
    'model_temperature': 0.0,
    'model_max_tokens': 1500,
    'agent_max_steps': 8,
    'agent_max_tool_calls': 20,
    'planning_enabled': True,
    'preference_extraction_enabled': True,
    'announcement': '',
}

SETTING_KEY = 'runtime'


def normalize(data: dict | None) -> dict:
    """把任意来源的字典收敛到白名单 + 默认值，并做边界裁剪。"""
    merged = deepcopy(DEFAULTS)
    if not isinstance(data, dict):
        return merged
    for key in DEFAULTS:
        if key in data and data[key] is not None:
            merged[key] = data[key]
    merged['planning_model_name'] = str(merged['planning_model_name']).strip()[:128]
    merged['review_model_name'] = str(merged['review_model_name']).strip()[:128]
    merged['model_temperature'] = min(2.0, max(0.0, float(merged['model_temperature'])))
    merged['model_max_tokens'] = min(32768, max(128, int(merged['model_max_tokens'])))
    merged['agent_max_steps'] = min(30, max(1, int(merged['agent_max_steps'])))
    merged['agent_max_tool_calls'] = min(500, max(1, int(merged['agent_max_tool_calls'])))
    merged['planning_enabled'] = bool(merged['planning_enabled'])
    merged['preference_extraction_enabled'] = bool(merged['preference_extraction_enabled'])
    merged['announcement'] = str(merged['announcement'])[:500]
    return merged


async def load_overrides(db) -> dict:
    """启动时读取已保存的运行时配置；表不存在/查询失败时回退默认值，不阻塞启动。"""
    try:
        async with db.sessions() as session:
            row = await session.get(SystemSetting, SETTING_KEY)
        return normalize(row.value if row is not None else None)
    except Exception as exc:  # noqa: BLE001 - 迁移未执行也不能让服务起不来
        logger.warning('runtime settings load failed: %s', exc)
        return normalize(None)


async def save_overrides(session, data: dict, admin_id: int | None) -> dict:
    merged = normalize(data)
    row = await session.get(SystemSetting, SETTING_KEY)
    if row is None:
        session.add(SystemSetting(key=SETTING_KEY, value=merged, updated_by=admin_id, updated_at=now_utc()))
    else:
        row.value = merged
        row.updated_by = admin_id
        row.updated_at = now_utc()
    return merged


def apply_runtime(app, runtime: dict) -> dict:
    """把运行时配置应用到进程：原地更新 dict（工具闭包共享引用）并刷新 settings/模型实例。"""
    merged = normalize(runtime)
    store = getattr(app.state, 'runtime', None)
    if store is None:
        app.state.runtime = deepcopy(merged)
    else:
        store.update(merged)
        merged = store
    settings = getattr(app.state, 'settings', None)
    if settings is not None:
        settings.max_steps = int(merged['agent_max_steps'])
        settings.max_tool_calls_per_run = int(merged['agent_max_tool_calls'])
        settings.model_output_tokens = int(merged['model_max_tokens'])
        from app.model_access import create_chat_model

        planning_name = merged['planning_model_name'] or settings.model_name
        review_name = merged['review_model_name'] or settings.review_model_name or settings.model_name
        try:
            app.state.planning_model = create_chat_model(
                settings, planning_name,
                temperature=float(merged['model_temperature']),
                max_tokens=int(merged['model_max_tokens']),
            )
            app.state.personal_review_model = create_chat_model(
                settings, review_name,
                temperature=float(merged['model_temperature']),
                max_tokens=int(merged['model_max_tokens']),
            )
        except Exception as exc:  # noqa: BLE001 - 模型参数非法时保留旧实例，仅记录日志
            logger.warning('runtime model rebuild failed: %s', exc)
    return merged
