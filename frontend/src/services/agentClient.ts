/**
 * 后端交互客户端：所有网络调用集中在这一层。
 * - SSE 解析（/api/chat 与 /api/runs/{id}/resume）
 * - 人工分类确认（文件导入任务见 billImports.ts）
 * 组件不直接接触 fetch，后续更换基址、加鉴权或重试只需改这里。
 */
import type { AgentEvent } from "../tools/types"

/**
 * 后端地址。默认与前端同源（空字符串），由 vite.config.ts 的 /api 代理转发到
 * 127.0.0.1:8000 —— 避免跨域预检被后端鉴权拦截，也无需额外配置。
 * 需要直连其他后端（跨域部署）时设置 VITE_API_BASE 为完整地址，
 * 并把该地址加入后端 CORS_ORIGINS。
 */
export const API_BASE: string = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "")

/** 用户令牌（localStorage 持久化）。登录成功后由后端签发，所有请求经 Bearer 携带。 */
const TOKEN_KEY = "copilot_access_token"
const USER_KEY = "copilot_user"

export interface CurrentUser {
  id: number
  username: string
}

export function getAccessToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? ""
  } catch {
    return ""
  }
}

export function setAccessToken(token: string): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* localStorage 不可用时静默降级 */
  }
}

export function getCurrentUser(): CurrentUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as CurrentUser) : null
  } catch {
    return null
  }
}

export function setCurrentUser(user: CurrentUser | null): void {
  try {
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
    else localStorage.removeItem(USER_KEY)
  } catch {
    /* ignore */
  }
}

export function isLoggedIn(): boolean {
  return getAccessToken() !== ""
}

/** 登出：清空令牌与用户信息。 */
export function logout(): void {
  setAccessToken("")
  setCurrentUser(null)
}

/** 登录/注册成功后统一写入凭证。 */
function applyAuth(token: string, user: CurrentUser): void {
  setAccessToken(token)
  setCurrentUser(user)
}

