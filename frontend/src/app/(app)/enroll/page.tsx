"use client"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Circle, Play, RotateCcw, Square, Trash2, Upload } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { toast } from "sonner"
import { Choice, Empty, PageHeader, Section, useProfiles } from "@/components/common"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, del, post, raw } from "@/lib/api"
import { startRecording } from "@/lib/audio"

type Consent = { id: string; kind: string; subject_name: string; granted_at: string; revoked_at: string | null }
type Script = { id: string; category: string; language: string; text: string }
type Sample = {
  id: string; script_id: string | null; duration_s: number; quality_score: number | null; status: string
  rejection_reason: string | null; held_out: boolean; quality: { speech_s?: number; snr_db?: number; tips?: string[] } | null
}

const err = (e: unknown) => toast.error((e as Error).message)

export default function Enroll() {
  const qc = useQueryClient()
  const consents = useQuery({ queryKey: ["consents"], queryFn: () => api<Consent[]>("/voice/consent") })
  const profiles = useProfiles()
  const [profileId, setProfileId] = useState<string | null>(null)
  const active = profiles.data?.filter((p) => p.is_active) ?? []
  const profile = active.find((p) => p.id === profileId) ?? active[0]
  const validConsent = consents.data?.find((c) => c.kind === "voice_enrollment" && !c.revoked_at)

  return (
    <>
      <PageHeader title="Enrollment">
        Record your own voice. Each take is checked for noise, clipping, length, other voices and duplicates before
        it is accepted. Recordings are encrypted at rest and can be deleted at any time.
      </PageHeader>
      <div className="grid gap-4">
        <ConsentStep consents={consents.data ?? []} onChange={() => qc.invalidateQueries({ queryKey: ["consents"] })} />
        {validConsent && (
          <ProfileStep consentId={validConsent.id} profileId={profile?.id ?? null}
            items={active.map((p) => ({ value: p.id, label: `${p.name} v${p.version}` }))} onPick={setProfileId} />
        )}
        {profile && (
          <>
            <Section title="Progress" description="Quick needs 30 s of accepted speech, standard 5 min, advanced 30 min.">
              <div className="flex items-center gap-4">
                <Progress value={Math.min(100, (profile.accepted_speech_s / 300) * 100)} className="flex-1" aria-label="Enrollment progress" />
                <span className="num text-sm">{profile.accepted_speech_s.toFixed(0)} s / 300 s</span>
                <Badge variant="outline">{profile.enrollment_level ?? "not enough yet"}</Badge>
              </div>
            </Section>
            <RecordStep profileId={profile.id} />
            <VerifyStep profileId={profile.id} verified={profile.owner_verified} />
          </>
        )}
        {validConsent && <RepresentativeStep consents={consents.data ?? []} />}
      </div>
    </>
  )
}

