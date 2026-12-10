"use client"
import { useQuery } from "@tanstack/react-query"
import Link from "next/link"
import { PageHeader, Section, Stat, useProfiles } from "@/components/common"
import { Badge } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"
import { api, usd } from "@/lib/api"

type Engine = { engine: string; loaded?: boolean; device?: string; error?: string }

export default function Dashboard() {
  const profiles = useProfiles()
  const docs = useQuery({ queryKey: ["kb"], queryFn: () => api<unknown[]>("/kb/documents") })
  const usage = useQuery({ queryKey: ["usage", 30], queryFn: () => api<{ total_usd: number; items: { requests: number }[] }>("/analytics/usage?days=30") })
  const engines = useQuery({ queryKey: ["engines"], queryFn: () => api<Engine[]>("/tts/engines") })
  const p = profiles.data?.find((x) => x.is_active)

  const steps = [
    { done: !!p, label: "Give consent and create a voice profile", href: "/enroll" },
    { done: (p?.accepted_speech_s ?? 0) >= 30, label: "Record at least 30 s of accepted speech", href: "/enroll" },
    { done: !!p?.owner_verified, label: "Verify you are the owner of the voice", href: "/enroll" },
    { done: (docs.data?.length ?? 0) > 0, label: "Add your resume or notes to the knowledge base", href: "/kb" },
  ]

  return (
    <>
      <PageHeader title="Dashboard">Where your voice twin stands, and what to do next.</PageHeader>
      <div className="grid gap-4 md:grid-cols-4">
        <Section title="Voice profile">
          <Stat label={p ? `${p.name} v${p.version}` : "None yet"} value={p ? `${p.accepted_speech_s.toFixed(0)} s` : "—"}
            hint={p?.enrollment_level ? `level: ${p.enrollment_level}` : "accepted speech"} />
        </Section>
        <Section title="Owner check">
          <Stat label="Verification" value={p?.owner_verified ? "verified" : "not verified"} />
        </Section>
        <Section title="Knowledge base">
          <Stat label="Documents" value={docs.data?.length ?? "—"} />
        </Section>
        <Section title="Spend (30 days)">
          <Stat label="Provider cost" value={usage.data ? usd(usage.data.total_usd) : "—"}
            hint={usage.data ? `${usage.data.items.reduce((a, b) => a + b.requests, 0)} requests` : undefined} />
        </Section>
      </div>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <Section title="Next steps">
          <ol className="flex flex-col gap-2 text-sm">
            {steps.map((s) => (
              <li key={s.label} className="flex items-center justify-between gap-2">
                <span className={s.done ? "text-muted-foreground line-through" : ""}>{s.label}</span>
                {!s.done && <Link href={s.href} className={buttonVariants({ variant: "outline", size: "sm" })}>Open</Link>}
              </li>
            ))}
          </ol>
        </Section>
        <Section title="Voice engines" description="Self-hosted cloning workers">
          <ul className="flex flex-col gap-2 text-sm">
            {(engines.data ?? []).map((e) => (
              <li key={e.engine} className="flex items-center justify-between">
                <span>{e.engine}</span>
                <Badge variant={e.loaded ? "secondary" : "destructive"}>{e.loaded ? `ready · ${e.device}` : "offline"}</Badge>
              </li>
            ))}
            {engines.isError && <li className="text-muted-foreground">Could not reach the engines</li>}
          </ul>
        </Section>
      </div>
    </>
  )
}
