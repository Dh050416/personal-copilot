<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import { useRouter } from "vue-router"
import {
  deleteMemory,
  getMemories,
  logout,
  upsertMemory,
  type MemoryItem,
} from "../services/agentClient"
import {
  planningApi,
  type Preference,
  type PreferenceCategory,
  type PreferenceRecall,
} from "../services/planningClient"
import { deleteAccount, exportAccountData } from "../services/accountClient"
import {
  notificationPermission,
  requestNotificationPermission,
} from "../stores/personalReminders"

const router = useRouter()

const memories = ref<MemoryItem[]>([])
const loading = ref(false)
const error = ref("")
const notice = ref("")

// 新增记忆表单
const showForm = ref(false)
const form = ref({ key: "", value: "" })
const formError = ref("")
const saving = ref(false)
const deletingKey = ref<string | null>(null)

// ----- 偏好（向量记忆）-----
const preferences = ref<Preference[]>([])
const prefLoading = ref(false)
const prefError = ref("")
const prefCategory = ref<PreferenceCategory>("time")
const prefContent = ref("")
const prefSaving = ref(false)
const prefDeleting = ref<number | null>(null)
const recallQuery = ref("")
const recallResults = ref<PreferenceRecall[] | null>(null)
const recalling = ref(false)

const CATEGORY_LABEL: Record<PreferenceCategory, string> = {
  time: "时间习惯",
  priority: "优先级",
  style: "任务风格",
  avoidance: "回避项",
  habit: "习惯",
  other: "其他",
}
const CATEGORY_KEYS: PreferenceCategory[] = ["time", "priority", "style", "avoidance", "habit", "other"]

// ----- 通知 -----
const permission = ref(notificationPermission())

// ----- 隐私与数据 -----
const exporting = ref(false)
const deletePassword = ref("")
const deletingAccount = ref(false)

const permissionLabel = computed(() => {
  switch (permission.value) {
    case "granted": return "已开启"
    case "denied": return "已被浏览器拒绝（需在浏览器站点设置中允许通知）"
    case "unsupported": return "当前浏览器不支持桌面通知"
    default: return "未开启"
  }
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    memories.value = await getMemories()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "记忆加载失败"
  } finally {
    loading.value = false
  }
}

async function loadPreferences(): Promise<void> {
  prefLoading.value = true
  prefError.value = ""
  try {
    preferences.value = await planningApi.preferences()
  } catch (e) {
    prefError.value = e instanceof Error ? e.message : "偏好加载失败"
  } finally {
    prefLoading.value = false
  }
}

function openForm(): void {
  formError.value = ""
  form.value = { key: "", value: "" }
  showForm.value = true
}

function closeForm(): void {
  showForm.value = false
}

async function submit(): Promise<void> {
  formError.value = ""
  const key = form.value.key.trim()
  const value = form.value.value.trim()
  if (!key || !value) {
    formError.value = "记忆键和值都不能为空"
    return
  }
  saving.value = true
  try {
    await upsertMemory(key, value)
    closeForm()
    notice.value = `已保存记忆「${key}」`
    await load()
  } catch (e) {
    formError.value = e instanceof Error ? e.message : "保存失败"
  } finally {
    saving.value = false
  }
}

async function remove(item: MemoryItem): Promise<void> {
  if (!window.confirm(`确定删除记忆「${item.key}」吗？删除后 Agent 不再记得这条偏好。`)) return
  deletingKey.value = item.key
  try {
    await deleteMemory(item.key)
    notice.value = `已删除记忆「${item.key}」`
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "删除失败"
  } finally {
    deletingKey.value = null
  }
}

async function addPreference(): Promise<void> {
  const content = prefContent.value.trim()
  if (content.length < 2) {
    prefError.value = "请填写至少 2 个字的偏好内容"
    return
  }
  prefSaving.value = true
  prefError.value = ""
  try {
    await planningApi.addPreference(prefCategory.value, content)
    prefContent.value = ""
    notice.value = "已添加偏好，下次规划会自动召回。"
    await loadPreferences()
  } catch (e) {
    prefError.value = e instanceof Error ? e.message : "偏好保存失败"
  } finally {
    prefSaving.value = false
  }
}

