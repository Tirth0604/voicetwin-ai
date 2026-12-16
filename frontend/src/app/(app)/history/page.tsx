"use client"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Empty, PageHeader, Section } from "@/components/common"
import { Badge } from "@/components/ui/badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, usd } from "@/lib/api"

type Sess = { id: string; mode: string; started_at: string; ai_disclosed: boolean; cost_usd: number }
type Msg = { role: string; speaker: string | null; text: string; is_question: boolean | null; sources: { title: string }[] | null; created_at: string }

export default function HistoryPage() {
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: () => api<Sess[]>("/sessions") })
  const [open, setOpen] = useState<string | null>(null)
  const msgs = useQuery({ queryKey: ["messages", open], queryFn: () => api<Msg[]>(`/sessions/${open}/messages`), enabled: !!open })

  return (
    <>
      <PageHeader title="History">Past sessions and what was said. Retention settings delete old sessions automatically.</PageHeader>
      <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
        <Section title="Sessions">
          {sessions.data?.length ? (
            <Table>
              <TableHeader><TableRow><TableHead>Started</TableHead><TableHead>Mode</TableHead><TableHead className="text-right">Cost</TableHead></TableRow></TableHeader>
              <TableBody>
                {sessions.data.map((s) => (
                  <TableRow key={s.id} onClick={() => setOpen(s.id)} data-state={open === s.id ? "selected" : undefined} className="cursor-pointer">
                    <TableCell>
                      <button className="text-left underline-offset-4 hover:underline" onClick={() => setOpen(s.id)}>
                        {new Date(s.started_at).toLocaleString()}
                      </button>
                    </TableCell>
                    <TableCell><Badge variant="outline">{s.mode}</Badge>{s.ai_disclosed && <Badge variant="secondary" className="ml-1">disclosed</Badge>}</TableCell>
                    <TableCell className="num text-right">{usd(s.cost_usd)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>
              {sessions.isPending ? "Loading…" : sessions.isError ? "Could not load your sessions. Refresh the page to try again." : "No sessions yet"}
            </Empty>}
        </Section>
        <Section title="Conversation">
          {!open ? <Empty>Pick a session</Empty> : msgs.data?.length ? (
            <ol className="flex flex-col gap-3 text-sm" data-testid="conversation">
              {msgs.data.map((m, i) => (
                <li key={i} className="grid grid-cols-[5rem_1fr] gap-2">
                  <span className="text-xs text-muted-foreground">{m.speaker ?? m.role}{m.is_question && " · Q"}</span>
                  <span>
                    {m.text}
                    {m.sources?.length ? <span className="block text-xs text-muted-foreground">Sources: {m.sources.map((s) => s.title).join(", ")}</span> : null}
                  </span>
                </li>
              ))}
            </ol>
          ) : <Empty>
              {msgs.isPending ? "Loading…" : msgs.isError ? "Could not load this conversation. Pick it again or refresh." : "No stored messages in this session"}
            </Empty>}
        </Section>
      </div>
    </>
  )
}
