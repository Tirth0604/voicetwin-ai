"use client"
import { CheckCheck, Hand, Mic, MicOff, Pause, Play, Send, SkipForward, Square, VolumeX } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { toast } from "sonner"
import { Choice, ProfilePicker, Stat } from "@/components/common"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { WS, usd } from "@/lib/api"
import { ChunkPlayer, openMic } from "@/lib/audio"
import { useAuth } from "@/lib/store"

export type AppMode = "practice" | "meeting" | "representative"

const ANSWER_MODES = ["short", "standard", "detailed", "technical", "behavioral", "hr", "meeting", "general"]
const APP_MODES: { value: AppMode; label: string }[] = [
  { value: "practice", label: "Practice (agent asks you)" },
  { value: "meeting", label: "Meeting: you approve each answer" },
  { value: "representative", label: "Meeting: answers automatically (disclosed AI)" },
]
const AUTO_FINISH_MS = 3000

type Feedback = { score: number | null; strengths: string[]; improvements: string[]; summary: string }

/** The practice interviewer reads questions in a generic browser voice, never the owner's. */
function sayAsInterviewer(text: string) {
  if (typeof window === "undefined" || !window.speechSynthesis) return
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(new SpeechSynthesisUtterance(text))
}

type Line = { who: "them" | "you" | "agent"; text: string; meta?: string }
type Answer = {
  text: string
  model?: string
  usage?: { input_tokens?: number; output_tokens?: number; reasoning_tokens?: number }
  cost_usd?: number
  cache?: string | null
  retrieval_ms?: number
  llm_ttft_ms?: number
  sources?: { title: string; heading: string | null }[]
}

