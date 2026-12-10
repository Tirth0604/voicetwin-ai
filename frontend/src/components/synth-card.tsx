"use client"
import { Download } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Stat } from "@/components/common"
import { buttonVariants, Button } from "@/components/ui/button"
import { Slider } from "@/components/ui/slider"
import { post } from "@/lib/api"
import type { Synth } from "@/lib/synth"

/** One synthesized clip: player, timing, download, and an optional 1-5 rating saved for MOS. */
export function SynthResult({ s, profileId, text }: { s: Synth; profileId: string; text: string }) {
  const [nat, setNat] = useState(3)
  const [sim, setSim] = useState(3)
  const [saved, setSaved] = useState(false)
  async function rate() {
    try {
      await post("/benchmarks/ratings", { profile_id: profileId, engine: s.engine, naturalness: nat, similarity: sim, text })
      setSaved(true)
      toast.success("Rating saved")
    } catch (e) {
      toast.error((e as Error).message)
    }
  }
  return (
    <div className="flex flex-col gap-4">
      <audio controls src={s.url} className="w-full" aria-label={`${s.engine} output`} />
      <div className="grid grid-cols-3 gap-4">
        <Stat label="Generation" value={`${s.genMs.toFixed(0)} ms`} />
        <Stat label="Audio" value={`${s.audioS.toFixed(1)} s`} />
        <Stat label="Real-time factor" value={s.rtf.toFixed(2)} hint="below 1 is faster than real time" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Rating label="Naturalness" value={nat} onChange={setNat} />
        <Rating label="Sounds like me" value={sim} onChange={setSim} />
      </div>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={saved} onClick={rate}>{saved ? "Rated" : "Save rating"}</Button>
        <a href={s.url} download={`voicetwin-${s.engine}-AI-generated.wav`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <Download /> Download (labelled AI-generated)
        </a>
      </div>
    </div>
  )
}

function Rating({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex justify-between text-xs text-muted-foreground"><span>{label}</span><span className="num">{value} / 5</span></div>
      <Slider aria-label={label} min={1} max={5} step={1} value={[value]}
        onValueChange={(v) => onChange(Array.isArray(v) ? v[0] : v)} />
    </div>
  )
}
