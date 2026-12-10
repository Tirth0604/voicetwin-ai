"use client"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Choice, Empty, PageHeader, Section, Stat } from "@/components/common"
import { Progress } from "@/components/ui/progress"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, usd } from "@/lib/api"

type Item = { kind: string; provider: string; model: string; requests: number; input_tokens: number; output_tokens: number; audio_seconds: number; cost_usd: number }
type Usage = { days: number; items: Item[]; total_usd: number; budget: { day_usd?: number; month_usd?: number; daily_budget?: number; monthly_budget?: number; alert?: boolean; exceeded?: boolean; detail?: string } }

export default function Costs() {
  const [days, setDays] = useState("30")
  const q = useQuery({ queryKey: ["usage", days], queryFn: () => api<Usage>(`/analytics/usage?days=${days}`) })
  const b = q.data?.budget
  const pct = (a?: number, c?: number) => (a != null && c ? Math.min(100, (a / c) * 100) : 0)

  return (
    <>
      <PageHeader title="Cost analytics">
        Every provider call is metered from the usage the provider reports. Self-hosted voice engines have no per-call
        charge. Set limits in Settings; requests stop when a limit is reached.
      </PageHeader>
      <div className="grid gap-4">
        <div className="grid gap-4 md:grid-cols-3">
          <Section title="Total">
            <Stat label={`Last ${days} days`} value={q.data ? usd(q.data.total_usd) : "—"} />
          </Section>
          <Section title="Today">
            <Stat label={b?.daily_budget != null ? `of ${usd(b.daily_budget)} daily limit` : "daily"} value={b?.day_usd != null ? usd(b.day_usd) : "—"} />
            <Progress className="mt-2" value={pct(b?.day_usd, b?.daily_budget)} aria-label="Daily budget used" />
          </Section>
          <Section title="This month">
            <Stat label={b?.monthly_budget != null ? `of ${usd(b.monthly_budget)} monthly limit` : "monthly"} value={b?.month_usd != null ? usd(b.month_usd) : "—"} />
            <Progress className="mt-2" value={pct(b?.month_usd, b?.monthly_budget)} aria-label="Monthly budget used" />
          </Section>
        </div>
        {b?.exceeded && <p className="text-sm text-destructive">Budget reached. New requests are blocked until the period resets or you raise the limit.</p>}
        {b?.alert && <p className="text-sm">You have used over 80% of a budget.</p>}
        <Section title="By model">
          <div className="mb-3">
            <Choice label="Period" value={days} onChange={setDays} className="w-40" items={[
              { value: "1", label: "Today" }, { value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" },
            ]} />
          </div>
          {q.data?.items.length ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Kind</TableHead><TableHead>Model</TableHead><TableHead className="text-right">Requests</TableHead>
                  <TableHead className="text-right">Tokens in/out</TableHead><TableHead className="text-right">Audio</TableHead><TableHead className="text-right">Cost</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {q.data.items.map((i) => (
                  <TableRow key={`${i.kind}${i.provider}${i.model}`}>
                    <TableCell>{i.kind}</TableCell>
                    <TableCell>{i.provider}:{i.model}</TableCell>
                    <TableCell className="num text-right">{i.requests}</TableCell>
                    <TableCell className="num text-right">{i.input_tokens.toLocaleString()} / {i.output_tokens.toLocaleString()}</TableCell>
                    <TableCell className="num text-right">{i.audio_seconds ? `${i.audio_seconds.toFixed(0)} s` : "—"}</TableCell>
                    <TableCell className="num text-right">{usd(i.cost_usd)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>No usage in this period</Empty>}
        </Section>
      </div>
    </>
  )
}