function ConsentStep({ consents, onChange }: { consents: Consent[]; onChange: () => void }) {
  const statement = useQuery({ queryKey: ["statement", "voice_enrollment"], queryFn: () => api<{ text: string; version: string }>("/voice/consent/statement?kind=voice_enrollment") })
  const [name, setName] = useState("")
  const [ok, setOk] = useState(false)
  const give = useMutation({
    mutationFn: () => post("/voice/consent", { kind: "voice_enrollment", statement_version: statement.data!.version, subject_name: name, accepted: ok }),
    onSuccess: () => { toast.success("Consent recorded"); onChange() },
    onError: err,
  })
  const revoke = useMutation({ mutationFn: (id: string) => post(`/voice/consent/${id}/revoke`), onSuccess: onChange, onError: err })
  const mine = consents.filter((c) => c.kind === "voice_enrollment")
  return (
    <Section title="1. Consent" description="Required before any recording. Only your own voice can be enrolled.">
      <blockquote className="mb-4 border-l-2 pl-3 text-sm text-muted-foreground">{statement.data?.text}</blockquote>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="subject">Your full name</Label>
          <Input id="subject" value={name} onChange={(e) => setName(e.target.value)} className="w-64" />
        </div>
        <Label className="flex items-center gap-2">
          <Checkbox checked={ok} onCheckedChange={(v) => setOk(!!v)} aria-label="I agree to the statement" /> I agree to the statement
        </Label>
        <Button disabled={!ok || !name || give.isPending} onClick={() => give.mutate()}>Give consent</Button>
      </div>
      {mine.length > 0 && (
        <ul className="mt-4 flex flex-col gap-1 text-sm">
          {mine.map((c) => (
            <li key={c.id} className="flex items-center gap-2">
              <span>{c.subject_name}</span>
              <span className="text-muted-foreground">{new Date(c.granted_at).toLocaleString()}</span>
              {c.revoked_at ? <Badge variant="outline">revoked</Badge> : (
                <Button size="xs" variant="ghost" onClick={() => revoke.mutate(c.id)}>Revoke</Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function ProfileStep({ consentId, profileId, items, onPick }: {
  consentId: string; profileId: string | null; items: { value: string; label: string }[]; onPick: (id: string) => void
}) {
  const qc = useQueryClient()
  const [name, setName] = useState("My voice")
  const create = useMutation({
    mutationFn: () => post<{ id: string }>("/voice/profiles", { name, consent_id: consentId }),
    onSuccess: (p) => { qc.invalidateQueries({ queryKey: ["profiles"] }); onPick(p.id) },
    onError: err,
  })
  return (
    <Section title="2. Voice profile">
      <div className="flex flex-wrap items-end gap-3">
        {items.length > 0 && <Choice label="Profile" value={profileId} onChange={onPick} items={items} />}
        <Input aria-label="New profile name" value={name} onChange={(e) => setName(e.target.value)} className="w-48" />
        <Button variant="outline" disabled={!name || create.isPending} onClick={() => create.mutate()}>New profile</Button>
      </div>
    </Section>
  )
}

function RecordStep({ profileId }: { profileId: string }) {
  const qc = useQueryClient()
  const scripts = useQuery({ queryKey: ["scripts"], queryFn: () => api<{ scripts: Script[] }>("/voice/scripts?language=en") })
  const samples = useQuery({ queryKey: ["samples", profileId], queryFn: () => api<Sample[]>(`/voice/profiles/${profileId}/samples?ranked=true`) })
  const [scriptId, setScriptId] = useState<string | null>(null)
  const [heldOut, setHeldOut] = useState(false)
  const [rec, setRec] = useState<Awaited<ReturnType<typeof startRecording>> | null>(null)
  const [secs, setSecs] = useState(0)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const list = scripts.data?.scripts ?? []
  const script = list.find((s) => s.id === scriptId) ?? list[0]

  useEffect(() => {
    if (!rec) return
    const t = setInterval(() => setSecs(rec.seconds()), 200)
    return () => clearInterval(t)
  }, [rec])

  async function upload(blob: Blob, name: string, withScript: boolean) {
    setBusy(true)
    const fd = new FormData()
    fd.append("file", blob, name)
    if (withScript && script) fd.append("script_id", script.id)
    fd.append("held_out", String(heldOut))
    try {
      const s = await post<Sample>(`/voice/profiles/${profileId}/samples`, fd)
      const tips = s.quality?.tips ?? []
      if (s.status === "accepted") toast.success(`Accepted, quality ${s.quality_score}`, { description: tips.join(" · ") || undefined })
      else toast.warning("Not usable for cloning yet", { description: s.rejection_reason ?? undefined })
    } catch (e) { err(e) }
    setBusy(false)
    refresh()
  }

  function refresh() {
    qc.invalidateQueries({ queryKey: ["samples", profileId] })
    qc.invalidateQueries({ queryKey: ["profiles"] })
  }

  async function recheck() {
    setBusy(true)
    try {
      const out = await post<Sample[]>(`/voice/profiles/${profileId}/samples/recheck`)
      const ok = out.filter((s) => s.status === "accepted").length
      toast.success(`${ok} of ${out.length} earlier takes are now accepted`)
    } catch (e) { err(e) }
    setBusy(false)
    refresh()
  }

  async function toggle() {
    if (rec) {
      const blob = await rec.stop()
      setRec(null)
      await upload(blob, "take.webm", true)
    } else {
      try { setRec(await startRecording()); setSecs(0) } catch (e) { err(e) }
    }
  }

  async function play(id: string) {
    const r = await raw(`/voice/samples/${id}/audio`)
    new Audio(URL.createObjectURL(await r.blob())).play()
  }

  return (
    <Section title="3. Record" description="Read the script naturally, in a quiet room, about a hand's width from the microphone.">
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <Choice label="Script" value={script?.id ?? null} onChange={setScriptId}
            items={list.map((s) => ({ value: s.id, label: `${s.category} · ${s.id}` }))} />
          <Label className="flex items-center gap-2"><Switch aria-label="Keep for evaluation only" checked={heldOut} onCheckedChange={setHeldOut} /> Keep for evaluation only</Label>
        </div>
        {script && <p className="rounded-md bg-muted p-4 text-base leading-relaxed" data-testid="script">{script.text}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={toggle} disabled={busy} variant={rec ? "destructive" : "default"}>
            {rec ? <><Square /> Stop and upload</> : <><Circle /> Record</>}
          </Button>
          {rec && <span className="num text-sm">{secs.toFixed(1)} s</span>}
          <input ref={file} type="file" accept="audio/*" hidden
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f, f.name, false); e.target.value = "" }} />
          <Button variant="outline" disabled={busy} onClick={() => file.current?.click()}><Upload /> Upload a file</Button>
          {samples.data?.some((s) => s.status === "rejected") &&
            <Button variant="outline" disabled={busy} onClick={recheck}><RotateCcw /> Re-check rejected takes</Button>}
          {busy && <span className="text-sm text-muted-foreground">Analysing…</span>}
        </div>
        {samples.data?.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Status</TableHead><TableHead>Script</TableHead><TableHead className="text-right">Speech</TableHead>
                <TableHead className="text-right">SNR</TableHead><TableHead className="text-right">Quality</TableHead>
                <TableHead>Notes</TableHead><TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {samples.data.map((s) => (
                <TableRow key={s.id}>
                  <TableCell><Badge variant={s.status === "accepted" ? "secondary" : "destructive"}>{s.status}</Badge></TableCell>
                  <TableCell>{s.script_id ?? "upload"}{s.held_out && " · eval"}</TableCell>
                  <TableCell className="num text-right">{s.quality?.speech_s?.toFixed(1) ?? "—"} s</TableCell>
                  <TableCell className="num text-right">{s.quality?.snr_db?.toFixed(0) ?? "—"} dB</TableCell>
                  <TableCell className="num text-right">{s.quality_score ?? "—"}</TableCell>
                  <TableCell className="max-w-64 truncate text-muted-foreground" title={s.rejection_reason ?? s.quality?.tips?.join(" · ") ?? ""}>{s.rejection_reason ?? s.quality?.tips?.join(" · ")}</TableCell>
                  <TableCell className="text-right">
                    <Button size="icon-sm" variant="ghost" aria-label="Play sample" onClick={() => play(s.id)}><Play /></Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Delete sample"
                      onClick={() => del(`/voice/samples/${s.id}`).then(() => { qc.invalidateQueries({ queryKey: ["samples", profileId] }); qc.invalidateQueries({ queryKey: ["profiles"] }) }, err)}>
                      <Trash2 />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : <Empty>No recordings yet</Empty>}
      </div>
    </Section>
  )
}

function VerifyStep({ profileId, verified }: { profileId: string; verified: boolean }) {
  const qc = useQueryClient()
  const [phrase, setPhrase] = useState<string | null>(null)
  const [rec, setRec] = useState<Awaited<ReturnType<typeof startRecording>> | null>(null)
  const [result, setResult] = useState<{ verified: boolean; text_score: number; voice_score: number; heard: string } | null>(null)

  async function challenge() {
    try { setPhrase((await post<{ phrase: string }>(`/voice/profiles/${profileId}/verify/challenge`)).phrase); setResult(null) } catch (e) { err(e) }
  }
  async function toggle() {
    if (!rec) { try { setRec(await startRecording()) } catch (e) { err(e) }; return }
    const blob = await rec.stop()
    setRec(null)
    const fd = new FormData()
    fd.append("file", blob, "verify.webm")
    try {
      setResult(await post(`/voice/profiles/${profileId}/verify`, fd))
      qc.invalidateQueries({ queryKey: ["profiles"] })
    } catch (e) { err(e) }
    setPhrase(null)
  }
  return (
    <Section title="4. Verify it's you" description="Say a random phrase live. It must match the words and your enrolled voice. Needed for representative mode.">
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-3">
          <Badge variant={verified ? "secondary" : "outline"}>{verified ? "verified owner" : "not verified"}</Badge>
          <Button variant="outline" onClick={challenge}>Get a phrase</Button>
          {phrase && <Button onClick={toggle} variant={rec ? "destructive" : "default"}>{rec ? "Stop and check" : "Record phrase"}</Button>}
        </div>
        {phrase && <p className="rounded-md bg-muted p-3 text-base">{phrase}</p>}
        {result && (
          <p className="text-sm">
            {result.verified ? "Verified." : "Not verified."} Words {result.text_score}, voice {result.voice_score}. Heard: “{result.heard}”
          </p>
        )}
      </div>
    </Section>
  )
}

function RepresentativeStep({ consents }: { consents: Consent[] }) {
  const qc = useQueryClient()
  const statement = useQuery({ queryKey: ["statement", "representative_mode"], queryFn: () => api<{ text: string; version: string }>("/voice/consent/statement?kind=representative_mode") })
  const [ok, setOk] = useState(false)
  const current = consents.find((c) => c.kind === "representative_mode" && !c.revoked_at)
  const give = useMutation({
    mutationFn: () => post("/voice/consent", { kind: "representative_mode", statement_version: statement.data!.version,
      subject_name: consents.find((c) => c.kind === "voice_enrollment")?.subject_name ?? "owner", accepted: ok }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["consents"] }),
    onError: err,
  })
  return (
    <Section title="Representative mode (optional)" description="Lets the agent speak for you in your voice, always opening with an AI disclosure.">
      <blockquote className="mb-3 border-l-2 pl-3 text-sm text-muted-foreground">{statement.data?.text}</blockquote>
      {current ? (
        <div className="flex items-center gap-2 text-sm">
          <Badge variant="secondary">authorized</Badge>
          <Button size="xs" variant="ghost" onClick={() => post(`/voice/consent/${current.id}/revoke`).then(() => qc.invalidateQueries({ queryKey: ["consents"] }), err)}>Revoke</Button>
        </div>
      ) : (
        <div className="flex items-center gap-3">
          <Label className="flex items-center gap-2"><Checkbox checked={ok} onCheckedChange={(v) => setOk(!!v)} /> I authorize disclosed representative mode</Label>
          <Button variant="outline" disabled={!ok} onClick={() => give.mutate()}>Authorize</Button>
        </div>
      )}
    </Section>
  )
}