export function LiveAgent({ fixedMode, modes, defaultAnswerMode = "standard" }: {
  fixedMode?: AppMode; modes?: AppMode[]; defaultAnswerMode?: string
}) {
  const token = useAuth((s) => s.access)
  const [appMode, setAppMode] = useState<AppMode>(fixedMode ?? modes?.[0] ?? "practice")
  const [practiceKind, setPracticeKind] = useState("interview")
  const [practiceTopic, setPracticeTopic] = useState("")
  const [autoFinish, setAutoFinish] = useState(true)
  const [source, setSource] = useState<"mic" | "tab">("mic")
  const [heard, setHeard] = useState("")
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [style, setStyle] = useState<Record<string, string>>({})
  const [answerMode, setAnswerMode] = useState(defaultAnswerMode)
  const [profile, setProfile] = useState<string | null>(null)
  const [engine, setEngine] = useState("auto")
  const [stt, setStt] = useState("local")
  const [ownerName, setOwnerName] = useState("")
  const [useMic, setUseMic] = useState(true)

  const [conn, setConn] = useState<"off" | "connecting" | "live">("off")
  const [fsm, setFsm] = useState("idle")
  const [level, setLevel] = useState({ db: -90, prob: 0 })
  const [hearing, setHearing] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [aiEnabled, setAiEnabled] = useState(true)
  const [lines, setLines] = useState<Line[]>([])
  const [question, setQuestion] = useState<{ text: string; intent?: string; follow_up?: boolean } | null>(null)
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [draft, setDraft] = useState<{ id: string; text: string } | null>(null)
  const [disclosure, setDisclosure] = useState<string | null>(null)
  const [agentError, setAgentError] = useState<string | null>(null)
  const [totals, setTotals] = useState({ cost: 0, inTok: 0, outTok: 0, turns: 0 })
  const [lastSttMs, setLastSttMs] = useState<number | null>(null)
  const [typed, setTyped] = useState("")
  const [voiceOn, setVoiceOn] = useState(false)

  const ws = useRef<WebSocket | null>(null)
  const agentReady = useRef(false)
  const mic = useRef<Awaited<ReturnType<typeof openMic>> | null>(null)
  const player = useRef(new ChunkPlayer())
  const canvas = useRef<HTMLCanvasElement>(null)
  const raf = useRef(0)
  const finishTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const autoFinishRef = useRef(autoFinish)
  autoFinishRef.current = autoFinish
  const practice = appMode === "practice"

  useEffect(() => {
    player.current.onPlaying = setSpeaking
    return () => void stop()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function draw() {
    const a = mic.current?.analyser
    const c = canvas.current
    if (a && c) {
      const g = c.getContext("2d")!
      const data = new Uint8Array(a.fftSize)
      a.getByteTimeDomainData(data)
      g.clearRect(0, 0, c.width, c.height)
      g.strokeStyle = getComputedStyle(c).color
      g.lineWidth = 1.5
      g.beginPath()
      data.forEach((v, i) => {
        const x = (i / data.length) * c.width
        const y = (v / 255) * c.height
        if (i) g.lineTo(x, y)
        else g.moveTo(x, y)
      })
      g.stroke()
    }
    raf.current = requestAnimationFrame(draw)
  }

  function send(msg: object) {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify(msg))
  }

  function onEvent(ev: Record<string, any>) { // eslint-disable-line @typescript-eslint/no-explicit-any
    switch (ev.type) {
      case "level":
        setLevel({ db: ev.rms_db, prob: ev.speech_prob })
        break
      case "speech_start":
        setHearing(true)
        clearTimeout(finishTimer.current) // still talking
        break
      case "speech_end":
        setHearing(false)
        break
      case "transcript.final":
        if (ev.text) setLines((l) => [...l, { who: "them", text: ev.text, meta: `${ev.provider} · ${ev.stt_ms} ms` }])
        setLastSttMs(ev.stt_ms)
        break
      case "state":
        setFsm(String(ev.to).toLowerCase())
        break
      case "turn":
        if (ev.action === "answering") {
          setQuestion({ text: ev.text, intent: ev.intent, follow_up: ev.follow_up })
          setAnswer({ text: "" })
        }
        break
      case "answer.delta":
        setAnswer((a) => ({ ...(a ?? {}), text: (a?.text ?? "") + ev.delta }))
        break
      case "answer.done":
        setAnswer({ text: ev.text, model: ev.model, usage: ev.usage, cost_usd: ev.cost_usd, cache: ev.cache,
          retrieval_ms: ev.retrieval_ms, llm_ttft_ms: ev.llm_ttft_ms, sources: ev.sources })
        setLines((l) => [...l, { who: "agent", text: ev.text, meta: ev.model ?? undefined }])
        setTotals((t) => ({ cost: t.cost + (ev.cost_usd ?? 0), inTok: t.inTok + (ev.usage?.input_tokens ?? 0),
          outTok: t.outTok + (ev.usage?.output_tokens ?? 0), turns: t.turns + 1 }))
        break
      case "approval.required":
        setDraft({ id: ev.draft_id, text: ev.text })
        break
      case "disclosure":
        setDisclosure(ev.text)
        break
      case "playback.stop":
        player.current.stop()
        break
      case "takeover":
        setAiEnabled(ev.ai_enabled)
        break
      case "agent.ready":
        agentReady.current = true
        setAgentError(null)
        setVoiceOn(ev.speaks)
        setStyle(ev.style ?? {})
        if (appMode === "practice") send({ type: "next_question" })
        break
      case "practice.question":
        setQuestion({ text: ev.text, intent: `question ${ev.n}` })
        setHeard("")
        setFeedback(null)
        setAnswer(null)
        setLines((l) => [...l, { who: "them", text: ev.text, meta: ev.kind === "meeting" ? "colleague" : "interviewer" }])
        sayAsInterviewer(ev.text)
        break
      case "practice.heard":
        setHeard(ev.text)
        clearTimeout(finishTimer.current)
        if (autoFinishRef.current) finishTimer.current = setTimeout(() => send({ type: "answer_done" }), AUTO_FINISH_MS)
        break
      case "practice.feedback":
        setFeedback(ev as Feedback)
        break
      case "emergency_stop":
        toast.warning("Emergency stop: session ended")
        break
      case "error":
        // a refused start (e.g. representative mode without a verified voice) must stay visible,
        // otherwise the session looks live but never answers
        if (ev.where === "agent" && !agentReady.current) setAgentError(ev.message)
        else toast.error(`${ev.where ?? "error"}: ${ev.message}`)
        break
    }
  }

  async function start() {
    setConn("connecting")
    setAgentError(null)
    agentReady.current = false
    const sock = new WebSocket(`${WS}/ws/audio?token=${encodeURIComponent(token ?? "")}`)
    sock.binaryType = "arraybuffer"
    ws.current = sock
    sock.onmessage = (m) => {
      if (m.data instanceof ArrayBuffer) player.current.enqueue(m.data)
      else onEvent(JSON.parse(m.data))
    }
    sock.onclose = (e) => {
      setConn("off")
      if (e.code === 4401) toast.error("Session expired, sign in again")
      void closeMic()
    }
    sock.onopen = async () => {
      sock.send(JSON.stringify({
        type: "start", agent: true, language: "en", stt, app_mode: appMode, mode: answerMode,
        profile_id: profile, engine: engine === "auto" ? null : engine, owner_name: ownerName || null,
        practice_kind: practiceKind, practice_topic: practiceTopic,
      }))
      setConn("live")
      setFsm("listening")
      if (useMic) {
        try {
          mic.current = await openMic((pcm) => sock.readyState === WebSocket.OPEN && sock.send(pcm),
            practice ? "mic" : source)
          raf.current = requestAnimationFrame(draw)
        } catch (e) {
          toast.error(`Microphone unavailable: ${(e as Error).message}. Typed questions still work.`)
        }
      }
    }
  }

  async function closeMic() {
    cancelAnimationFrame(raf.current)
    await mic.current?.close()
    mic.current = null
  }

  async function stop() {
    clearTimeout(finishTimer.current)
    if (typeof window !== "undefined") window.speechSynthesis?.cancel()
    player.current.stop()
    send({ type: "stop" })
    await closeMic()
    ws.current?.close()
    ws.current = null
    setConn("off")
    setHearing(false)
  }

  function ask() {
    if (!typed.trim()) return
    setLines((l) => [...l, { who: "you", text: typed, meta: "typed" }])
    send({ type: "ask", text: typed })
    if (practice) {
      clearTimeout(finishTimer.current)
      send({ type: "answer_done" })
    }
    setTyped("")
  }

  function finishAnswer() {
    clearTimeout(finishTimer.current)
    send({ type: "answer_done" })
  }

  const live = conn === "live"
  const paused = fsm === "paused"

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <div className="flex flex-col gap-4">
        {agentError && (
          <Alert variant="destructive" data-testid="agent-error">
            <AlertTitle>The assistant did not start</AlertTitle>
            <AlertDescription>{agentError}. Pick another mode or fix this, then start the session again.</AlertDescription>
          </Alert>
        )}
        {disclosure && (
          <Alert>
            <AlertTitle>AI disclosure spoken to the other side</AlertTitle>
            <AlertDescription>{disclosure}</AlertDescription>
          </Alert>
        )}

        <Card>
          <CardHeader className="flex flex-wrap items-center gap-2">
            <CardTitle className="mr-1">Session</CardTitle>
            <Badge variant={live ? "default" : "outline"} data-testid="conn">{conn}</Badge>
            <Badge variant="outline" data-testid="fsm">{fsm}</Badge>
            {hearing && <Badge variant="secondary">listening: speech</Badge>}
            {speaking && <Badge variant="secondary" data-testid="speaking">speaking</Badge>}
            {!aiEnabled && <Badge variant="destructive">you have control</Badge>}
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <canvas ref={canvas} width={800} height={64} aria-label="Microphone waveform"
              className="h-16 w-full rounded-md bg-muted text-foreground" />
            <div className="flex flex-wrap gap-2">
              {!live ? (
                <Button onClick={start} disabled={conn === "connecting"}>
                  <Mic /> Start session
                </Button>
              ) : (
                <Button variant="outline" onClick={stop}><Square /> End session</Button>
              )}
              <Button variant="outline" disabled={!live} onClick={() => send({ type: paused ? "resume" : "pause" })}>
                {paused ? <><Play /> Resume</> : <><Pause /> Pause</>}
              </Button>
              <Button variant="outline" disabled={!live} onClick={() => { player.current.stop(); send({ type: "stop_speaking" }) }}>
                <VolumeX /> Stop speaking
              </Button>
              {practice ? (
                <>
                  <Button variant="secondary" disabled={!live || !question} onClick={finishAnswer}>
                    <CheckCheck /> I&apos;m done answering
                  </Button>
                  <Button variant="outline" disabled={!live} onClick={() => send({ type: "next_question" })}>
                    <SkipForward /> Next question
                  </Button>
                </>
              ) : (
                <Button variant={aiEnabled ? "outline" : "secondary"} disabled={!live}
                  onClick={() => send({ type: aiEnabled ? "takeover" : "release" })}>
                  <Hand /> {aiEnabled ? "Take over" : "Hand back to AI"}
                </Button>
              )}
            </div>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); ask() }}>
              <Input aria-label={practice ? "Type your answer" : "Type a question"}
                placeholder={practice ? "Type your answer instead of speaking" : "Type a question instead of speaking"}
                value={typed} onChange={(e) => setTyped(e.target.value)} disabled={!live} />
              <Button type="submit" variant="secondary" disabled={!live || !typed.trim()}><Send /> Ask</Button>
            </form>
          </CardContent>
        </Card>

        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <CardHeader><CardTitle>{practice ? "Question for you" : "Detected question"}</CardTitle></CardHeader>
            <CardContent className="text-sm" data-testid="question">
              {question ? (
                <>
                  <p>{question.text}</p>
                  <div className="mt-2 flex gap-1">
                    {question.intent && <Badge variant="outline">{question.intent}</Badge>}
                    {question.follow_up && <Badge variant="outline">follow-up</Badge>}
                  </div>
                </>
              ) : <span className="text-muted-foreground">Nothing yet</span>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>{practice ? "Model answer in your voice" : "Answer"}</CardTitle></CardHeader>
            <CardContent className="flex flex-col gap-2 text-sm" data-testid="answer">
              {answer ? <p className="whitespace-pre-wrap">{answer.text || "…"}</p> : <span className="text-muted-foreground">Nothing yet</span>}
              {answer?.sources && answer.sources.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Sources: {answer.sources.map((s) => s.heading ? `${s.title} › ${s.heading}` : s.title).join("; ")}
                </p>
              )}
            </CardContent>
          </Card>
        </div>

        {practice && (
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <CardHeader><CardTitle>Your answer</CardTitle></CardHeader>
              <CardContent className="text-sm" data-testid="heard">
                {heard ? <p>{heard}</p> : <span className="text-muted-foreground">Answer out loud after the question</span>}
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="flex items-center gap-2">
                <CardTitle>Feedback</CardTitle>
                {feedback?.score != null && <Badge>{feedback.score}/10</Badge>}
              </CardHeader>
              <CardContent className="flex flex-col gap-2 text-sm" data-testid="feedback">
                {feedback ? (
                  <>
                    {feedback.summary && <p>{feedback.summary}</p>}
                    {feedback.strengths.length > 0 && (
                      <ul className="list-disc pl-5">{feedback.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul>
                    )}
                    {feedback.improvements.length > 0 && (
                      <>
                        <span className="text-xs text-muted-foreground">To improve</span>
                        <ul className="list-disc pl-5">{feedback.improvements.map((x, i) => <li key={i}>{x}</li>)}</ul>
                      </>
                    )}
                  </>
                ) : <span className="text-muted-foreground">Comes after your answer</span>}
              </CardContent>
            </Card>
          </div>
        )}

        {draft && (
          <Card>
            <CardHeader><CardTitle>Draft waiting for your approval</CardTitle></CardHeader>
            <CardContent className="flex flex-col gap-2">
              <Textarea aria-label="Draft answer" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
              <div className="flex gap-2">
                <Button disabled={!voiceOn} onClick={() => { send({ type: "approve", draft_id: draft.id, text: draft.text }); setDraft(null) }}>
                  Approve and speak
                </Button>
                <Button variant="outline" onClick={() => setDraft(null)}>Discard</Button>
              </div>
              {!voiceOn && <p className="text-xs text-muted-foreground">Pick a voice profile before starting to let the agent speak approved drafts.</p>}
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader><CardTitle>Transcript</CardTitle></CardHeader>
          <CardContent>
            <ScrollArea className="h-64 pr-3">
              <ol className="flex flex-col gap-2 text-sm" data-testid="transcript">
                {lines.map((l, i) => (
                  <li key={i} className="grid grid-cols-[4rem_1fr] gap-2">
                    <span className="text-xs text-muted-foreground">{l.who}</span>
                    <span>{l.text}{l.meta && <span className="ml-2 text-xs text-muted-foreground">{l.meta}</span>}</span>
                  </li>
                ))}
                {!lines.length && <li className="text-muted-foreground">No speech yet</li>}
              </ol>
            </ScrollArea>
          </CardContent>
        </Card>
      </div>

      <div className="flex flex-col gap-4">
        <Card>
          <CardHeader><CardTitle>Setup</CardTitle></CardHeader>
          <CardContent className="flex flex-col gap-3">
            {!fixedMode && (
              <Field label="Mode">
                <Choice label="Mode" className="w-full" value={appMode} onChange={(v) => setAppMode(v as AppMode)}
                  items={APP_MODES.filter((m) => !modes || modes.includes(m.value))} />
              </Field>
            )}
            {practice ? (
              <>
                <Field label="Practice for">
                  <Choice label="Practice for" className="w-full" value={practiceKind} onChange={setPracticeKind} items={[
                    { value: "interview", label: "An interview" },
                    { value: "meeting", label: "A meeting" },
                  ]} />
                </Field>
                <Field label={practiceKind === "interview" ? "Role" : "Meeting topic"}>
                  <Input aria-label="Practice topic" value={practiceTopic} onChange={(e) => setPracticeTopic(e.target.value)}
                    placeholder={practiceKind === "interview" ? "e.g. ML engineer at a startup" : "e.g. Q3 roadmap review"} />
                </Field>
                <div className="flex items-center justify-between">
                  <Label htmlFor="auto-finish">Coach me when I pause</Label>
                  <Switch id="auto-finish" aria-label="Coach me when I pause" checked={autoFinish} onCheckedChange={setAutoFinish} />
                </div>
              </>
            ) : (
              <Field label="Listen to">
                <Choice label="Listen to" className="w-full" value={source} onChange={(v) => setSource(v as "mic" | "tab")} items={[
                  { value: "mic", label: "Microphone" },
                  { value: "tab", label: "Meeting tab or window audio" },
                ]} />
              </Field>
            )}
            <Field label="Answer style">
              <Choice label="Answer style" className="w-full" value={answerMode} onChange={setAnswerMode}
                items={ANSWER_MODES.map((m) => ({ value: m, label: m }))} />
            </Field>
            <Field label="Voice (optional)">
              <ProfilePicker value={profile} onChange={setProfile} className="w-full" />
            </Field>
            <Field label="Voice engine">
              <Choice label="Voice engine" className="w-full" value={engine} onChange={setEngine} items={[
                { value: "auto", label: "Auto (hardware aware)" },
                { value: "chatterbox-turbo", label: "Chatterbox Turbo" },
                { value: "qwen3-tts", label: "Qwen3-TTS" },
              ]} />
            </Field>
            <Field label="Speech recognition">
              <Choice label="Speech recognition" className="w-full" value={stt} onChange={setStt} items={[
                { value: "local", label: "faster-whisper (local)" },
                { value: "groq", label: "Groq Whisper (cloud, needs key)" },
              ]} />
            </Field>
            <Field label="Your name">
              <Input aria-label="Your name" value={ownerName} placeholder="Used in prompts and disclosure" onChange={(e) => setOwnerName(e.target.value)} />
            </Field>
            <div className="flex items-center justify-between">
              <Label htmlFor="use-mic" className="flex items-center gap-2">{useMic ? <Mic className="size-4" /> : <MicOff className="size-4" />} Use microphone</Label>
              <Switch id="use-mic" aria-label="Use microphone" checked={useMic} onCheckedChange={setUseMic} />
            </div>
            {live && <p className="text-xs text-muted-foreground">Settings apply to the next session.</p>}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Metrics</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-2 gap-4" data-testid="metrics">
            <Stat label="Input level" value={`${level.db.toFixed(0)} dB`} hint={`speech p=${level.prob.toFixed(2)}`} />
            <Stat label="STT" value={lastSttMs == null ? "—" : `${lastSttMs} ms`} />
            <Stat label="First token" value={answer?.llm_ttft_ms == null ? "—" : `${answer.llm_ttft_ms} ms`} />
            <Stat label="Retrieval" value={answer?.retrieval_ms == null ? "—" : `${answer.retrieval_ms} ms`} />
            <Stat label="Model" value={<span className="text-sm">{answer?.model ?? "—"}</span>} hint={answer?.cache ? `cache: ${answer.cache}` : undefined} />
            <Stat label="Voice" value={<span className="text-sm">{voiceOn ? "on" : "text only"}</span>}
              hint={Object.keys(style).length ? `style: ${Object.keys(style).join(", ")}` : undefined} />
            <Stat label="Tokens" value={`${totals.inTok}/${totals.outTok}`} hint="in / out" />
            <Stat label="Session cost" value={usd(totals.cost)} hint={`${totals.turns} answers`} />
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      {children}
    </div>
  )
}
