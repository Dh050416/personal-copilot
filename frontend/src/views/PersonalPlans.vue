<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import { personalApi, type Goal } from "../services/personalClient"
import {
  planningApi,
  type Plan,
  type PlanRevision,
  type PlanRisk,
} from "../services/planningClient"

const plans = ref<Plan[]>([])
const goals = ref<Goal[]>([])
const loading = ref(false)
const error = ref("")
const notice = ref("")

const rawInput = ref("")
const goalId = ref<number | null>(null)
const generating = ref(false)

const selected = ref<Plan | null>(null)
const detailLoading = ref(false)
const risks = ref<PlanRisk | null>(null)
const revisions = ref<PlanRevision[]>([])
const hint = ref("")
const replanning = ref(false)
const busy = ref("")

const selectedId = computed(() => selected.value?.id ?? null)

async function loadPlans(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    plans.value = await planningApi.list()
    if (selected.value) {
      selected.value = plans.value.find((p) => p.id === selected.value?.id) ?? selected.value
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "规划列表加载失败"
  } finally {
    loading.value = false
  }
}

async function loadGoals(): Promise<void> {
  try {
    goals.value = await personalApi.goals({ archived: false })
  } catch {
    goals.value = []
  }
}

async function generate(): Promise<void> {
  const text = rawInput.value.trim()
  if (text.length < 2) {
    error.value = "请描述你的目标、截止时间与可用时段（至少 2 个字）"
    return
  }
  generating.value = true
  error.value = ""
  notice.value = ""
  try {
    const plan = await planningApi.generate(text, "Asia/Shanghai", goalId.value)
    rawInput.value = ""
    notice.value = `已生成规划草案「${plan.title}」，确认后才会创建个人任务。`
    await loadPlans()
    await select(plan)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "生成规划失败"
  } finally {
    generating.value = false
  }
}

