<script setup lang="ts">
import { onMounted, ref } from "vue"
import {
  adminApi,
  type AdminOverview,
  type AdminUser,
  type BackupInfo,
  type RuntimeSettings,
} from "../services/adminClient"

const overview = ref<AdminOverview | null>(null)
const users = ref<AdminUser[]>([])
const settings = ref<RuntimeSettings | null>(null)
const backups = ref<BackupInfo[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref("")
const notice = ref("")
const busyUser = ref<number | null>(null)
const backingUp = ref(false)

async function loadAll(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    const [o, u, s, b] = await Promise.all([
      adminApi.overview(),
      adminApi.users(),
      adminApi.settings(),
      adminApi.backups(),
    ])
    overview.value = o
    users.value = u
    settings.value = s
    backups.value = b
  } catch (e) {
    error.value = e instanceof Error ? e.message : "管理数据加载失败"
  } finally {
    loading.value = false
  }
}

async function changeRole(user: AdminUser, event: Event): Promise<void> {
  const role = (event.target as HTMLSelectElement).value as "user" | "admin"
  if (role === user.role) return
  busyUser.value = user.id
  error.value = ""
  try {
    await adminApi.updateRole(user.id, role)
    notice.value = `已将 ${user.username} 的角色改为 ${role}`
    await loadAll()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "角色修改失败"
    await loadAll()
  } finally {
    busyUser.value = null
  }
}

async function removeUser(user: AdminUser): Promise<void> {
  if (!window.confirm(`确定彻底删除用户「${user.username}」及其全部数据吗？此操作不可恢复。`)) return
  busyUser.value = user.id
  error.value = ""
  try {
    await adminApi.deleteUser(user.id)
    notice.value = `已注销用户 ${user.username}`
    await loadAll()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "用户注销失败"
  } finally {
    busyUser.value = null
  }
}

async function saveSettings(): Promise<void> {
  if (!settings.value) return
  saving.value = true
  error.value = ""
  notice.value = ""
  try {
    settings.value = await adminApi.saveSettings(settings.value)
    notice.value = "运行时配置已保存并立即生效。"
  } catch (e) {
    error.value = e instanceof Error ? e.message : "配置保存失败"
  } finally {
    saving.value = false
  }
}

async function createBackup(): Promise<void> {
  backingUp.value = true
  error.value = ""
  try {
    const info = await adminApi.createBackup()
    notice.value = `备份完成：${info.name}（${(info.size / 1024).toFixed(1)} KB）`
    backups.value = await adminApi.backups()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "备份失败"
  } finally {
    backingUp.value = false
  }
}

function fmtTime(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString()
}

const OVERVIEW_ITEMS: { key: keyof AdminOverview; label: string }[] = [
  { key: "users", label: "用户数" },
  { key: "admins", label: "管理员" },
  { key: "tasks", label: "任务总数" },
  { key: "open_tasks", label: "未完成任务" },
  { key: "plans", label: "规划总数" },
  { key: "active_plans", label: "执行中规划" },
  { key: "preferences", label: "偏好条目" },
  { key: "reviews", label: "复盘记录" },
  { key: "bills", label: "账单记录" },
  { key: "events", label: "日程" },
  { key: "knowledge_documents", label: "知识库文档" },
  { key: "memories", label: "长期记忆" },
]

onMounted(() => {
  void loadAll()
})
</script>

