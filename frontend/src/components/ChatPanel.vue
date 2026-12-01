<script setup lang="ts">
import { computed, ref, watch, nextTick, onMounted, onBeforeUnmount } from "vue"
import { marked } from "marked"
import DOMPurify from "dompurify"
import { useVoiceInput } from "../composables/useVoiceInput"
import { useSessionStore, type ChatTurn } from "../stores/session"

const store = useSessionStore()
const message = ref("")
const fileInput = ref<HTMLInputElement | null>(null)
const attachments = ref<{ file: File; preview: string }[]>([])
const attachmentError = ref("")
const dragging = ref(false)
const uploading = ref(false)
const voiceNotice = ref("")
const { phase: voicePhase, seconds: voiceSeconds, error: voiceError,
  start: startVoice, stop: stopVoice, cancel: cancelVoice } = useVoiceInput((text) => {
  const existing = message.value
  const combined = existing.trimEnd() ? `${existing.trimEnd()}\n${text}` : text
  message.value = combined.slice(0, 4000)
  voiceNotice.value = combined.length > 4000 ? "输入框已达到 4000 字上限" : ""
})
const voiceBusy = computed(() => voicePhase.value !== "idle")
const canStartVoice = computed(() => !uploading.value && !store.hasApproval)
const canSend = computed(() => !uploading.value && !voiceBusy.value
  && (attachments.value.length ? !store.busy : !!message.value.trim()))
let holdingVoiceKey = false
const IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"])
const MIB = 1024 * 1024

function addImages(files: FileList | File[]) {
  if (uploading.value) return
  attachmentError.value = ""
  let total = attachments.value.reduce((size, item) => size + item.file.size, 0)
  for (const file of files) {
    if (!IMAGE_TYPES.has(file.type) && (file.type || !/\.(png|jpe?g|webp)$/i.test(file.name))) {
      attachmentError.value = "请选择 PNG、JPEG 或 WebP 图片。"
      continue
    }
    if (!file.size || file.size > 8 * MIB || total + file.size > 16 * MIB) {
      attachmentError.value = "单张图片限 8 MB，每条消息的图片合计限 16 MB。"
      continue
    }
    if (attachments.value.length >= 3) {
      attachmentError.value = "每条消息最多添加 3 张图片。"
      break
    }
    total += file.size
    attachments.value.push({ file, preview: URL.createObjectURL(file) })
  }
}

function selectImages(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files) addImages(input.files)
  input.value = ""
}

function removeImage(index: number) {
  const [item] = attachments.value.splice(index, 1)
  if (item) URL.revokeObjectURL(item.preview)
  attachmentError.value = ""
}

function clearImages() {
  for (const item of attachments.value) URL.revokeObjectURL(item.preview)
  attachments.value = []
  attachmentError.value = ""
  dragging.value = false
}

function onDragOver(event: DragEvent) {
  if (!event.dataTransfer?.types.includes("Files")) return
  event.preventDefault()
  event.dataTransfer.dropEffect = uploading.value ? "none" : "copy"
  dragging.value = !uploading.value
}

function onDragLeave(event: DragEvent) {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) {
    dragging.value = false
  }
}

function onDrop(event: DragEvent) {
  if (!event.dataTransfer?.types.includes("Files")) return
  event.preventDefault()
  dragging.value = false
  addImages(event.dataTransfer.files)
}

watch(() => store.sessionId, () => {
  holdingVoiceKey = false
  cancelVoice()
  voiceNotice.value = ""
  message.value = ""
  clearImages()
})

function toggleVoice() {
  if (voicePhase.value === "idle" && canStartVoice.value) {
    voiceNotice.value = ""
    void startVoice()
  } else if (voicePhase.value === "starting" || voicePhase.value === "recording") {
    holdingVoiceKey = false
    void stopVoice()
  }
}

function onVoiceKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing) return
  if (event.key === "Escape" && voiceBusy.value) {
    event.preventDefault()
    holdingVoiceKey = false
    cancelVoice()
    return
  }
  if (event.code !== "KeyV" || !event.altKey || event.ctrlKey || event.shiftKey || event.metaKey) return
  if (!canStartVoice.value) return
  event.preventDefault()
  if (event.repeat || voiceBusy.value) return
  holdingVoiceKey = true
  voiceNotice.value = ""
  void startVoice()
}

