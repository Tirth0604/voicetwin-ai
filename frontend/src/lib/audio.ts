/** Microphone, or a shared meeting tab/window ("tab"), -> 16 kHz mono PCM16 frames (what /ws/audio
 * expects), plus an analyser for the waveform. */
export async function openMic(onFrame: (pcm: ArrayBuffer) => void, source: "mic" | "tab" = "mic") {
  const stream = source === "tab"
    // browsers only share tab audio together with video; the video track is dropped right away
    ? await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })
    : await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
  stream.getVideoTracks().forEach((t) => t.stop())
  if (!stream.getAudioTracks().length) throw new Error("no audio shared: tick \"Share tab audio\" in the picker")
  const ctx = new AudioContext({ sampleRate: 16000 }) // the browser resamples the mic for us
  await ctx.audioWorklet.addModule("/pcm-worklet.js")
  const src = ctx.createMediaStreamSource(stream)
  const node = new AudioWorkletNode(ctx, "pcm-writer")
  node.port.onmessage = (e) => onFrame(e.data as ArrayBuffer)
  const analyser = ctx.createAnalyser()
  analyser.fftSize = 1024
  src.connect(analyser)
  src.connect(node)
  return {
    analyser,
    close: async () => {
      node.port.onmessage = null
      stream.getTracks().forEach((t) => t.stop())
      await ctx.close()
    },
  }
}

/** Records a take for upload (enrollment, verification). The server decodes webm/ogg/wav/m4a. */
export async function startRecording() {
  const stream = await navigator.mediaDevices.getUserMedia({
    // browser cleanup on: laptop mics pick up fans and room hum that would fail the noise check
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  })
  const rec = new MediaRecorder(stream)
  const chunks: Blob[] = []
  rec.ondataavailable = (e) => chunks.push(e.data)
  rec.start()
  const t0 = performance.now()
  return {
    seconds: () => (performance.now() - t0) / 1000,
    stop: () =>
      new Promise<Blob>((resolve) => {
        rec.onstop = () => {
          stream.getTracks().forEach((t) => t.stop())
          resolve(new Blob(chunks, { type: rec.mimeType || "audio/webm" }))
        }
        rec.stop()
      }),
  }
}

/** Plays WAV chunks back to back in arrival order; stop() cuts playback at once (barge-in, takeover). */
export class ChunkPlayer {
  private ctx: AudioContext | null = null
  private at = 0
  private sources = new Set<AudioBufferSourceNode>()
  private chain: Promise<void> = Promise.resolve()
  onPlaying?: (playing: boolean) => void

  enqueue(wav: ArrayBuffer) {
    this.ctx ??= new AudioContext()
    const ctx = this.ctx
    this.chain = this.chain.then(async () => {
      const buf = await ctx.decodeAudioData(wav)
      const src = ctx.createBufferSource()
      src.buffer = buf
      src.connect(ctx.destination)
      this.at = Math.max(this.at, ctx.currentTime + 0.02)
      src.start(this.at)
      this.at += buf.duration
      this.sources.add(src)
      this.onPlaying?.(true)
      src.onended = () => {
        this.sources.delete(src)
        if (!this.sources.size) this.onPlaying?.(false)
      }
    }).catch(() => {})
  }

  stop() {
    this.sources.forEach((s) => s.stop())
    this.sources.clear()
    this.at = 0
    this.chain = Promise.resolve()
    this.onPlaying?.(false)
  }
}
