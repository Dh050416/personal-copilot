"""Admin console request/response schemas."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AdminModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class AdminUserView(BaseModel):
    id: int
    username: str
    role: Literal['user', 'admin']
    created_at: datetime
    task_count: int = 0
    plan_count: int = 0
    preference_count: int = 0


class UserRoleUpdate(AdminModel):
    role: Literal['user', 'admin']


class AdminOverview(BaseModel):
    users: int
    admins: int
    tasks: int
    open_tasks: int
    plans: int
    active_plans: int
    preferences: int
    reviews: int
    bills: int
    events: int
    knowledge_documents: int
    memories: int
    updated_at: datetime


class AdminSettingsUpdate(AdminModel):
    planning_model_name: str = Field(default='', max_length=128)
    review_model_name: str = Field(default='', max_length=128)
    model_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    model_max_tokens: int = Field(default=1500, ge=128, le=32768)
    agent_max_steps: int = Field(default=8, ge=1, le=30)
    agent_max_tool_calls: int = Field(default=20, ge=1, le=500)
    planning_enabled: bool = True
    preference_extraction_enabled: bool = True
    announcement: str = Field(default='', max_length=500)


class BackupInfo(BaseModel):
    name: str
    size: int
    created_at: datetime
