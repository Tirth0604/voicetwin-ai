"use client"
import { FlaskConical } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { PageHeader, ProfilePicker, Section } from "@/components/common"
import { SynthResult } from "@/components/synth-card"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { synthesize, useEngines, type Synth } from "@/lib/synth"

export default function Compare() {
  const [profile, setProfile] = useState<string | null>(null)
  const [text, setText] = useState("The quarterly numbers look strong, but I'd like to double check the churn figure before we commit.")
  const [outs, setOuts] = useState<Record<string, Synth | string>>({})
  const [busy, setBusy] = useState(false)
  const ENGINES = useEngines()

  async function run() {
    setBusy(true)
    setOuts({})
    // one engine after the other: on CPU running both at once only slows each down
    for (const e of ENGINES) {
      try {
        const s = await synthesize(profile!, text, e.value)
        setOuts((o) => ({ ...o, [e.value]: s }))
      } catch (err) {
        setOuts((o) => ({ ...o, [e.value]: (err as Error).message }))
        toast.error(`${e.value}: ${(err as Error).message}`)
      }
    }
    setBusy(false)
  }

  return (
    <>
      <PageHeader title="Comparison lab">
        The same sentence through each engine, side by side. Rate them blind to your preference; ratings feed the
        benchmark page.
      </PageHeader>
      <Section title="Sentence" className="mb-4">
        <div className="flex flex-col gap-3">
          <ProfilePicker value={profile} onChange={setProfile} />
          <Textarea aria-label="Sentence to compare" rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
          <Button className="self-start" disabled={!profile || !text.trim() || busy} onClick={run}>
            <FlaskConical /> {busy ? "Generating…" : "Compare engines"}
          </Button>
          {ENGINES.length < 2 && (
            <p className="text-sm text-muted-foreground">
              Only {ENGINES[0]?.label ?? "no engine"} is running. Start Qwen3-TTS with <code>docker compose --profile qwen3 up -d</code> to compare (needs about 8 GB more RAM).
            </p>
          )}
        </div>
      </Section>
      <div className="grid gap-4 md:grid-cols-2">
        {ENGINES.map((e) => {
          const o = outs[e.value]
          return (
            <Section key={e.value} title={e.label}>
              {!o ? <p className="text-sm text-muted-foreground">{busy ? "Waiting…" : "Not run yet"}</p>
                : typeof o === "string" ? <p className="text-sm text-destructive">{o}</p>
                : <SynthResult s={o} profileId={profile!} text={text} />}
            </Section>
          )
        })}
      </div>
    </>
  )
}
