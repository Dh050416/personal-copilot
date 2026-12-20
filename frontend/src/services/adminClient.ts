import { http, httpErrorText } from "./http"

export interface AdminOverview {
  users: number
  admins: number
  tasks: number
  open_tasks: number
  plans: number
  active_plans: number
  preferences: number
  reviews: number
  bills: number
  events: number
  knowledge_documents: number
  memories: number
  updated_at: string
}

export interface AdminUser {
  id: number
  username: string
  role: "user" | "admin"
  created_at: string
  task_count: number
  plan_count: number
  preference_count: number
}

export interface RuntimeSettings {
  planning_model_name: string
  review_model_name: string
  model_temperature: number
  model_max_tokens: number
  agent_max_steps: number
  agent_max_tool_calls: number
  planning_enabled: boolean
  preference_extraction_enabled: boolean
  announcement: string
}

export interface BackupInfo {
  name: string
  size: number
  created_at: string
}

export interface PublicRuntime {
  announcement: string
  planning_enabled: boolean
}

async function call<T>(fn: () => Promise<{ data: T }>, fallback: string): Promise<T> {
  try {
    return (await fn()).data
  } catch (error) {
    throw new Error(httpErrorText(error, fallback))
  }
}

export const adminApi = {
  overview: () => call<AdminOverview>(() => http.get("/api/admin/overview"), "统计加载失败"),
  users: () => call<AdminUser[]>(() => http.get("/api/admin/users"), "用户加载失败"),
  updateRole: (id: number, role: "user" | "admin") =>
    call<AdminUser>(() => http.patch(`/api/admin/users/${id}/role`, { role }), "角色修改失败"),
  deleteUser: (id: number) => call<void>(() => http.delete(`/api/admin/users/${id}`), "用户注销失败"),
  settings: () => call<RuntimeSettings>(() => http.get("/api/admin/settings"), "配置加载失败"),
  saveSettings: (data: RuntimeSettings) =>
    call<RuntimeSettings>(() => http.put("/api/admin/settings", data), "配置保存失败"),
  backups: () => call<BackupInfo[]>(() => http.get("/api/admin/backups"), "备份列表加载失败"),
  createBackup: () => call<BackupInfo>(() => http.post("/api/admin/backups", {}), "备份执行失败"),
}

export async function fetchPublicRuntime(): Promise<PublicRuntime> {
  try {
    const { data } = await http.get<PublicRuntime>("/api/runtime")
    return data
  } catch {
    return { announcement: "", planning_enabled: true }
  }
}