/** 统一构造鉴权头：有 token 则附带 Bearer。 */
function authHeaders(): Record<string, string> {
  const token = getAccessToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/** 注册新账号，成功返回并写入凭证。 */
export async function register(username: string, password: string): Promise<CurrentUser> {
  const response = await fetch(`${API_BASE}/api/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  })
  const data = (await response.json()) as { token?: string; user?: CurrentUser; detail?: string }
  if (!response.ok || !data.token || !data.user) {
    throw new Error(data.detail || "注册失败")
  }
  applyAuth(data.token, data.user)
  return data.user
}

/** 登录，成功返回并写入凭证。 */
export async function login(username: string, password: string): Promise<CurrentUser> {
  const response = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  })
  const data = (await response.json()) as { token?: string; user?: CurrentUser; detail?: string }
  if (!response.ok || !data.token || !data.user) {
    throw new Error(data.detail || "登录失败")
  }
  applyAuth(data.token, data.user)
  return data.user
}

/** 401 未登录统一处理：清凭证并跳转登录页（由 router 守卫或调用方触发）。 */
let onUnauthorized: (() => void) | null = null

export function setOnUnauthorized(handler: (() => void) | null): void {
  onUnauthorized = handler
}

function handleUnauthorized(): void {
  logout()
  if (onUnauthorized) onUnauthorized()
}

/** 校验当前令牌是否仍有效，返回用户信息。 */
export async function fetchMe(): Promise<CurrentUser> {
  const response = await fetch(`${API_BASE}/api/auth/me`, { headers: authHeaders() })
  const data = (await response.json()) as CurrentUser & { detail?: string }
  if (!response.ok) throw new Error(data.detail || "登录已失效")
  return data
}

async function consume(response: Response, onEvent: (event: AgentEvent) => void): Promise<void> {
  const reader = response.body?.getReader()
  if (!reader) throw new Error("浏览器不支持流式响应")
  const decoder = new TextDecoder()
  let buffer = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split("\n\n")
    buffer = blocks.pop() || ""
    for (const block of blocks) {
      const line = block.split("\n").find((item) => item.startsWith("data: "))
      if (!line) continue
      const data = line.slice(6)
      if (data === "[DONE]") continue
      let event: AgentEvent
      try {
        event = JSON.parse(data) as AgentEvent
      } catch {
        continue
      }
      onEvent(event)
    }
  }
}

async function postJson(path: string, body: unknown): Promise<Response> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(body),
  })
  if (response.status === 401) handleUnauthorized()
  return response
}

/** 带鉴权的通用 fetch：自动附加 Bearer，401 时清凭证并跳登录。 */
export async function authedFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(url, {
    ...init,
    headers: { ...authHeaders(), ...(init.headers || {}) },
  })
  if (response.status === 401) handleUnauthorized()
  return response
}

export async function transcribeAudio(recording: Blob, signal: AbortSignal): Promise<string> {
  const response = await authedFetch(API_BASE + "/api/speech/transcribe", {
    method: "POST", body: recording, signal,
  })
  const result = await response.json().catch(() => null)
  if (!response.ok) {
    const message = typeof result?.detail === "string" ? result.detail : `语音转写失败（HTTP ${response.status}）`
    const requestId = result?.request_id
    throw new Error(requestId && response.status >= 500 ? `${message}（请求编号 ${requestId}）` : message)
  }
  if (typeof result?.text !== "string" || !result.text.trim()) throw new Error("未识别到语音，请重试")
  return result.text.trim()
}

/** 发送一条用户消息，逐事件回调；sessionId 用于多轮上下文衔接（缺省=新会话）。
 * 返回 { queued }：true 表示当前会话有执行流在跑，消息已进入后端追加队列
 * （检查点注入，将在当前任务的下一轮生效）；false 表示正常流式返回。 */
export async function postMessage(
  text: string,
  sessionId: string | undefined,
  onEvent: (event: AgentEvent) => void,
  images: File[] = [],
  onAccepted?: () => void,
): Promise<{ queued: boolean }> {
  let response: Response
  if (images.length) {
    const body = new FormData()
    body.append("message", text)
    if (sessionId) body.append("session_id", sessionId)
    for (const image of images) body.append("images", image)
    response = await authedFetch(API_BASE + "/api/chat/images", { method: "POST", body })
  } else {
    response = await postJson("/api/chat", { message: text, session_id: sessionId })
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const message = typeof data?.detail === "string" ? data.detail : `请求失败（HTTP ${response.status}）`
    const id = data?.request_id
    throw new Error(id && response.status >= 500 ? `${message}（请求编号 ${id}）` : message)
  }
  onAccepted?.()
  const contentType = response.headers.get("content-type") || ""
  if (contentType.includes("application/json")) {
    // 会话忙：后端返回 {queued:true}，消息排队等待注入（非 SSE）
    return { queued: true }
  }
  await consume(response, onEvent)
  return { queued: false }
}

/** 恢复一次等待审批的运行 */
export async function resume(
  runId: string,
  approvalId: string,
  decision: "approve" | "reject",
  onEvent: (event: AgentEvent) => void,
): Promise<void> {
  const response = await postJson(`/api/runs/${runId}/resume`, {
    approval_id: approvalId,
    decision,
  })
  if (!response.ok) throw new Error(`审批恢复失败（HTTP ${response.status}）`)
  await consume(response, onEvent)
}

/** 人工确认账单分类（后端保证不会被后续导入/模型覆盖） */
export async function confirmCategory(billId: number, category: string): Promise<unknown> {
  const response = await postJson(`/api/bills/${billId}/category`, {
    category,
    confirmed: true,
  })
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "分类保存失败")
  }
  return data
}

/** 随手记：直接写入一笔账单（不走 Agent/模型），source=manual */
export interface AddBillInput {
  amount: number
  direction: "expense" | "income"
  category: string
  merchant?: string
  note?: string
}

export async function addBill(input: AddBillInput): Promise<unknown> {
  const response = await postJson("/api/bills", input)
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "手记保存失败")
  }
  return data
}

/** 将跟踪卡标记为已完成（看板拖拽到「已完成」区） */
export async function completeCard(cardId: number): Promise<unknown> {
  const response = await authedFetch(`${API_BASE}/api/cards/${cardId}/complete`, {
    method: "POST",
  })
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "卡片完成失败")
  }
  return data
}

/** 看板直连新建跟踪卡（确定性录入，不走 Agent/审批） */
export interface CreateCardInput {
  category: string
  purpose: "报销" | "退款" | "待退订" | "AA" | "待处理"
  direction?: "expense" | "income"
  counterparty?: string
  amount?: number
  note?: string
  lane?: string
}

export async function createTrackingCard(input: CreateCardInput): Promise<unknown> {
  const response = await postJson("/api/cards", input)
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "新建卡片失败")
  }
  return data
}

/** 删除已完成卡片（仅 done 状态；不可恢复） */
export async function deleteCard(cardId: number): Promise<void> {
  const response = await authedFetch(`${API_BASE}/api/cards/${cardId}`, {
    method: "DELETE",
  })
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "删除失败")
  }
}

/** 看板卡片（直读端点 /api/cards 返回，字段与 Agent 工具一致） */
export interface TrackingCardItem {
  id: number
  bill_id: number | null
  category: string
  purpose: string
  note: string
  status: string
  direction: string
  transaction_type: string
  counterparty: string
  amount: string | null
  occurred_at: string
}

/** 直读事务卡片列表（不走 Agent 对话；status 缺省返回全部） */
export async function getCards(params: { status?: "active" | "done" } = {}): Promise<TrackingCardItem[]> {
  const qs = new URLSearchParams()
  if (params.status) qs.set("status", params.status)
  const url = `${API_BASE}/api/cards${qs.toString() ? `?${qs.toString()}` : ""}`
  const response = await authedFetch(url)
  if (!response.ok) throw new Error(`卡片查询失败（HTTP ${response.status}）`)
  const data = (await response.json()) as { items: TrackingCardItem[] }
  return data.items
}

/** 日程视图：某类型 */
export interface EventItem {
  id: number
  title: string
  start_at: string
  end_at: string
  location: string
  note: string
  status: "active" | "done"
}

/** 查询日程（只读端点 /api/events；status=active|done|all） */
export async function getEvents(params: {
  start_date?: string
  end_date?: string
  status?: "active" | "done" | "all"
} = {}): Promise<EventItem[]> {
  const qs = new URLSearchParams()
  if (params.start_date) qs.set("start_date", params.start_date)
  if (params.end_date) qs.set("end_date", params.end_date)
  if (params.status && params.status !== "all") qs.set("status", params.status)
  const url = `${API_BASE}/api/events${qs.toString() ? `?${qs.toString()}` : ""}`
  const response = await authedFetch(url)
  if (!response.ok) throw new Error(`日程查询失败（HTTP ${response.status}）`)
  const data = (await response.json()) as { items: EventItem[] }
  return data.items
}

/* ---------- 日历直连写接口 ----------
 * 日历表单是用户手填的确定性录入，参数不需要模型推断，因此直接打 REST，
 * 不走 postMessage + HITL 审批（与看板 cards 接口同一范式）。
 * 对话区用自然语言创建日程仍走 Agent 工具 + 人工确认，那条链路不变。
 */

export interface CreateEventInput {
  title: string
  start_at: string
  end_at?: string
  location?: string
  note?: string
}

/** 后端 UpdateEventArgs 要求 body 自带 event_id，端点会校验它与路径一致。 */
export interface UpdateEventInput {
  event_id: number
  title?: string
  start_at?: string
  end_at?: string
  location?: string
  note?: string
}

async function eventResponse(response: Response, fallback: string): Promise<EventItem> {
  const data = (await response.json()) as EventItem & { detail?: unknown }
  if (!response.ok) {
    const detail = typeof data.detail === "string"
      ? data.detail
      : Array.isArray(data.detail) ? "参数校验失败，请检查时间格式" : fallback
    throw new Error(detail)
  }
  return data
}

export async function createEvent(input: CreateEventInput): Promise<EventItem> {
  return eventResponse(await postJson("/api/events", input), "日程新建失败")
}

export async function completeEvent(eventId: number): Promise<EventItem> {
  const response = await authedFetch(`${API_BASE}/api/events/${eventId}/complete`, { method: "POST" })
  return eventResponse(response, "标记完成失败")
}

export async function updateEvent(eventId: number, input: UpdateEventInput): Promise<EventItem> {
  const response = await authedFetch(`${API_BASE}/api/events/${eventId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  })
  return eventResponse(response, "日程修改失败")
}

/** 长期记忆条目 */
export interface MemoryItem {
  key: string
  value: string
  updated_at: string
}

/** 列出全部长期记忆（设置页） */
export async function getMemories(): Promise<MemoryItem[]> {
  const response = await authedFetch(`${API_BASE}/api/memory`)
  if (!response.ok) throw new Error(`记忆查询失败（HTTP ${response.status}）`)
  const data = (await response.json()) as { items: MemoryItem[] }
  return data.items
}

/** 新增/覆盖一条记忆 */
export async function upsertMemory(key: string, value: string): Promise<MemoryItem> {
  const response = await authedFetch(`${API_BASE}/api/memory`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key, value }),
  })
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "记忆保存失败")
  }
  return data as MemoryItem
}

