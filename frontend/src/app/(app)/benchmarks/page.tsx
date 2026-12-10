"use client"
import { useQuery } from "@tanstack/react-query"
import { Empty, PageHeader, Section } from "@/components/common"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"

type Stat = { mean: number; p90: number }
type Summary = Record<string, Record<string, Stat | number>>
type Bench = { created: string; hardware: { cpu_count: number; gpu: string | null }; summary: Summary; sentences: unknown[]; speakers: unknown[] }

const METRICS: [string, string, boolean][] = [
  ["speaker_sim", "Similarity to real voice (ECAPA)", true],
  ["impostor_sim_max", "Similarity to other speakers", false],
  ["verified_as_speaker_pct", "Passes as the speaker (%)", true],
  ["wer", "Word error rate", false],
  ["f0_median_shift_semitones", "Pitch shift (semitones)", false],
  ["art_rate_dev_pct", "Speaking rate deviation (%)", false],
  ["rtf", "Real-time factor (CPU)", false],
]

export default function Benchmarks() {
  const tts = useQuery({ queryKey: ["bench-tts"], queryFn: () => api<Bench>("/benchmarks/tts") })
  const lat = useQuery({ queryKey: ["bench-lat"], queryFn: () => api<Record<string, { n: number; p50_ms: number; p95_ms: number }>>("/benchmarks/latency") })
  const mos = useQuery({ queryKey: ["bench-mos"], queryFn: () => api<Record<string, { n: number; naturalness_mos: number; similarity_mos: number }>>("/benchmarks/ratings") })
  const engines = Object.keys(tts.data?.summary ?? {})
  const fmt = (v: Stat | number | undefined) => v == null ? "—" : typeof v === "number" ? v.toFixed(1) : v.mean.toFixed(3)

  return (
    <>
      <PageHeader title="Benchmarks">
        Objective scores from the last offline benchmark run, your own latency measurements, and your ratings.
        Higher is better where marked ↑.
      </PageHeader>
      <div className="grid gap-4">
        <Section title="Voice cloning" description={tts.data ? `${tts.data.speakers.length} speakers × ${tts.data.sentences.length} held-out sentences · ${tts.data.hardware.gpu ?? `CPU only, ${tts.data.hardware.cpu_count} cores`} · ${new Date(tts.data.created).toLocaleDateString()}` : undefined}>
          {engines.length ? (
            <Table>
              <TableHeader><TableRow><TableHead>Metric</TableHead>{engines.map((e) => <TableHead key={e} className="text-right">{e}</TableHead>)}</TableRow></TableHeader>
              <TableBody>
                {METRICS.map(([k, label, up]) => (
                  <TableRow key={k}>
                    <TableCell>{label} {up ? "↑" : "↓"}</TableCell>
                    {engines.map((e) => <TableCell key={e} className="num text-right">{fmt(tts.data!.summary[e][k])}</TableCell>)}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>{tts.isError ? "No benchmark has been run yet" : "Loading…"}</Empty>}
        </Section>
        <div className="grid gap-4 md:grid-cols-2">
          <Section title="Your latency" description="Measured during your own sessions. Cold = first use after a restart.">
            {lat.data && Object.keys(lat.data).length ? (
              <Table>
                <TableHeader><TableRow><TableHead>Stage</TableHead><TableHead className="text-right">n</TableHead><TableHead className="text-right">p50</TableHead><TableHead className="text-right">p95</TableHead></TableRow></TableHeader>
                <TableBody>
                  {Object.entries(lat.data).map(([k, v]) => (
                    <TableRow key={k}>
                      <TableCell>{k.replaceAll("_", " ")}</TableCell>
                      <TableCell className="num text-right">{v.n}</TableCell>
                      <TableCell className="num text-right">{v.p50_ms.toFixed(0)} ms</TableCell>
                      <TableCell className="num text-right">{v.p95_ms.toFixed(0)} ms</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : <Empty>No measurements yet. Use the live agent or studio.</Empty>}
          </Section>
          <Section title="Your ratings" description="Mean opinion score, 1 to 5, from the studio and comparison lab.">
            {mos.data && Object.keys(mos.data).length ? (
              <Table>
                <TableHeader><TableRow><TableHead>Engine</TableHead><TableHead className="text-right">n</TableHead><TableHead className="text-right">Natural</TableHead><TableHead className="text-right">Like me</TableHead></TableRow></TableHeader>
                <TableBody>
                  {Object.entries(mos.data).map(([e, v]) => (
                    <TableRow key={e}>
                      <TableCell>{e}</TableCell>
                      <TableCell className="num text-right">{v.n}</TableCell>
                      <TableCell className="num text-right">{v.naturalness_mos.toFixed(2)}</TableCell>
                      <TableCell className="num text-right">{v.similarity_mos.toFixed(2)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : <Empty>No ratings yet</Empty>}
          </Section>
        </div>
      </div>
    </>
  )
}