async function removePreference(item: Preference): Promise<void> {
  if (!window.confirm(`确定删除偏好「${item.content}」吗？`)) return
  prefDeleting.value = item.id
  try {
    await planningApi.deletePreference(item.id)
    preferences.value = preferences.value.filter((p) => p.id !== item.id)
    notice.value = "已删除偏好。"
  } catch (e) {
    prefError.value = e instanceof Error ? e.message : "偏好删除失败"
  } finally {
    prefDeleting.value = null
  }
}

async function testRecall(): Promise<void> {
  const query = recallQuery.value.trim()
  if (!query) return
  recalling.value = true
  prefError.value = ""
  try {
    recallResults.value = await planningApi.recall(query)
  } catch (e) {
    prefError.value = e instanceof Error ? e.message : "偏好召回测试失败"
  } finally {
    recalling.value = false
  }
}

async function enableNotification(): Promise<void> {
  permission.value = await requestNotificationPermission()
  if (permission.value === "granted") notice.value = "桌面通知已开启，任务提醒到期时会弹窗提示。"
}

async function doExport(): Promise<void> {
  exporting.value = true
  error.value = ""
  try {
    await exportAccountData()
    notice.value = "数据导出已开始下载（JSON 文件）。"
  } catch (e) {
    error.value = e instanceof Error ? e.message : "导出失败"
  } finally {
    exporting.value = false
  }
}

async function doDeleteAccount(): Promise<void> {
  if (!deletePassword.value) {
    error.value = "请输入当前密码以确认注销"
    return
  }
  if (!window.confirm("注销后将彻底删除你的全部任务、目标、规划、偏好、账单、知识库与对话记录，且不可恢复。确定继续吗？")) return
  deletingAccount.value = true
  error.value = ""
  try {
    await deleteAccount(deletePassword.value)
    logout()
    router.replace({ name: "login" })
  } catch (e) {
    error.value = e instanceof Error ? e.message : "注销账号失败"
  } finally {
    deletingAccount.value = false
  }
}

function fmtTime(iso: string): string {
  if (!iso) return ""
  return iso.replace("T", " ").slice(0, 19)
}

onMounted(() => {
  void load()
  void loadPreferences()
})
</script>