/** 删除一条记忆 */
export async function deleteMemory(key: string): Promise<void> {
  const response = await authedFetch(`${API_BASE}/api/memory/${encodeURIComponent(key)}`, {
    method: "DELETE",
  })
  if (!response.ok) {
    const data = (await response.json()) as unknown
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "记忆删除失败")
  }
}

/** 消费报表：分类占比条目 */
export interface ReportCategoryItem {
  category: string
  amount: string
  amount_cents: number
}

/** 消费报表：月度收支条目 */
export interface ReportMonthItem {
  month: string
  expense: string
  income: string
  expense_cents: number
  income_cents: number
}

/** 消费报表汇总 */
export interface ReportSummary {
  total_expense: string
  total_income: string
  bill_count: number
  total_expense_cents: number
  total_income_cents: number
  categories: ReportCategoryItem[]
  monthly: ReportMonthItem[]
  mode: string
  warnings: string[]
}

/** 获取消费报表汇总（可选日期区间，闭区间） */
export async function getReportSummary(params: {
  start_date?: string
  end_date?: string
  mode?: string
} = {}): Promise<ReportSummary> {
  const qs = new URLSearchParams()
  if (params.start_date) qs.set("start_date", params.start_date)
  if (params.end_date) qs.set("end_date", params.end_date)
  if (params.mode) qs.set("mode", params.mode)
  const url = `${API_BASE}/api/reports/summary${qs.toString() ? `?${qs.toString()}` : ""}`
  const response = await authedFetch(url)
  if (!response.ok) throw new Error(`报表查询失败（HTTP ${response.status}）`)
  return (await response.json()) as ReportSummary
}