function releaseVoiceKey(event?: KeyboardEvent) {
  if (!holdingVoiceKey || (event && event.code !== "KeyV" && event.key !== "Alt")) return
  holdingVoiceKey = false
  void stopVoice()
}

function onVisibilityChange() {
  if (document.hidden && (voicePhase.value === "starting" || voicePhase.value === "recording")) {
    holdingVoiceKey = false
    cancelVoice()
  }
}

/** AI 回答用 Markdown 渲染（消毒防 XSS：AI 输出不可信） */
function mdToHtml(text: string): string {
  return DOMPurify.sanitize(marked.parse(text) as string)
}

/* ===== 智能自动滚动：流式输出时跟随到底部；用户手动上滑则暂停跟随，滑回底部自动恢复 ===== */
const chatStream = ref<HTMLElement | null>(null)
const stickToBottom = ref(true)
const STICK_THRESHOLD = 48 // 距底部小于该值视为"在底部"

function scrollToBottom(): void {
  const el = chatStream.value
  if (!el) return
  el.scrollTop = el.scrollHeight
}

function onScroll(): void {
  const el = chatStream.value
  if (!el) return
  const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_THRESHOLD
  stickToBottom.value = nearBottom
}

/** 内容变化（新消息 / 流式 token / 心跳 / busy 切换）→ nextTick 等 DOM 更新后跟随底部 */
async function followStream(): Promise<void> {
  await nextTick()
  if (stickToBottom.value) scrollToBottom()
}

watch(() => store.chatTurns.length, followStream)
watch(() => store.streamText, followStream)
watch(() => store.progressText, followStream)
watch(() => store.busy, followStream)

onMounted(() => {
  chatStream.value?.addEventListener("scroll", onScroll, { passive: true })
  scrollToBottom()
  window.addEventListener("keydown", onVoiceKeydown)
  window.addEventListener("keyup", releaseVoiceKey)
  window.addEventListener("blur", onWindowBlur)
  document.addEventListener("visibilitychange", onVisibilityChange)
})

function onWindowBlur() {
  releaseVoiceKey()
}

onBeforeUnmount(() => {
  chatStream.value?.removeEventListener("scroll", onScroll)
  clearImages()
  window.removeEventListener("keydown", onVoiceKeydown)
  window.removeEventListener("keyup", releaseVoiceKey)
  window.removeEventListener("blur", onWindowBlur)
  document.removeEventListener("visibilitychange", onVisibilityChange)
})

/** 审批恢复（resume）后 answer 更新不会经过 send()，需响应式监听：
 * 只要 store.answer 变为非空新文本就追加一条助手消息。 */
watch(
  () => store.answer,
  (answer) => {
    store.pushTurn("assistant", answer ?? "")
  },
)

async function send(): Promise<void> {
  if (!canSend.value) return
  const text = message.value.trim()
  const files = attachments.value.map(item => item.file)
  if (files.length) {
    uploading.value = true
    const session = store.sessionId
    try {
      await store.sendMessage(text, files, () => {
        if (session !== store.sessionId) return
        store.pushTurn("user", text, files.map(file => file.name))
        clearImages()
        if (message.value.trim() === text) message.value = ""
      })
    } finally {
      uploading.value = false
    }
    return
  }
  message.value = ""
  store.pushTurn("user", text)
  await store.sendMessage(text)
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void send()
  }
}

function turns(): ChatTurn[] {
  return store.chatTurns
}
</script>