<template>
  <div class="settings-view">
    <div class="page-head card">
      <div>
        <h1 class="page-title">设置与记忆</h1>
        <p class="muted">
          Agent 在对话中明确表达过的偏好与事实会沉淀为长期记忆；你可以在这里查看、修正或删除。
        </p>
      </div>
      <div class="head-actions">
        <button class="btn" :disabled="loading" @click="load">{{ loading ? "加载中…" : "刷新" }}</button>
        <button class="btn btn-primary" @click="openForm">+ 新增记忆</button>
      </div>
    </div>

    <div v-if="notice" class="card notice-bar">
      <span>{{ notice }}</span>
      <button class="btn icon-btn" title="关闭" @click="notice = ''">✕</button>
    </div>
    <p v-if="error" class="error-text">{{ error }}</p>

    <section class="card">
      <h2 class="section-title">长期记忆（{{ memories.length }} 条）</h2>
      <p v-if="loading && memories.length === 0" class="empty">加载中…</p>
      <div v-else-if="memories.length === 0" class="empty">
        还没有任何长期记忆。在对话里告诉 Agent「以后报销默认用其他分类」这类偏好，它会自动记住。
      </div>
      <ul v-else class="memory-list">
        <li v-for="m in memories" :key="m.key" class="memory-item">
          <div class="memory-key">{{ m.key }}</div>
          <div class="memory-value">{{ m.value }}</div>
          <div class="memory-meta">
            <span class="muted">更新于 {{ fmtTime(m.updated_at) }}</span>
            <button
              class="btn btn-mini btn-danger"
              :disabled="deletingKey === m.key"
              @click="remove(m)"
            >
              {{ deletingKey === m.key ? "删除中…" : "删除" }}
            </button>
          </div>
        </li>
      </ul>
    </section>

    <!-- 偏好向量记忆 -->
    <section class="card">
      <h2 class="section-title">偏好记忆（向量召回，{{ preferences.length }} 条）</h2>
      <p class="muted">
        规划前会根据需求语义从这些偏好中召回相关内容；来源包括你手动添加、对话中明确表达以及复盘自动沉淀。
      </p>
      <div class="pref-form">
        <select v-model="prefCategory" class="input pref-category">
          <option v-for="key in CATEGORY_KEYS" :key="key" :value="key">{{ CATEGORY_LABEL[key] }}</option>
        </select>
        <input
          v-model="prefContent"
          class="input"
          maxlength="400"
          placeholder="例如：工作日晚上最多安排 2 小时学习"
          @keyup.enter="addPreference"
        />
        <button class="btn btn-primary" :disabled="prefSaving" @click="addPreference">
          {{ prefSaving ? "保存中…" : "添加偏好" }}
        </button>
      </div>
      <p v-if="prefError" class="error-text">{{ prefError }}</p>
      <p v-if="prefLoading && preferences.length === 0" class="empty">加载中…</p>
      <div v-else-if="preferences.length === 0" class="empty">还没有偏好记录。</div>
      <ul v-else class="memory-list">
        <li v-for="p in preferences" :key="p.id" class="memory-item">
          <div class="pref-head">
            <span class="pref-tag">{{ CATEGORY_LABEL[p.category] || p.category }}</span>
            <span class="muted">来源：{{ p.source }}{{ p.has_embedding ? "" : " · 未向量化" }}</span>
          </div>
          <div class="memory-value">{{ p.content }}</div>
          <div class="memory-meta">
            <span class="muted">更新于 {{ fmtTime(p.updated_at) }}</span>
            <button class="btn btn-mini btn-danger" :disabled="prefDeleting === p.id" @click="removePreference(p)">
              {{ prefDeleting === p.id ? "删除中…" : "删除" }}
            </button>
          </div>
        </li>
      </ul>
      <div class="recall-row">
        <input
          v-model="recallQuery"
          class="input"
          maxlength="500"
          placeholder="输入一段需求，测试会召回哪些偏好，如「准备考试，晚上学习」"
          @keyup.enter="testRecall"
        />
        <button class="btn" :disabled="recalling" @click="testRecall">{{ recalling ? "召回中…" : "测试召回" }}</button>
      </div>
      <ul v-if="recallResults" class="recall-list">
        <li v-if="!recallResults.length" class="muted">没有召回任何偏好（或尚未向量化）。</li>
        <li v-for="hit in recallResults" :key="hit.id">
          <span class="pref-tag">{{ CATEGORY_LABEL[hit.category] || hit.category }}</span>
          {{ hit.content }}
          <span v-if="hit.similarity != null" class="muted">（相似度 {{ hit.similarity.toFixed(2) }}）</span>
        </li>
      </ul>
    </section>

    <!-- 主动通知 -->
    <section class="card">
      <h2 class="section-title">桌面通知</h2>
      <p class="muted">
        开启后，任务开工/跟进提醒到点时，即使页面在后台也会通过浏览器弹出桌面通知。
      </p>
      <div class="inline-row">
        <span>当前状态：{{ permissionLabel }}</span>
        <button v-if="permission === 'default'" class="btn btn-primary" @click="enableNotification">开启通知</button>
      </div>
    </section>

    <!-- 隐私与数据 -->
    <section class="card">
      <h2 class="section-title">隐私与数据</h2>
      <p class="muted">
        你可以导出账号内全部业务数据，或彻底注销账号。详情见
        <RouterLink to="/privacy">隐私与数据说明</RouterLink>。
      </p>
      <div class="inline-row">
        <button class="btn" :disabled="exporting" @click="doExport">
          {{ exporting ? "导出中…" : "导出全部数据（JSON）" }}
        </button>
      </div>
      <div class="danger-zone">
        <h3>注销账号</h3>
        <p class="muted">此操作会立即删除你的全部数据且不可恢复，请谨慎操作。</p>
        <div class="inline-row">
          <input
            v-model="deletePassword"
            class="input danger-input"
            type="password"
            placeholder="输入当前密码确认"
            autocomplete="current-password"
          />
          <button class="btn btn-danger" :disabled="deletingAccount" @click="doDeleteAccount">
            {{ deletingAccount ? "注销中…" : "永久注销账号" }}
          </button>
        </div>
      </div>
    </section>

    <!-- 新增记忆表单 -->
    <div v-if="showForm" class="modal-mask" @click.self="closeForm">
      <div class="modal card">
        <h3 class="modal-title">新增长期记忆</h3>
        <label class="field">
          <span class="field-label">记忆键（简短短语）*</span>
          <input v-model="form.key" class="input" placeholder="例如：报销默认分类" />
        </label>
        <label class="field">
          <span class="field-label">记忆值 *</span>
          <input v-model="form.value" class="input" placeholder="例如：其他" />
        </label>
        <p class="muted hint">键已存在时会覆盖原值；保存后下一次对话即生效。</p>
        <p v-if="formError" class="error-text">{{ formError }}</p>
        <div class="modal-actions">
          <button class="btn" :disabled="saving" @click="closeForm">取消</button>
          <button class="btn btn-primary" :disabled="saving" @click="submit">
            {{ saving ? "保存中…" : "保存" }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.settings-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 22px;
}
.page-title {
  font-size: 20px;
}
.muted {
  color: var(--text-2);
  font-size: 13px;
  margin: 4px 0 0;
}
.head-actions {
  display: flex;
  gap: 8px;
}
.section-title {
  font-size: 15px;
  margin-bottom: 8px;
  color: var(--text-1);
}
.notice-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 16px;
  font-size: 13px;
  color: var(--success);
  border-color: var(--success);
}
.btn {
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-1);
  border-radius: var(--radius-sm);
  padding: 7px 14px;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.15s ease;
  white-space: nowrap;
}
.btn:hover:not(:disabled) {
  background: var(--surface-hover);
  border-color: var(--border-strong);
}
.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.btn-primary {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}
.btn-primary:hover:not(:disabled) {
  opacity: 0.88;
}
.btn-mini {
  padding: 3px 10px;
  font-size: 12px;
}
.btn-danger {
  color: var(--danger);
  border-color: var(--danger);
  background: var(--surface);
}
.btn-danger:hover:not(:disabled) {
  background: var(--danger-weak);
}
.icon-btn {
  padding: 4px 10px;
  line-height: 1;
}
.empty {
  color: var(--text-3);
  font-size: 13px;
  padding: 18px 0;
  text-align: center;
}
.error-text {
  color: var(--danger);
  font-size: 13px;
  margin: 6px 0 0;
}
.memory-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.memory-item {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-soft);
  padding: 12px 14px;
}
.memory-key {
  font-weight: 600;
  font-size: 14px;
  color: var(--text-1);
}
.memory-value {
  margin-top: 4px;
  font-size: 13px;
  color: var(--text-2);
  word-break: break-word;
}
.memory-meta {
  margin-top: 8px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.pref-form, .recall-row {
  display: flex;
  gap: 8px;
  margin-top: 10px;
  flex-wrap: wrap;
}
.pref-category { max-width: 130px; }
.pref-form .input:not(.pref-category) { flex: 1; min-width: 200px; }
.recall-row .input { flex: 1; min-width: 220px; }
.pref-head { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.pref-tag {
  display: inline-block;
  font-size: 11px;
  padding: 1px 8px;
  border-radius: 20px;
  background: var(--primary-weak, #e0f2fe);
  color: var(--text-1);
}
.recall-list {
  list-style: none;
  padding: 0;
  margin: 10px 0 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
}
.inline-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
  font-size: 13px;
  color: var(--text-2);
}
.danger-zone {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px dashed var(--border);
}
.danger-zone h3 { font-size: 14px; margin: 0 0 4px; color: var(--danger); }
.danger-input { max-width: 240px; }
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
  padding: 20px;
}
.modal {
  width: 100%;
  max-width: 460px;
  padding: 20px 22px;
}
.modal-title {
  font-size: 16px;
  margin-bottom: 14px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 10px;
}
.field-label {
  font-size: 12px;
  color: var(--text-2);
}
.input {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 7px 10px;
  font-size: 13px;
  background: var(--surface);
  color: var(--text-1);
  width: 100%;
}
.input:focus {
  outline: 2px solid var(--primary-border);
  border-color: var(--primary);
}
.hint {
  margin: 0 0 4px;
}
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 14px;
}
</style>
