"use client"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { toast } from "sonner"
import { PageHeader, Section } from "@/components/common"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api, post, put } from "@/lib/api"
import { useAuth } from "@/lib/store"

type Me = { email: string; role: string; daily_budget_usd: number; monthly_budget_usd: number; retention_days: number | null }

export default function SettingsPage() {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me") })
  const [edit, setEdit] = useState<{ daily?: string; monthly?: string }>({})
  const daily = edit.daily ?? String(me.data?.daily_budget_usd ?? "")
  const monthly = edit.monthly ?? String(me.data?.monthly_budget_usd ?? "")
  const setDaily = (v: string) => setEdit((e) => ({ ...e, daily: v }))
  const setMonthly = (v: string) => setEdit((e) => ({ ...e, monthly: v }))
  const clear = useAuth((s) => s.clear)

  async function save(e: React.FormEvent) {
    e.preventDefault()
    try {
      await put("/analytics/budget", { daily_budget_usd: Number(daily), monthly_budget_usd: Number(monthly) })
      toast.success("Limits saved")
      qc.invalidateQueries({ queryKey: ["me"] })
      qc.invalidateQueries({ queryKey: ["usage"] })
    } catch (err) {
      toast.error((err as Error).message)
    }
  }

  async function logoutAll() {
    try {
      await post("/auth/logout-all")
      clear()
    } catch (err) {
      toast.error((err as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid gap-4 md:grid-cols-2">
        <Section title="Spending limits" description="LLM and speech-to-text calls stop when a limit is reached. Alerts appear at 80%.">
          <form onSubmit={save} className="flex flex-col gap-3">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="daily">Daily limit (USD)</Label>
              <Input id="daily" type="number" min={0} max={1000} step="0.01" value={daily} onChange={(e) => setDaily(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="monthly">Monthly limit (USD)</Label>
              <Input id="monthly" type="number" min={0} max={10000} step="0.01" value={monthly} onChange={(e) => setMonthly(e.target.value)} />
            </div>
            <Button type="submit" className="self-start">Save limits</Button>
          </form>
        </Section>
        <Section title="Account" description={me.data ? `${me.data.email} · ${me.data.role}` : undefined}>
          <p className="mb-3 text-sm text-muted-foreground">Signs out every browser and device, including any open live sessions on reconnect.</p>
          <Button variant="outline" onClick={logoutAll}>Sign out everywhere</Button>
        </Section>
      </div>
    </>
  )
}