async function select(plan: Plan): Promise<void> {
  selected.value = plan
  risks.value = null
  revisions.value = []
  detailLoading.value = true
  error.value = ""
  try {
    const [fresh, revs] = await Promise.all([
      planningApi.get(plan.id),
      planningApi.revisions(plan.id),
    ])
    selected.value = fresh
    revisions.value = revs
    if (fresh.status === "active") {
      risks.value = await planningApi.risks(fresh.id)
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "规划详情加载失败"
  } finally {
    detailLoading.value = false
  }
}

async function activate(plan: Plan): Promise<void> {
  if (!window.confirm("确认按该草案创建个人任务吗？确认后草案将变为执行中。")) return
  busy.value = `activate-${plan.id}`
  error.value = ""
  try {
    const updated = await planningApi.activate(plan.id, plan.version)
    notice.value = `规划「${updated.title}」已确认，创建了 ${updated.task_total} 个任务。`
    await loadPlans()
    await select(updated)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "确认规划失败"
  } finally {
    busy.value = ""
  }
}

async function archive(plan: Plan, restore = false): Promise<void> {
  busy.value = `archive-${plan.id}`
  error.value = ""
  try {
    const updated = restore
      ? await planningApi.restore(plan.id, plan.version)
      : await planningApi.archive(plan.id, plan.version)
    notice.value = restore ? "已恢复规划。" : "已归档规划。"
    await loadPlans()
    await select(updated)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败"
  } finally {
    busy.value = ""
  }
}

async function refreshRisks(): Promise<void> {
  if (!selected.value) return
  busy.value = "risks"
  error.value = ""
  try {
    risks.value = await planningApi.risks(selected.value.id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "风险检查失败"
  } finally {
    busy.value = ""
  }
}

async function replan(): Promise<void> {
  if (!selected.value) return
  replanning.value = true
  error.value = ""
  notice.value = ""
  try {
    const revision = await planningApi.replan(selected.value.id, hint.value.trim() || undefined)
    hint.value = ""
    notice.value = `已生成重规划建议：${revision.reason}`
    revisions.value = await planningApi.revisions(selected.value.id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "生成重规划建议失败"
  } finally {
    replanning.value = false
  }
}

async function applyRevision(revision: PlanRevision): Promise<void> {
  if (!selected.value) return
  if (!window.confirm("确认应用这条重规划建议吗？将调整相关任务的截止时间与时间安排。")) return
  busy.value = `apply-${revision.id}`
  error.value = ""
  try {
    const updated = await planningApi.applyRevision(selected.value.id, revision.id, selected.value.version)
    notice.value = "重规划建议已应用。"
    selected.value = updated
    const [revs, risk] = await Promise.all([
      planningApi.revisions(updated.id),
      planningApi.risks(updated.id),
    ])
    revisions.value = revs
    risks.value = risk
    await loadPlans()
  } catch (e) {
    error.value = e instanceof Error ? e.message : "应用重规划失败"
  } finally {
    busy.value = ""
  }
}

async function dismissRevision(revision: PlanRevision): Promise<void> {
  if (!selected.value) return
  busy.value = `dismiss-${revision.id}`
  try {
    await planningApi.dismissRevision(selected.value.id, revision.id)
    revisions.value = await planningApi.revisions(selected.value.id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : "忽略建议失败"
  } finally {
    busy.value = ""
  }
}

function fmt(value: string | null | undefined): string {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.getMonth() + 1}/${date.getDate()} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`
}

const STATUS_LABEL: Record<string, string> = {
  draft: "草案",
  active: "执行中",
  completed: "已完成",
  archived: "已归档",
}

onMounted(() => {
  void loadPlans()
  void loadGoals()
})
</script>

<template>
  <div class="plans-view">
    <section class="card plan-create">
      <h2>一句话生成规划</h2>
      <p class="muted">
        描述目标、截止时间、可用时段与限制（例如「两周内完成课程设计，工作日晚上最多 2 小时」）。
        系统会依次完成需求理解 → 偏好召回 → 任务拆解，生成可确认的草案，确认前不会创建任何任务。
      </p>
      <textarea
        v-model="rawInput"
        class="textarea"
        rows="3"
        maxlength="2000"
        placeholder="例如：三周内准备六级考试，每天最多 1.5 小时，周末上午效率最高，目标 550 分"
      />
      <div class="create-row">
        <label class="goal-select">
          <span class="muted">关联长期目标（可选）</span>
          <select v-model="goalId" class="select">
            <option :value="null">不关联</option>
            <option v-for="g in goals" :key="g.id" :value="g.id">{{ g.title }}</option>
          </select>
        </label>
        <button class="btn btn-primary" :disabled="generating" @click="generate">
          {{ generating ? "正在规划…" : "生成规划草案" }}
        </button>
      </div>
    </section>

    <p v-if="error" class="plan-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="plan-notice">{{ notice }}</p>

    <div class="plans-grid">
      <section class="card plan-list">
        <div class="list-head">
          <h2>我的规划</h2>
          <button class="btn btn-mini" :disabled="loading" @click="loadPlans">{{ loading ? "刷新中…" : "刷新" }}</button>
        </div>
        <p v-if="!plans.length && !loading" class="muted">还没有规划，先在上方输入一句需求生成草案。</p>
        <button
          v-for="plan in plans"
          :key="plan.id"
          class="plan-row"
          :class="{ active: plan.id === selectedId }"
          @click="select(plan)"
        >
          <div class="plan-row-top">
            <strong>{{ plan.title }}</strong>
            <span class="status-pill" :class="`status-${plan.status}`">{{ STATUS_LABEL[plan.status] || plan.status }}</span>
          </div>
          <div class="plan-row-meta">
            {{ plan.task_total ? `进度 ${plan.task_done}/${plan.task_total}` : `${plan.items.length} 个任务项` }}
            · 版本 {{ plan.version }} · 更新 {{ fmt(plan.updated_at) }}
          </div>
        </button>
      </section>

      <section class="card plan-detail">
        <div v-if="!selected" class="muted empty-detail">选择左侧规划查看详情。</div>
        <template v-else>
          <div class="detail-head">
            <div>
              <h2>{{ selected.title }}</h2>
              <p class="muted">原始需求：{{ selected.raw_input }}</p>
            </div>
            <span class="status-pill" :class="`status-${selected.status}`">{{ STATUS_LABEL[selected.status] || selected.status }}</span>
          </div>

          <div class="detail-actions">
            <button
              v-if="selected.status === 'draft'"
              class="btn btn-primary"
              :disabled="busy === `activate-${selected.id}`"
              @click="activate(selected)"
            >
              {{ busy === `activate-${selected.id}` ? "确认中…" : "确认并创建任务" }}
            </button>
            <button
              v-if="selected.status === 'draft' || selected.status === 'active'"
              class="btn"
              :disabled="busy === `archive-${selected.id}`"
              @click="archive(selected, false)"
            >归档</button>
            <button
              v-if="selected.status === 'archived'"
              class="btn"
              :disabled="busy === `archive-${selected.id}`"
              @click="archive(selected, true)"
            >恢复</button>
            <button
              v-if="selected.status === 'active'"
              class="btn"
              :disabled="busy === 'risks'"
              @click="refreshRisks"
            >{{ busy === "risks" ? "检查中…" : "检查延期风险" }}</button>
          </div>

          <div v-if="selected.requirement" class="req-box">
            <div v-if="selected.requirement.goal"><span class="req-label">目标</span>{{ selected.requirement.goal }}</div>
            <div v-if="selected.requirement.deadline"><span class="req-label">截止</span>{{ selected.requirement.deadline || "未指定" }}</div>
            <div v-if="selected.requirement.constraints?.length">
              <span class="req-label">约束</span>{{ selected.requirement.constraints.join("；") }}
            </div>
            <div v-if="selected.requirement.success_criteria?.length">
              <span class="req-label">成功标准</span>{{ selected.requirement.success_criteria.join("；") }}
            </div>
            <div v-if="selected.requirement.clarify_questions?.length" class="clarify">
              <span class="req-label">待确认</span>{{ selected.requirement.clarify_questions.join("；") }}
            </div>
            <div v-if="selected.requirement.preferences_used?.length" class="pref-used">
              <span class="req-label">采用的偏好</span>
              <span v-for="p in selected.requirement.preferences_used" :key="p.id" class="chip">
                {{ p.content }}<template v-if="p.similarity != null">（相似度 {{ p.similarity.toFixed(2) }}）</template>
              </span>
            </div>
          </div>

          <h3 class="sub-title">任务树（{{ selected.items.length }} 项）</h3>
          <ul class="task-tree">
            <li v-for="item in selected.items" :key="item.key" :class="{ child: !!item.parent_key }">
              <div class="item-main">
                <span class="item-title">{{ item.title }}</span>
                <span v-if="item.board_status" class="task-state">{{ item.board_status }}</span>
                <span v-if="item.overdue" class="overdue-tag">已逾期</span>
              </div>
              <div class="item-meta">
                <span v-if="item.estimate_minutes">预计 {{ item.estimate_minutes }} 分钟</span>
                <span v-if="item.due_at">截止 {{ fmt(item.due_at) }}</span>
                <span v-if="item.scheduled_start">安排 {{ fmt(item.scheduled_start) }} ~ {{ fmt(item.scheduled_end) }}</span>
                <span v-if="item.category">{{ item.category }}</span>
              </div>
              <p v-if="item.note" class="item-note">{{ item.note }}</p>
            </li>
          </ul>

          <template v-if="selected.status === 'active'">
            <h3 class="sub-title">进度与风险</h3>
            <div v-if="risks" class="risk-box" :class="`risk-${risks.risk_level}`">
              <div class="risk-head">
                <strong>风险等级：{{ risks.risk_level }}</strong>
                <span class="muted">{{ risks.summary }}</span>
              </div>
              <ul v-if="risks.overdue.length || risks.at_risk.length" class="risk-list">
                <li v-for="(item, idx) in risks.overdue" :key="`o-${idx}`">
                  <span class="overdue-tag">逾期</span>{{ item.title }} — {{ item.reason }}
                </li>
                <li v-for="(item, idx) in risks.at_risk" :key="`r-${idx}`">
                  <span class="risk-tag">风险</span>{{ item.title }} — {{ item.reason }}
                </li>
              </ul>
            </div>
            <div class="replan-row">
              <input
                v-model="hint"
                class="input"
                maxlength="500"
                placeholder="可选：告诉系统你的调整意向，如「晚上没空，改到周末上午」"
              />
              <button class="btn btn-primary" :disabled="replanning" @click="replan">
                {{ replanning ? "生成中…" : "生成重规划建议" }}
              </button>
            </div>
            <p class="muted">重规划只生成建议，不会直接改任务；确认应用后才会更新截止时间与时间安排。</p>

            <div v-if="revisions.length" class="revisions">
              <div v-for="rev in revisions" :key="rev.id" class="revision-card" :class="`rev-${rev.status}`">
                <div class="rev-head">
                  <strong>建议 #{{ rev.id }} · {{ rev.status }}</strong>
                  <span class="muted">{{ fmt(rev.created_at) }}</span>
                </div>
                <p class="rev-reason">{{ rev.reason }}</p>
                <ul v-if="rev.after_snapshot?.changes?.length" class="rev-changes">
                  <li v-for="(change, idx) in rev.after_snapshot.changes" :key="idx">
                    任务 #{{ change.task_id }} → 截止 {{ fmt(change.new_due_at) }}
                    <template v-if="change.new_scheduled_start">，安排 {{ fmt(change.new_scheduled_start) }}</template>
                    <span v-if="change.reason" class="muted">（{{ change.reason }}）</span>
                  </li>
                </ul>
                <div v-if="rev.status === 'proposed'" class="rev-actions">
                  <button class="btn btn-primary btn-mini" :disabled="busy === `apply-${rev.id}`" @click="applyRevision(rev)">
                    {{ busy === `apply-${rev.id}` ? "应用中…" : "应用建议" }}
                  </button>
                  <button class="btn btn-mini" :disabled="busy === `dismiss-${rev.id}`" @click="dismissRevision(rev)">忽略</button>
                </div>
              </div>
            </div>
          </template>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.plans-view { display: flex; flex-direction: column; gap: 14px; }
.muted { color: var(--text-2); font-size: 13px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 18px; }
h2 { font-size: 15px; margin: 0 0 6px; }
.textarea, .input, .select {
  width: 100%; border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 8px 10px; font-size: 13px; background: var(--surface); color: var(--text-1);
  font-family: var(--font);
}
.textarea { resize: vertical; margin-top: 8px; }
.create-row { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; margin-top: 10px; flex-wrap: wrap; }
.goal-select { display: flex; flex-direction: column; gap: 4px; min-width: 200px; }
.select { margin-top: 2px; }
.btn {
  border: 1px solid var(--border); background: var(--surface); color: var(--text-1);
  border-radius: var(--radius-sm); padding: 7px 14px; font-size: 13px; cursor: pointer;
}
.btn:hover:not(:disabled) { background: var(--surface-hover); }
.btn:disabled { opacity: 0.6; cursor: not-allowed; }
.btn-primary { background: var(--primary); border-color: var(--primary); color: #fff; }
.btn-mini { padding: 3px 10px; font-size: 12px; }
.plan-error { color: var(--danger); font-size: 13px; margin: 0; }
.plan-notice { color: var(--success); font-size: 13px; margin: 0; }
.plans-grid { display: grid; grid-template-columns: 320px 1fr; gap: 14px; align-items: start; }
@media (max-width: 960px) { .plans-grid { grid-template-columns: 1fr; } }
.list-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.plan-row {
  width: 100%; text-align: left; border: 1px solid var(--border); background: var(--surface-soft);
  border-radius: var(--radius-sm); padding: 10px 12px; margin-bottom: 8px; cursor: pointer; color: var(--text-1);
}
.plan-row.active { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary-border); }
.plan-row-top { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
.plan-row-meta { font-size: 12px; color: var(--text-3); margin-top: 4px; }
.status-pill { font-size: 11px; border-radius: 20px; padding: 1px 8px; background: var(--surface-hover); color: var(--text-2); white-space: nowrap; }
.status-active { background: var(--success-weak, #dcfce7); color: var(--success, #166534); }
.status-draft { background: var(--warning-weak, #fef9c3); color: #854d0e; }
.detail-head { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; }
.detail-actions { display: flex; gap: 8px; margin: 10px 0; flex-wrap: wrap; }
.empty-detail { padding: 30px 0; text-align: center; }
.req-box { background: var(--surface-soft); border-radius: var(--radius-sm); padding: 10px 12px; font-size: 13px; line-height: 1.7; display: flex; flex-direction: column; gap: 2px; }
.req-label { display: inline-block; min-width: 70px; color: var(--text-3); font-size: 12px; }
.clarify { color: #92400e; }
.pref-used { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 4px; }
.chip { background: var(--primary-weak, #e0f2fe); color: var(--text-1); border-radius: 20px; padding: 1px 8px; font-size: 12px; }
.sub-title { font-size: 14px; margin: 14px 0 8px; }
.task-tree { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
.task-tree li { border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 8px 10px; background: var(--surface-soft); }
.task-tree li.child { margin-left: 20px; border-left: 3px solid var(--primary-border, var(--border)); }
.item-main { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; }
.item-title { font-weight: 500; }
.task-state, .overdue-tag, .risk-tag { font-size: 11px; border-radius: 20px; padding: 1px 7px; }
.task-state { background: var(--surface-hover); color: var(--text-2); }
.overdue-tag { background: #fee2e2; color: #b91c1c; }
.risk-tag { background: #fef3c7; color: #92400e; }
.item-meta { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12px; color: var(--text-3); margin-top: 3px; }
.item-note { font-size: 12px; color: var(--text-2); margin: 4px 0 0; }
.risk-box { border-radius: var(--radius-sm); padding: 10px 12px; font-size: 13px; border: 1px solid var(--border); }
.risk-high { border-color: #fca5a5; background: #fef2f2; }
.risk-medium { border-color: #fcd34d; background: #fffbeb; }
.risk-low, .risk-none { border-color: var(--border); background: var(--surface-soft); }
.risk-head { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.risk-list { margin: 6px 0 0; padding-left: 18px; font-size: 12px; line-height: 1.8; }
.replan-row { display: flex; gap: 8px; margin-top: 10px; }
.replan-row .input { flex: 1; }
.revisions { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
.revision-card { border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 10px 12px; background: var(--surface-soft); font-size: 13px; }
.rev-head { display: flex; justify-content: space-between; gap: 8px; }
.rev-reason { margin: 4px 0; }
.rev-changes { margin: 4px 0 6px; padding-left: 18px; font-size: 12px; line-height: 1.7; }
.rev-actions { display: flex; gap: 8px; }
</style>
