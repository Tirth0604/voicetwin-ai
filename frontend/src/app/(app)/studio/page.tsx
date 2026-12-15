"use client"
import { Volume2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Choice, PageHeader, ProfilePicker, Section } from "@/components/common"
import { SynthResult } from "@/components/synth-card"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { synthesize, useEngines, type Synth } from "@/lib/synth"

export default function Studio() {
  const [profile, setProfile] = useState<string | null>(null)
  const engines = useEngines()
  const [picked, setEngine] = useState("chatterbox-turbo")
  const engine = engines.some((e) => e.value === picked) ? picked : (engines[0]?.value ?? picked)
  const [text, setText] = useState("Thanks for having me. I've spent the last two years building real-time audio systems.")
  const [out, setOut] = useState<Synth | null>(null)
  const [busy, setBusy] = useState(false)

  async function go() {
    setBusy(true)
    try {
      setOut(await synthesize(profile!, text, engine))
    } catch (e) {
      toast.error((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <>
      <PageHeader title="Voice studio">
        Type anything and hear it in your cloned voice. Every file is marked as AI-generated. On CPU expect a few
        seconds per sentence.
      </PageHeader>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Text">
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-2">
              <ProfilePicker value={profile} onChange={setProfile} />
              <Choice label="Engine" value={engine} onChange={setEngine} items={engines} />
            </div>
            <Textarea aria-label="Text to speak" rows={6} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
            <div className="flex items-center justify-between">
              <span className="num text-xs text-muted-foreground">{text.length} / 1000</span>
              <Button disabled={!profile || !text.trim() || busy} onClick={go}>
                <Volume2 /> {busy ? "Generating…" : "Generate"}
              </Button>
            </div>
            {engines.length === 0 && (
              <p className="text-sm text-destructive">The voice engine isn&apos;t running yet. It starts with the app and needs a minute or two the first time.</p>
            )}
          </div>
        </Section>
        <Section title="Result">
          {out && profile ? <SynthResult s={out} profileId={profile} text={text} /> : (
            <p className="text-sm text-muted-foreground">Pick a profile and generate.</p>
          )}
        </Section>
      </div>
    </>
  )
}
