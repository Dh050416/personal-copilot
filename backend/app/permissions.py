"""RBAC 权限判定：角色 → 工具权限集。

工具注册表里每个工具都声明了 ``permissions`` 元数据（如
``personal:plan:activate``）。运行时按当前用户角色判定是否有权执行：

- ``admin``：通配全部权限（``*``）；
- ``user``：默认拥有全部终端用户工具权限（业务数据仍按 user_id 严格隔离），
  管理员专属能力（用户管理、运行时配置、统计、备份）走独立的管理端点，
  不在工具权限集合内。

后续需要做“按用户裁剪功能”时，只需在用户/角色层收窄
``ROLE_PERMISSIONS['user']``，工具执行层已接入统一判定。
"""
from __future__ import annotations

from app.tools.registry import TOOL_PERMISSIONS

# 所有已注册工具的权限标识（当前均属终端用户可自助使用的能力）
ALL_TOOL_PERMISSIONS: frozenset[str] = frozenset(
    permission for permissions in TOOL_PERMISSIONS.values() for permission in permissions
)

ROLE_PERMISSIONS: dict[str, frozenset[str] | str] = {
    'admin': '*',
    'user': ALL_TOOL_PERMISSIONS,
}


def role_permissions(role: str | None) -> frozenset[str] | str:
    return ROLE_PERMISSIONS.get(role or 'user', ROLE_PERMISSIONS['user'])


def has_permissions(role: str | None, required) -> bool:
    """判定角色是否拥有全部 required 权限。"""
    if not required:
        return True
    granted = role_permissions(role)
    if granted == '*':
        return True
    return set(required).issubset(granted)


def can_access_admin(role: str | None) -> bool:
    return role == 'admin'