/* ===== 知识库（RAG）===== */

/** 知识库文档元数据（列表/详情/轮询状态用）。status: pending | ready | failed */
export interface KnowledgeDocumentItem {
  id: number
  title: string
  source_type: string // file | paste
  filename: string | null
  file_size: number | null
  status: string
  error_message: string | null
  chunk_count: number
  created_at: string
  updated_at: string
}

/** 摄入受理结果（异步摄入，立即返回 pending） */
export interface IngestResponse {
  doc_id: number
  status: string
  existing?: boolean
}

/** 列出知识库文档（按创建时间倒序） */
export async function listKnowledgeDocuments(): Promise<KnowledgeDocumentItem[]> {
  const response = await authedFetch(`${API_BASE}/api/knowledge/documents`)
  if (!response.ok) throw new Error(`文档列表查询失败（HTTP ${response.status}）`)
  const data = (await response.json()) as { items: KnowledgeDocumentItem[] }
  return data.items
}

/** 单个文档详情（轮询摄入状态用） */
export async function getKnowledgeDocument(docId: number): Promise<KnowledgeDocumentItem> {
  const response = await authedFetch(`${API_BASE}/api/knowledge/documents/${docId}`)
  if (!response.ok) throw new Error(`文档查询失败（HTTP ${response.status}）`)
  return (await response.json()) as KnowledgeDocumentItem
}

