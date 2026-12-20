import { http, httpErrorText } from "./http"

export type PlanStatus = "draft" | "active" | "completed" | "archived"
export type PreferenceCategory = "time" | "priority" | "style" | "avoidance" | "habit" | "other"

export interface PlanItem {
  key: string
  parent_key: string | null
  title: string
  note: string | null
  category: string | null
  estimate_minutes: number | null
  due_at: string | null
  scheduled_start: string | null
  scheduled_end: string | null
  order: number
  task_id?: number
  board_status?: string
  task_version?: number
  overdue?: boolean
  parent_task_id?: number | null
}

export interface Plan {
  id: number
  goal_id: number | null
  title: string
  raw_input: string
  requirement: {
    goal?: string
    deadline?: string | null
    constraints?: string[]
    success_criteria?: string[]
    priorities?: string[]
    assumptions?: string[]
    clarify_questions?: string[]
    preferences_used?: { id: number; category: string; content: string; similarity: number | null }[]
  }
  items: PlanItem[]
  status: PlanStatus
  source: string
  version: number
  created_at: string
  updated_at: string
  task_total: number
  task_done: number
}

export interface PlanRisk {
  plan_id: number
  as_of: string
  risk_level: "none" | "low" | "medium" | "high"
  summary: string
  overdue: { task_id: number | null; title: string; due_at: string | null; reason: string }[]
  at_risk: { task_id: number | null; title: string; due_at: string | null; reason: string }[]
}

export interface PlanRevision {
  id: number
  plan_id: number
  trigger: string
  reason: string
  status: "proposed" | "applied" | "dismissed"
  before_snapshot: Record<string, unknown>[]
  after_snapshot: {
    summary?: string
    changes?: { task_id: number; new_due_at?: string | null; new_scheduled_start?: string | null; new_scheduled_end?: string | null; reason?: string }[]
    applied?: Record<string, unknown>[]
  }
  created_at: string
  applied_at: string | null
}

export interface Preference {
  id: number
  category: PreferenceCategory
  content: string
  source: string
  source_id: number | null
  confidence: number
  has_embedding: boolean
  created_at: string
  updated_at: string
}

export interface PreferenceRecall {
  id: number
  category: PreferenceCategory
  content: string
  similarity: number | null
}

async function call<T>(fn: () => Promise<{ data: T }>, fallback: string): Promise<T> {
  try {
    return (await fn()).data
  } catch (error) {
    throw new Error(httpErrorText(error, fallback))
  }
}

export const planningApi = {
  generate: (raw_input: string, timezone = "Asia/Shanghai", goal_id?: number | null) =>
    call<Plan>(() => http.post("/api/planning/plans/generate", { raw_input, timezone, goal_id: goal_id ?? null }), "生成规划失败"),
  list: (status?: PlanStatus) =>
    call<Plan[]>(() => http.get("/api/planning/plans", { params: status ? { status } : {} }), "规划列表加载失败"),
  get: (id: number) => call<Plan>(() => http.get(`/api/planning/plans/${id}`), "规划详情加载失败"),
  activate: (id: number, version: number) =>
    call<Plan>(() => http.post(`/api/planning/plans/${id}/activate`, { version }), "确认规划失败"),
  archive: (id: number, version: number) =>
    call<Plan>(() => http.post(`/api/planning/plans/${id}/archive`, { version }), "归档规划失败"),
  restore: (id: number, version: number) =>
    call<Plan>(() => http.post(`/api/planning/plans/${id}/restore`, { version }), "恢复规划失败"),
  risks: (id: number) => call<PlanRisk>(() => http.get(`/api/planning/plans/${id}/risks`), "风险检查失败"),
  replan: (id: number, hint?: string, timezone = "Asia/Shanghai") =>
    call<PlanRevision>(() => http.post(`/api/planning/plans/${id}/replan`, { hint: hint || null, timezone }), "生成重规划建议失败"),
  revisions: (id: number) =>
    call<PlanRevision[]>(() => http.get(`/api/planning/plans/${id}/revisions`), "重规划记录加载失败"),
  applyRevision: (planId: number, revisionId: number, planVersion?: number) =>
    call<Plan>(
      () => http.post(`/api/planning/plans/${planId}/revisions/${revisionId}/apply`,
        planVersion ? { plan_version: planVersion } : {}),
      "应用重规划失败",
    ),
  dismissRevision: (planId: number, revisionId: number) =>
    call<PlanRevision>(() => http.post(`/api/planning/plans/${planId}/revisions/${revisionId}/dismiss`, {}), "忽略建议失败"),
  preferences: () => call<Preference[]>(() => http.get("/api/planning/preferences"), "偏好加载失败"),
  addPreference: (category: PreferenceCategory, content: string) =>
    call<Preference>(() => http.post("/api/planning/preferences", { category, content }), "偏好保存失败"),
  deletePreference: (id: number) =>
    call<void>(() => http.delete(`/api/planning/preferences/${id}`), "偏好删除失败"),
  recall: (query: string, top_k = 5) =>
    call<PreferenceRecall[]>(() => http.post("/api/planning/preferences/recall", { query, top_k }), "偏好召回失败"),
}
