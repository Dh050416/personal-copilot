class PcmRecorder extends AudioWorkletProcessor {
  constructor() {
    super()
    this.samples = new Int16Array(2048)
    this.length = 0
    this.stopped = false
    this.port.onmessage = ({ data }) => {
      if (data !== "stop" || this.stopped) return
      this.stopped = true
      this.flush()
      this.port.postMessage(null)
    }
  }

  flush() {
    if (!this.length) return
    const samples = this.length === this.samples.length ? this.samples : this.samples.slice(0, this.length)
    this.port.postMessage(samples, [samples.buffer])
    this.samples = new Int16Array(2048)
    this.length = 0
  }

  process(inputs) {
    if (this.stopped) return false
    const mono = inputs[0]?.[0]
    if (!mono) return true
    for (const sample of mono) {
      const value = Math.max(-1, Math.min(1, sample))
      this.samples[this.length++] = value < 0 ? value * 32768 : value * 32767
      if (this.length === this.samples.length) this.flush()
    }
    return true
  }
}

registerProcessor("pcm-recorder", PcmRecorder)
