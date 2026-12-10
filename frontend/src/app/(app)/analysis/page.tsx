"use client"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Empty, PageHeader, ProfilePicker, Section } from "@/components/common"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"

type Analysis = { summary: Record<string, number>; samples: { id: string; script_id: string | null }[] }

// Readable names for the acoustic features most people care about; everything else is listed raw.
const LABELS: Record<string, string> = {
  "pitch.mean_hz": "Average pitch (Hz)",
  "pitch.median_hz": "Median pitch (Hz)",
  "pitch.std_hz": "Pitch variation (Hz)",
  "pitch.range_st": "Pitch range (semitones)",
  "voice_quality.jitter_local": "Jitter",
  "voice_quality.shimmer_local": "Shimmer",
  "voice_quality.hnr_db": "Harmonics-to-noise (dB)",
  "rhythm.articulation_rate": "Articulation rate (syll/s)",
  "rhythm.speech_rate": "Speech rate (syll/s)",
  "rhythm.pause_ratio": "Pause ratio",
  "loudness_lufs": "Loudness (LUFS)",
}

export default function AnalysisPage() {
  const [profile, setProfile] = useState<string | null>(null)
  const q = useQuery({
    queryKey: ["analysis", profile],
    queryFn: () => api<Analysis>(`/voice/profiles/${profile}/analysis`),
    enabled: !!profile,
  })
  const entries = Object.entries(q.data?.summary ?? {})
  const groups = entries.reduce<Record<string, [string, number][]>>((acc, [k, v]) => {
    const g = k.includes(".") ? k.split(".")[0] : "general"
    ;(acc[g] ??= []).push([k, v])
    return acc
  }, {})

  return (
    <>
      <PageHeader title="Voice analysis">
        Measured from your accepted recordings with Praat and librosa, weighted by duration. These describe your voice;
        they are what the clone is compared against.
      </PageHeader>
      <div className="mb-4"><ProfilePicker value={profile} onChange={setProfile} /></div>
      {!profile ? <Empty>Pick a voice profile</Empty> : !entries.length ? <Empty>No accepted samples analysed yet</Empty> : (
        <div className="grid gap-4 md:grid-cols-2">
          {Object.entries(groups).map(([g, rows]) => (
            <Section key={g} title={g.replaceAll("_", " ")}>
              <Table>
                <TableHeader><TableRow><TableHead>Feature</TableHead><TableHead className="text-right">Value</TableHead></TableRow></TableHeader>
                <TableBody>
                  {rows.map(([k, v]) => (
                    <TableRow key={k}>
                      <TableCell>{LABELS[k] ?? (k.split(".").slice(1).join(".") || k)}</TableCell>
                      <TableCell className="num text-right">{Math.abs(v) < 0.01 && v !== 0 ? v.toExponential(2) : v.toFixed(2)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Section>
          ))}
          <p className="text-sm text-muted-foreground md:col-span-2">From {q.data?.samples.length} accepted sample(s).</p>
        </div>
      )}
    </>
  )
}