<template>
  <section class="chat-panel">
    <div class="chat-title">对话</div>

    <div class="chat-stream" ref="chatStream">
      <div v-if="turns().length === 0" class="chat-empty">
        <p class="muted">和管家聊聊，例如：上个月交通费花了多少；创建一张订阅退订卡。</p>
      </div>
      <div
        v-for="(turn, index) in turns()"
        :key="index"
        class="bubble"
        :class="turn.role === 'user' ? 'bubble-user' : 'bubble-assistant'"
      >
        <div v-if="turn.role === 'assistant'" class="markdown" v-html="mdToHtml(turn.text)"></div>
        <template v-else>
          <ul v-if="turn.images?.length" class="sent-attachments" aria-label="图片附件">
            <li v-for="(name, position) in turn.images" :key="position" :title="name">{{ name }}</li>
          </ul>
          {{ turn.text }}
        </template>
      </div>
      <div v-if="store.busy" class="bubble bubble-assistant">
        <div v-if="store.streamText" class="markdown" v-html="mdToHtml(store.streamText)"></div>
        <span v-else class="typing">
          {{ store.queuedCount > 0 ? `已排队 ${store.queuedCount} 条，将在当前任务中追加…` : store.progressText || "管家正在思考…" }}
        </span>
      </div>
    </div>

    <form class="composer" :class="{ dragging }" @submit.prevent="send"
      @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
      <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/webp"
        multiple hidden @change="selectImages">
      <ul v-if="attachments.length" class="attachment-list" aria-label="待发送图片">
        <li v-for="(item, index) in attachments" :key="item.preview" class="attachment">
          <img :src="item.preview" :alt="item.file.name">
          <button class="attachment-remove" type="button" :disabled="uploading"
            :aria-label="'移除 ' + item.file.name" @click="removeImage(index)">×</button>
        </li>
      </ul>
      <textarea
        class="textarea"
        v-model="message"
        maxlength="4000"
        placeholder="💬 和管家聊聊…（执行中也能发，将排队追加）"
        @keydown="onKeydown"
      ></textarea>
      <p v-if="attachmentError" class="attachment-error" role="alert">{{ attachmentError }}</p>
      <p v-if="voiceError || voiceNotice" class="attachment-error" role="alert">{{ voiceError || voiceNotice }}</p>
      <div class="composer-foot">
        <div class="composer-tools">
          <button class="btn attachment-button" type="button" title="添加图片" aria-label="添加图片"
            :disabled="uploading" @click="fileInput?.click()">
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="17" height="17"
              fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
              <path d="M20 10.2 11.3 19a4.5 4.5 0 0 1-6.4-6.4l8.3-8.3a3 3 0 0 1 4.2 4.2l-8.3 8.3a1.5 1.5 0 0 1-2.1-2.1l7.5-7.5" />
            </svg>
          </button>
          <span class="muted">Enter 发送 · Shift+Enter 换行</span>
        </div>
        <div class="composer-actions">
          <span v-if="voiceBusy" class="muted voice-status" role="status">
            {{ voicePhase === "starting" ? "等待麦克风…" : voicePhase === "transcribing"
              ? "正在转写…" : `录音中 · ${voiceSeconds} 秒` }}
          </span>
          <button v-if="voiceBusy" class="btn" type="button" @click="holdingVoiceKey = false; cancelVoice()">取消</button>
          <button type="button" class="btn voice-button"
            :class="{ 'voice-recording': voicePhase === 'recording' }"
            :title="voicePhase === 'recording' ? '停止录音并转写' : '点击录音，或按住 Alt + V'"
            :aria-label="voicePhase === 'recording' ? '停止录音并转写' : '语音输入'"
            :aria-pressed="voicePhase === 'recording'" aria-keyshortcuts="Alt+V"
            :disabled="(!canStartVoice && !voiceBusy) || voicePhase === 'transcribing'"
            @click="toggleVoice">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
              stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
              <template v-if="voicePhase === 'recording'">
                <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none" />
              </template>
              <template v-else>
                <rect x="9" y="3" width="6" height="12" rx="3" />
                <path d="M5 11v1a7 7 0 0 0 14 0v-1M12 19v3" />
              </template>
            </svg>
          </button>
          <button class="btn btn-primary" type="submit" :disabled="!canSend">
            {{ store.busy ? (store.queuedCount > 0 ? "排队中…" : "发送（排队）") : "发送" }}
          </button>
        </div>
      </div>
    </form>
  </section>
</template>

<style scoped>
.chat-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.chat-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-1);
  margin-bottom: 12px;
}

