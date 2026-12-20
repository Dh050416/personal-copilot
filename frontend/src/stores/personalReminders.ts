import { defineStore } from "pinia"
import { ref } from "vue"
import { getAccessToken, getCurrentUser } from "../services/agentClient"
import { personalApi, type Reminder } from "../services/personalClient"
import { errorText } from "../composables/personalFormat"

const NOTIFIED_KEY_PREFIX = "copilot_notified_reminders"

function notifiedKey(): string {
  return `${NOTIFIED_KEY_PREFIX}:${getCurrentUser()?.id ?? "anon"}`
}

function readNotified(): Set<number> {
  try {
    const raw = localStorage.getItem(notifiedKey())
    const list = raw ? (JSON.parse(raw) as unknown[]) : []
    return new Set(list.filter((id): id is number => typeof id === "number"))
  } catch {
    return new Set()
  }
}

function saveNotified(ids: Set<number>): void {
  try {
    const values = Array.from(ids).slice(-300)
    localStorage.setItem(notifiedKey(), JSON.stringify(values))
  } catch {
    /* ignore */
  }
}

/** 浏览器桌面通知是否可用；支持请求权限。 */
export function notificationSupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window
}

export function notificationPermission(): NotificationPermission | "unsupported" {
  if (!notificationSupported()) return "unsupported"
  return Notification.permission
}

export async function requestNotificationPermission(): Promise<NotificationPermission | "unsupported"> {
  if (!notificationSupported()) return "unsupported"
  if (Notification.permission === "granted") return "granted"
  if (Notification.permission === "denied") return "denied"
  try {
    return await Notification.requestPermission()
  } catch {
    return Notification.permission
  }
}

export const usePersonalReminders = defineStore("personal-reminders", () => {
  const items = ref<Reminder[]>([])
  const error = ref("")
  let sequence = 0

  function notify(items: Reminder[]): void {
    if (!notificationSupported() || Notification.permission !== "granted") return
    const notified = readNotified()
    let changed = false
    for (const item of items) {
      if (notified.has(item.id)) continue
      notified.add(item.id)
      changed = true
      const title = item.kind === "follow_up" ? "任务跟进提醒" : "任务开工提醒"
      try {
        new Notification(`${title}：${item.task_title}`, {
          body: `${new Date(item.fire_at).toLocaleString()} 到时间了，点击查看任务`,
          tag: `reminder-${item.id}`,
        })
      } catch {
        /* 部分浏览器需 Service Worker 才允许构造 Notification，忽略即可 */
      }
    }
    if (changed) saveNotified(notified)
  }

  async function refresh() {
    const token = getAccessToken()
    const request = ++sequence
    if (!token) return
    try {
      const reminders: Reminder[] = []
      for (let offset = 0; ; offset += 100) {
        const page = await personalApi.reminders(offset)
        reminders.push(...page)
        if (request !== sequence || token !== getAccessToken()) return
        if (page.length < 100) break
      }
      items.value = reminders
      error.value = ""
      notify(reminders)
    } catch (cause) {
      if (request === sequence && token === getAccessToken()) error.value = errorText(cause)
    }
  }

  async function read(id: number) {
    const token = getAccessToken()
    await personalApi.readReminder(id)
    if (token !== getAccessToken()) return
    ++sequence
    items.value = items.value.filter(item => item.id !== id)
  }

  function reset() {
    ++sequence
    items.value = []
    error.value = ""
  }

  return { items, error, refresh, read, reset }
})
