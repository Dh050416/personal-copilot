import { createRouter, createWebHashHistory } from "vue-router"
import ChatView from "../views/ChatView.vue"
import BoardView from "../views/BoardView.vue"
import BillsView from "../views/BillsView.vue"
import ReportsView from "../views/ReportsView.vue"
import CalendarView from "../views/CalendarView.vue"
import SettingsView from "../views/SettingsView.vue"
import KnowledgeView from "../views/KnowledgeView.vue"
import DailyNewsView from "../views/DailyNewsView.vue"
import LoginView from "../views/LoginView.vue"
import { fetchMe, getCurrentUser, isLoggedIn } from "../services/agentClient"

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView, meta: { public: true } },
    { path: "/privacy", name: "privacy", component: () => import("../views/PrivacyView.vue"), meta: { public: true } },
    { path: "/", name: "chat", component: ChatView },
    { path: "/board", name: "board", component: BoardView },
    {
      path: "/personal", component: () => import("../views/PersonalView.vue"),
      children: [
        { path: "", redirect: { name: "personal-tasks" } },
        { path: "tasks", name: "personal-tasks", component: () => import("../views/PersonalTasks.vue") },
        { path: "plans", name: "personal-plans", component: () => import("../views/PersonalPlans.vue") },
        { path: "goals", name: "personal-goals", component: () => import("../views/PersonalGoals.vue") },
        { path: "reviews", name: "personal-reviews", component: () => import("../views/PersonalReviews.vue") },
      ],
    },
    { path: "/bills", name: "bills", component: BillsView },
    { path: "/reports", name: "reports", component: ReportsView },
    { path: "/calendar", name: "calendar", component: CalendarView },
    { path: "/knowledge", name: "knowledge", component: KnowledgeView },
    { path: "/daily-news", name: "daily-news", component: DailyNewsView },
    { path: "/settings", name: "settings", component: SettingsView },
    { path: "/admin", name: "admin", component: () => import("../views/AdminView.vue"), meta: { admin: true } },
  ],
})

// 全局守卫：未登录一律跳登录页（登录页本身放行）；管理端额外校验 admin 角色。
router.beforeEach(async (to) => {
  if (to.meta.public) return true
  if (!isLoggedIn()) return { name: "login" }
  if (to.meta.admin) {
    let role = getCurrentUser()?.role
    try {
      const user = await fetchMe()
      role = user.role
    } catch {
      return { name: "login" }
    }
    if (role !== "admin") return { name: "chat" }
  }
  return true
})

export default router
