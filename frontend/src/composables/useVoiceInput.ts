import { onBeforeUnmount, ref } from "vue"
import recorderUrl from "../audio/pcmRecorder.worklet.js?url&no-inline"
import { transcribeAudio } from "../services/agentClient"

const SAMPLE_RATE = 16000
const MAX_SECONDS = 60
const MAX_SAMPLES = MAX_SECONDS * SAMPLE_RATE

type Phase = "idle" | "starting" | "recording" | "transcribing"

interface Recording {
  controller: AbortController
  parts: Int16Array[]
  samples: number
  stream?: MediaStream
  context?: AudioContext
  node?: AudioWorkletNode
  timer?: number
  flushed?: () => void
}

function wav(parts: Int16Array[], sampleCount: number): Blob {
  const data = new DataView(new ArrayBuffer(44 + sampleCount * 2))
  const tag = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) data.setUint8(offset + i, value.charCodeAt(i))
  }
  tag(0, "RIFF")
  data.setUint32(4, data.byteLength - 8, true)
  tag(8, "WAVE")
  tag(12, "fmt ")
  data.setUint32(16, 16, true)
  data.setUint16(20, 1, true)
  data.setUint16(22, 1, true)
  data.setUint32(24, SAMPLE_RATE, true)
  data.setUint32(28, SAMPLE_RATE * 2, true)
  data.setUint16(32, 2, true)
  data.setUint16(34, 16, true)
  tag(36, "data")
  data.setUint32(40, sampleCount * 2, true)
  let offset = 44
  for (const part of parts) {
    for (const sample of part) {
      data.setInt16(offset, sample, true)
      offset += 2
    }
  }
  return new Blob([data.buffer], { type: "audio/wav" })
}

function releaseMicrophone(recording: Recording) {
  for (const track of recording.stream?.getTracks() ?? []) track.stop()
  recording.stream = undefined
  window.clearInterval(recording.timer)
  recording.timer = undefined
}

function releaseAudio(recording: Recording) {
  releaseMicrophone(recording)
  recording.node?.port.close()
  recording.node?.disconnect()
  if (recording.context && recording.context.state !== "closed") {
    void recording.context.close().catch(() => {})
  }
  recording.node = undefined
  recording.context = undefined
  recording.flushed?.()
  recording.flushed = undefined
}

function microphoneError(cause: unknown): string {
  if (cause instanceof DOMException) {
    if (cause.name === "NotAllowedError" || cause.name === "SecurityError") {
      return "麦克风权限未开启，请在浏览器的网站设置中允许麦克风"
    }
    if (cause.name === "NotFoundError") return "未找到麦克风，请连接设备后重试"
    if (cause.name === "NotReadableError") return "无法使用麦克风，请检查系统权限或其他录音程序"
  }
  return "无法开始录音，请检查麦克风并重试"
}

export function useVoiceInput(onTranscript: (text: string) => void) {
  const phase = ref<Phase>("idle")
  const seconds = ref(0)
  const error = ref("")
  let active: Recording | undefined

  function cancel() {
    if (active) {
      active.controller.abort()
      releaseAudio(active)
      active = undefined
    }
    phase.value = "idle"
    error.value = ""
  }

  async function stop() {
    const recording = active
    if (!recording) return
    if (phase.value === "starting") {
      cancel()
      return
    }
    if (phase.value !== "recording") return
    phase.value = "transcribing"
    releaseMicrophone(recording)
    await new Promise<void>((resolve) => {
      const deadline = window.setTimeout(resolve, 250)
      recording.flushed = () => {
        window.clearTimeout(deadline)
        resolve()
      }
      recording.node?.port.postMessage("stop")
    })
    releaseAudio(recording)
    if (recording.controller.signal.aborted) return
    try {
      if (recording.samples < SAMPLE_RATE / 5) throw new Error("这段录音太短，请重试")
      const text = await transcribeAudio(wav(recording.parts, recording.samples), recording.controller.signal)
      if (active === recording) onTranscript(text)
    } catch (cause) {
      if (!recording.controller.signal.aborted) {
        error.value = cause instanceof Error ? cause.message : "语音转写失败，请重试"
      }
    } finally {
      if (active === recording) {
        active = undefined
        phase.value = "idle"
      }
    }
  }

  async function start() {
    if (active) return
    error.value = ""
    if (!window.isSecureContext) {
      error.value = "请通过 HTTPS 或 localhost 打开页面以使用麦克风"
      return
    }
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext || !window.AudioWorkletNode) {
      error.value = "当前浏览器无法录音，请用新版 Chrome 或 Edge 重试"
      return
    }
    const recording: Recording = { controller: new AbortController(), parts: [], samples: 0 }
    active = recording
    seconds.value = 0
    phase.value = "starting"
    try {
      const context = new AudioContext({ sampleRate: SAMPLE_RATE })
      recording.context = context
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      })
      if (recording.controller.signal.aborted) {
        for (const track of stream.getTracks()) track.stop()
        return
      }
      recording.stream = stream
      await context.audioWorklet.addModule(recorderUrl)
      if (recording.controller.signal.aborted) return
      const node = new AudioWorkletNode(context, "pcm-recorder", { channelCount: 1, channelCountMode: "explicit" })
      recording.node = node
      node.port.onmessage = ({ data }: MessageEvent<Int16Array | null>) => {
        if (data === null) {
          recording.flushed?.()
          return
        }
        const remaining = MAX_SAMPLES - recording.samples
        if (remaining > 0) {
          const part = data.subarray(0, remaining)
          recording.parts.push(part)
          recording.samples += part.length
        }
      }
      node.onprocessorerror = () => {
        if (active === recording) {
          cancel()
          error.value = "录音中断，请重试"
        }
      }
      context.createMediaStreamSource(stream).connect(node).connect(context.destination)
      await context.resume()
      if (recording.controller.signal.aborted) return
      if (context.sampleRate !== SAMPLE_RATE) throw new Error("无法以支持的采样率录音")
      phase.value = "recording"
      const started = performance.now()
      recording.timer = window.setInterval(() => {
        seconds.value = Math.min(MAX_SECONDS, Math.floor((performance.now() - started) / 1000))
        if (seconds.value >= MAX_SECONDS) void stop()
      }, 200)
    } catch (cause) {
      if (active === recording) {
        cancel()
        error.value = microphoneError(cause)
      }
    }
  }

  onBeforeUnmount(cancel)
  return { phase, seconds, error, start, stop, cancel }
}