/** 上传文件摄入（txt/md/docx/pdf），立即返回 pending，后台异步向量化 */
export async function uploadKnowledgeFile(file: File, title?: string,
  progress?: (percent: number, text: string) => void, signal?: AbortSignal,
  onSession?: (id: string) => void): Promise<IngestResponse> {
  if (!file.size || file.size > 256 * 1024 * 1024) throw new Error("请选择不超过 256MB 的非空文件")
  const hash = async (blob: Blob): Promise<string> => Array.from(new Uint8Array(
    await crypto.subtle.digest("SHA-256", await blob.arrayBuffer())
  )).map((byte) => byte.toString(16).padStart(2, "0")).join("")
  const endpoint = `${API_BASE}/api/knowledge/uploads`
  async function call(url: string, init?: RequestInit): Promise<any> {
    const response = await authedFetch(url, { ...init, signal })
    const data = await response.json()
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `上传失败（${response.status}）`)
    return data
  }
  progress?.(0, "正在校验文件…")
  const sha256 = await hash(file)
  if (signal?.aborted) throw new DOMException("已暂停", "AbortError")
  const upload = await call(endpoint, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: file.name, title: title || "", size: file.size, sha256 }) })
  if (upload.doc_id != null) return upload
  onSession?.(upload.upload_id)
  const received = new Set<number>(upload.received)
  const total = Math.ceil(file.size / upload.chunk_size)
  progress?.(Math.floor(received.size / total * 100), `恢复 ${received.size}/${total} 个分片`)
  for (let part = 0; part < total; part++) {
    if (received.has(part)) continue
    const blob = file.slice(part * upload.chunk_size, (part + 1) * upload.chunk_size)
    const digest = await hash(blob)
    for (let attempt = 0; ; attempt++) {
      try {
        await call(`${endpoint}/${upload.upload_id}/parts/${part}`, { method: "PUT", body: blob,
          headers: { "Content-Type": "application/octet-stream", "X-Chunk-SHA256": digest } })
        break
      } catch (error) {
        if (signal?.aborted || attempt >= 2) throw error
        await new Promise((resolve) => setTimeout(resolve, 1000 * 2 ** attempt))
      }
    }
    received.add(part)
    progress?.(Math.floor(received.size / total * 100), `上传 ${received.size}/${total} 个分片`)
  }
  progress?.(100, "正在合并校验…")
  return call(`${endpoint}/${upload.upload_id}/complete`, { method: "POST" })
}

export async function cancelKnowledgeUpload(id: string): Promise<void> {
  const response = await authedFetch(`${API_BASE}/api/knowledge/uploads/${id}`, { method: "DELETE" })
  if (!response.ok && response.status !== 404 && response.status !== 410) throw new Error("取消上传失败，请重试")
}

/** 粘贴文本摄入，立即返回 pending，后台异步向量化 */
export async function ingestKnowledgeText(title: string, text: string): Promise<IngestResponse> {
  const response = await postJson("/api/knowledge/documents/text", { title, text })
  const data = (await response.json()) as unknown
  if (!response.ok) {
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "文本入库失败")
  }
  return data as IngestResponse
}

/** 删除文档（块级联删除，真删不可恢复） */
export async function deleteKnowledgeDocument(docId: number): Promise<void> {
  const response = await authedFetch(`${API_BASE}/api/knowledge/documents/${docId}`, {
    method: "DELETE",
  })
  if (!response.ok) {
    const data = (await response.json()) as unknown
    const detail = (data as { detail?: string })?.detail
    throw new Error(detail || "文档删除失败")
  }
}