.chat-stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 4px 2px 12px;
}

.chat-empty {
  padding: 26px 10px;
  text-align: center;
}

.bubble {
  max-width: 76%;
  padding: 9px 14px;
  font-size: 13px;
  line-height: 1.7;
  word-break: break-word;
}

.bubble-user {
  align-self: flex-end;
  background: var(--primary);
  color: #fff;
  border-radius: 12px 12px 3px 12px;
  white-space: pre-wrap;
}

.bubble-assistant {
  align-self: flex-start;
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 12px 12px 12px 3px;
  color: var(--text-1);
  max-width: 92%;
}

.typing {
  color: var(--text-3);
}

/* ===== Markdown 渲染样式 ===== */
.markdown {
  overflow-x: auto;
}

.markdown :deep(p) {
  margin: 6px 0;
}

.markdown :deep(p:first-child) {
  margin-top: 0;
}

.markdown :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown :deep(h1),
.markdown :deep(h2),
.markdown :deep(h3),
.markdown :deep(h4) {
  margin: 10px 0 6px;
  font-weight: 700;
  line-height: 1.4;
}

.markdown :deep(h1) { font-size: 17px; }
.markdown :deep(h2) { font-size: 15px; }
.markdown :deep(h3) { font-size: 14px; }
.markdown :deep(h4) { font-size: 13px; }

.markdown :deep(ul),
.markdown :deep(ol) {
  margin: 6px 0;
  padding-left: 20px;
}

.markdown :deep(li) {
  margin: 3px 0;
}

.markdown :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 8px 0;
  font-size: 12px;
}

.markdown :deep(th),
.markdown :deep(td) {
  border: 1px solid var(--border);
  padding: 5px 9px;
  text-align: left;
}

.markdown :deep(th) {
  background: var(--surface-soft);
  font-weight: 600;
  white-space: nowrap;
}

.markdown :deep(code) {
  background: var(--surface-soft);
  border: 1px solid var(--border);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}

.markdown :deep(pre) {
  background: var(--surface-soft);
  border: 1px solid var(--border);
  padding: 10px 12px;
  border-radius: 8px;
  overflow-x: auto;
  margin: 8px 0;
}

.markdown :deep(pre code) {
  background: none;
  border: none;
  padding: 0;
}

.markdown :deep(strong) {
  font-weight: 600;
}

.markdown :deep(a) {
  color: var(--primary);
}

.markdown :deep(blockquote) {
  margin: 8px 0;
  padding: 4px 12px;
  border-left: 3px solid var(--primary);
  color: var(--text-2);
  background: var(--surface-soft);
  border-radius: 0 6px 6px 0;
}

.markdown :deep(hr) {
  border: none;
  border-top: 1px solid var(--border);
  margin: 10px 0;
}

.composer {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--border);
  padding-top: 12px;
}

.textarea {
  min-height: 64px;
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.composer.dragging .textarea { outline: 2px solid var(--text-2); outline-offset: 2px; }
.composer-tools { display: flex; align-items: center; gap: 8px; }
.composer-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.voice-button { display: inline-grid; place-items: center; padding: 6px 8px; }
.voice-recording { color: #991b1b; background: var(--danger-weak); }
.voice-status { white-space: nowrap; }
.attachment-button { display: inline-grid; place-items: center; padding: 6px 8px; }
.attachment-list, .sent-attachments { margin: 0; padding: 0; list-style: none; display: flex; flex-wrap: wrap; gap: 8px; }
.attachment { position: relative; width: 68px; height: 54px; }
.attachment img { width: 100%; height: 100%; object-fit: contain; border: 1px solid var(--border); border-radius: 6px; }
.attachment-remove {
  position: absolute; top: 3px; right: 3px; width: 20px; height: 20px; border-radius: 50%;
  cursor: pointer; border: 1px solid var(--border); background: var(--surface); color: var(--text-1);
}
.sent-attachments li { max-width: min(240px, 54vw); overflow-wrap: anywhere; font-size: 0.86em; text-decoration: underline; }
.attachment-error { color: #991b1b; font-size: 13px; margin: 0; }
</style>

