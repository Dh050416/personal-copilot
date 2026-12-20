/**
 * Axios 实例：统一基址、鉴权头注入与 401 失效处理。
 * SSE 流式响应与大文件分片上传仍走原生 fetch（浏览器 XHR/axios 不适合流式读取），
 * 其余 JSON 接口统一经此客户端（planning/admin/个人数据等）。
 */
import axios, { AxiosError, type AxiosRequestConfig } from "axios"

export const API_BASE: string = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "")

const TOKEN_KEY = "copilot_access_token"
const USER_KEY = "copilot_user"

let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export const http = axios.create({
  baseURL: API_BASE,
  timeout: 60_000,
  headers: { "Content-Type": "application/json" },
})

http.interceptors.request.use((config) => {
  let token = ""
  try {
    token = localStorage.getItem(TOKEN_KEY) ?? ""
  } catch {
    token = ""
  }
  if (token) {
    config.headers = config.headers ?? {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

http.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (error.response?.status === 401) {
      try {
        localStorage.removeItem(TOKEN_KEY)
        localStorage.removeItem(USER_KEY)
      } catch {
        /* ignore */
      }
      unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

/** 从 axios 错误中提取后端 detail（字符串或校验数组）。 */
export function httpErrorText(error: unknown, fallback = "请求失败"): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as { detail?: unknown; message?: string } | undefined
    if (typeof data?.detail === "string") return data.detail
    if (Array.isArray(data?.detail)) {
      const first = data.detail[0] as { msg?: string } | undefined
      if (first?.msg) return first.msg
    }
    if (data?.message) return data.message
    if (error.code === "ECONNABORTED") return "请求超时，请稍后重试"
    if (!error.response) return "无法连接服务器，请检查网络"
    return `${fallback}（HTTP ${error.response.status}）`
  }
  if (error instanceof Error) return error.message
  return fallback
}

export async function httpJson<T>(config: AxiosRequestConfig): Promise<T> {
  const response = await http.request<T>(config)
  return response.data
}