<template>
  <div class="admin-view">
    <div class="page-head card">
      <div>
        <h1 class="page-title">管理员后台</h1>
        <p class="muted">用户与权限、模型与 Agent 运行时参数、运营统计与数据库备份。</p>
      </div>
      <button class="btn" :disabled="loading" @click="loadAll">{{ loading ? "加载中…" : "刷新" }}</button>
    </div>

    <p v-if="error" class="admin-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="admin-notice">{{ notice }}</p>

    <section v-if="overview" class="card">
      <h2 class="section-title">运营统计</h2>
      <div class="stat-grid">
        <div v-for="item in OVERVIEW_ITEMS" :key="item.key" class="stat-cell">
          <div class="stat-value">{{ overview[item.key] }}</div>
          <div class="stat-label">{{ item.label }}</div>
        </div>
      </div>
      <p class="muted">统计时间：{{ fmtTime(overview.updated_at) }}</p>
    </section>

    <section class="card">
      <h2 class="section-title">用户与权限</h2>
      <div class="table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>用户名</th>
              <th>角色</th>
              <th>任务</th>
              <th>规划</th>
              <th>偏好</th>
              <th>注册时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="user in users" :key="user.id">
              <td>{{ user.id }}</td>
              <td>{{ user.username }}</td>
              <td>
                <select
                  class="select"
                  :value="user.role"
                  :disabled="busyUser === user.id"
                  @change="changeRole(user, $event)"
                >
                  <option value="user">普通用户</option>
                  <option value="admin">管理员</option>
                </select>
              </td>
              <td>{{ user.task_count }}</td>
              <td>{{ user.plan_count }}</td>
              <td>{{ user.preference_count }}</td>
              <td>{{ fmtTime(user.created_at) }}</td>
              <td>
                <button class="btn btn-mini btn-danger" :disabled="busyUser === user.id" @click="removeUser(user)">
                  删除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section v-if="settings" class="card">
      <h2 class="section-title">模型与 Agent 运行时配置</h2>
      <p class="muted">保存后立即对当前进程生效；留空的模型名沿用环境变量默认模型。</p>
      <div class="settings-grid">
        <label class="field">
          <span class="field-label">规划模型名</span>
          <input v-model="settings.planning_model_name" class="input" placeholder="留空沿用默认模型" />
        </label>
        <label class="field">
          <span class="field-label">复盘/偏好模型名</span>
          <input v-model="settings.review_model_name" class="input" placeholder="留空沿用默认复盘模型" />
        </label>
        <label class="field">
          <span class="field-label">模型温度（0 ~ 2）</span>
          <input v-model.number="settings.model_temperature" class="input" type="number" step="0.1" min="0" max="2" />
        </label>
        <label class="field">
          <span class="field-label">最大输出 tokens</span>
          <input v-model.number="settings.model_max_tokens" class="input" type="number" min="128" max="32768" />
        </label>
        <label class="field">
          <span class="field-label">Agent 最大步数</span>
          <input v-model.number="settings.agent_max_steps" class="input" type="number" min="1" max="30" />
        </label>
        <label class="field">
          <span class="field-label">单次运行工具调用上限</span>
          <input v-model.number="settings.agent_max_tool_calls" class="input" type="number" min="1" max="500" />
        </label>
        <label class="field checkbox-field">
          <input v-model="settings.planning_enabled" type="checkbox" />
          <span>启用智能规划（关闭后规划接口与工具不可用）</span>
        </label>
        <label class="field checkbox-field">
          <input v-model="settings.preference_extraction_enabled" type="checkbox" />
          <span>复盘保存后自动抽取偏好</span>
        </label>
        <label class="field field-wide">
          <span class="field-label">全站公告（显示在顶栏）</span>
          <input v-model="settings.announcement" class="input" maxlength="500" placeholder="留空不显示" />
        </label>
      </div>
      <div class="action-row">
        <button class="btn btn-primary" :disabled="saving" @click="saveSettings">
          {{ saving ? "保存中…" : "保存并应用" }}
        </button>
      </div>
    </section>

    <section class="card">
      <div class="row-between">
        <h2 class="section-title">数据库备份</h2>
        <button class="btn btn-primary" :disabled="backingUp" @click="createBackup">
          {{ backingUp ? "备份中…" : "立即备份" }}
        </button>
      </div>
      <p class="muted">使用 pg_dump 导出到服务器 data/backups/ 目录；请定期把备份文件转存到安全位置。</p>
      <ul v-if="backups.length" class="backup-list">
        <li v-for="item in backups" :key="item.name">
          <span>{{ item.name }}</span>
          <span class="muted">{{ (item.size / 1024).toFixed(1) }} KB · {{ fmtTime(item.created_at) }}</span>
        </li>
      </ul>
      <p v-else class="muted">暂无备份文件。</p>
    </section>
  </div>
</template>

<style scoped>
.admin-view { display: flex; flex-direction: column; gap: 16px; max-width: 1100px; margin: 0 auto; padding: 20px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px 22px; }
.page-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.page-title { font-size: 20px; margin: 0; }
.section-title { font-size: 15px; margin: 0 0 10px; }
.muted { color: var(--text-2); font-size: 13px; margin: 4px 0 0; }
.admin-error { color: var(--danger); font-size: 13px; margin: 0; }
.admin-notice { color: var(--success); font-size: 13px; margin: 0; }
.stat-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 10px; margin-bottom: 8px; }
.stat-cell { background: var(--surface-soft); border-radius: var(--radius-sm); padding: 10px 12px; }
.stat-value { font-size: 22px; font-weight: 600; color: var(--text-1); }
.stat-label { font-size: 12px; color: var(--text-2); margin-top: 2px; }
.table-wrap { overflow-x: auto; }
.admin-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.admin-table th, .admin-table td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }
.admin-table th { color: var(--text-2); font-weight: 500; }
.settings-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; margin-top: 10px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field-label { font-size: 12px; color: var(--text-2); }
.field-wide { grid-column: 1 / -1; }
.checkbox-field { flex-direction: row; align-items: center; gap: 8px; font-size: 13px; color: var(--text-1); }
.input, .select {
  border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 7px 10px;
  font-size: 13px; background: var(--surface); color: var(--text-1);
}
.action-row { margin-top: 14px; display: flex; justify-content: flex-end; }
.row-between { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.btn {
  border: 1px solid var(--border); background: var(--surface); color: var(--text-1);
  border-radius: var(--radius-sm); padding: 7px 14px; font-size: 13px; cursor: pointer;
}
.btn:hover:not(:disabled) { background: var(--surface-hover); }
.btn:disabled { opacity: 0.6; cursor: not-allowed; }
.btn-primary { background: var(--primary); border-color: var(--primary); color: #fff; }
.btn-mini { padding: 3px 10px; font-size: 12px; }
.btn-danger { color: var(--danger); border-color: var(--danger); }
.backup-list { list-style: none; padding: 0; margin: 10px 0 0; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.backup-list li { display: flex; justify-content: space-between; gap: 10px; padding: 6px 10px; background: var(--surface-soft); border-radius: var(--radius-sm); }
</style>
