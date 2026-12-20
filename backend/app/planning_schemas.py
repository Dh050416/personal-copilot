"""Schemas for the planning closed loop: requirement, plan, risk, preference."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Category = Literal['time', 'priority', 'style', 'avoidance', 'habit', 'other']
PlanStatus = Literal['draft', 'active', 'completed', 'archived']
RevisionTrigger = Literal['manual', 'overdue', 'risk', 'review']
RevisionStatus = Literal['proposed', 'applied', 'dismissed']

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
PositiveId = Annotated[int, Field(gt=0)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class LLMModel(BaseModel):
    """LLM 结构化输出：多余字段忽略，字段级约束兜底，避免模型输出口水话/超长内容入库。"""
    model_config = ConfigDict(extra='ignore')


class Requirement(LLMModel):
    """需求理解 Agent 的输出：目标、截止、约束、成功标准与待澄清项。"""
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    deadline: Annotated[str, Field(max_length=64)] | None = None
    constraints: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=12)
    success_criteria: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=10)
    priorities: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=10)
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=10)
    clarify_questions: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=5)


class PlanItem(LLMModel):
    """规划拆解 Agent 的单个任务节点（可多级：parent_key 指向父节点 key）。"""
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    parent_key: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    title: Short
    note: Note | None = None
    category: Annotated[str, Field(max_length=64)] | None = None
    estimate_minutes: Annotated[int, Field(ge=1, le=10080)] | None = None
    due_at: Annotated[str, Field(max_length=64)] | None = None
    scheduled_start: Annotated[str, Field(max_length=64)] | None = None
    scheduled_end: Annotated[str, Field(max_length=64)] | None = None
    order: int = 0


class PlanDraft(LLMModel):
    title: Short
    rationale: Annotated[str, Field(max_length=2000)] = ''
    items: list[PlanItem] = Field(min_length=1, max_length=40)


class PlanGenerateRequest(Input):
    raw_input: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=2000)]
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = 'Asia/Shanghai'
    goal_id: PositiveId | None = None


class PlanVersioned(Input):
    version: Annotated[int, Field(ge=1)]


class PlanView(BaseModel):
    id: int
    goal_id: int | None
    title: str
    raw_input: str
    requirement: dict
    items: list[dict]
    status: PlanStatus
    source: str
    version: int
    created_at: datetime
    updated_at: datetime
    task_total: int = 0
    task_done: int = 0


class PlanRevisionView(BaseModel):
    id: int
    plan_id: int
    trigger: RevisionTrigger
    reason: str
    status: RevisionStatus
    before_snapshot: list[dict]
    after_snapshot: dict
    created_at: datetime
    applied_at: datetime | None


class ReplanRequest(Input):
    hint: Annotated[str, Field(max_length=500)] | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = 'Asia/Shanghai'


class RevisionApplyRequest(Input):
    plan_version: Annotated[int, Field(ge=1)] | None = None


class RiskView(BaseModel):
    plan_id: int
    as_of: datetime
    risk_level: Literal['none', 'low', 'medium', 'high']
    summary: str
    overdue: list[dict] = Field(default_factory=list)
    at_risk: list[dict] = Field(default_factory=list)


class PreferenceCreate(Input):
    category: Category = 'other'
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class PreferenceView(BaseModel):
    id: int
    category: Category
    content: str
    source: str
    source_id: int | None
    confidence: float
    has_embedding: bool
    created_at: datetime
    updated_at: datetime


class PreferenceRecallRequest(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    top_k: Annotated[int, Field(ge=1, le=10)] = 5
    max_distance: Annotated[float, Field(ge=0, le=1)] = 0.5


class PreferenceRecallItem(BaseModel):
    id: int
    category: Category
    content: str
    similarity: float | None = None


class PlanList(BaseModel):
    items: list[PlanView]


class PreferenceList(BaseModel):
    items: list[PreferenceView]


class PreferenceCandidate(LLMModel):
    category: Category = 'other'
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=400)]
    confidence: Annotated[float, Field(ge=0, le=1)] = 0.7


class PreferenceExtraction(LLMModel):
    preferences: list[PreferenceCandidate] = Field(default_factory=list, max_length=5)


class ReplanChange(LLMModel):
    task_id: PositiveId
    new_due_at: Annotated[str, Field(max_length=64)] | None = None
    new_scheduled_start: Annotated[str, Field(max_length=64)] | None = None
    new_scheduled_end: Annotated[str, Field(max_length=64)] | None = None
    reason: Annotated[str, Field(max_length=300)] = ''


class ReplanProposal(LLMModel):
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    changes: list[ReplanChange] = Field(default_factory=list, max_length=30)
