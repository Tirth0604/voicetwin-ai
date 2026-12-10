"use client"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Search, Trash2, Upload } from "lucide-react"
import { useRef, useState } from "react"
import { toast } from "sonner"
import { Choice, Empty, PageHeader, Section } from "@/components/common"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, del, post } from "@/lib/api"

type Doc = { id: string; title: string; category: string; version: number; chunks: number }
type Hit = { chunk_id: string; title: string; heading: string | null; text: string; cosine: number; rerank: number | null }

const CATEGORIES = ["resume", "project", "github", "portfolio", "academic", "skills", "experience",
  "interview_notes", "meeting_agenda", "company", "faq", "other"]

export default function KB() {
  const qc = useQueryClient()
  const docs = useQuery({ queryKey: ["kb"], queryFn: () => api<Doc[]>("/kb/documents") })
  const [category, setCategory] = useState("resume")
  const [busy, setBusy] = useState(false)
  const [q, setQ] = useState("")
  const [hits, setHits] = useState<Hit[] | null>(null)
  const file = useRef<HTMLInputElement>(null)

  async function upload(f: File) {
    setBusy(true)
    const fd = new FormData()
    fd.append("file", f)
    fd.append("category", category)
    try {
      const d = await post<Doc & { status: string }>("/kb/documents", fd)
      toast.success(d.status === "unchanged" ? `${d.title} is unchanged` : `Indexed ${d.title} v${d.version}: ${d.chunks} chunks`)
      qc.invalidateQueries({ queryKey: ["kb"] })
    } catch (e) {
      toast.error((e as Error).message)
    }
    setBusy(false)
  }

  async function search(e: React.FormEvent) {
    e.preventDefault()
    try { setHits(await api<Hit[]>(`/kb/search?q=${encodeURIComponent(q)}&k=5`)) } catch (err) { toast.error((err as Error).message) }
  }

  return (
    <>
      <PageHeader title="Knowledge base">
        The agent answers only from what is here. Upload your resume, project notes or FAQs (PDF, DOCX, Markdown,
        text). Uploading a changed file with the same title creates a new version.
      </PageHeader>
      <div className="grid gap-4">
        <Section title="Documents">
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Choice label="Category" value={category} onChange={setCategory} items={CATEGORIES.map((c) => ({ value: c, label: c.replace("_", " ") }))} />
            <input ref={file} type="file" hidden accept=".pdf,.docx,.md,.markdown,.txt"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = "" }} />
            <Button disabled={busy} onClick={() => file.current?.click()}><Upload /> {busy ? "Indexing…" : "Upload document"}</Button>
          </div>
          {docs.data?.length ? (
            <Table>
              <TableHeader><TableRow><TableHead>Title</TableHead><TableHead>Category</TableHead><TableHead className="text-right">Version</TableHead><TableHead className="text-right">Chunks</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {docs.data.map((d) => (
                  <TableRow key={d.id}>
                    <TableCell>{d.title}</TableCell>
                    <TableCell><Badge variant="outline">{d.category}</Badge></TableCell>
                    <TableCell className="num text-right">{d.version}</TableCell>
                    <TableCell className="num text-right">{d.chunks}</TableCell>
                    <TableCell className="text-right">
                      <Button size="icon-sm" variant="ghost" aria-label={`Delete ${d.title}`}
                        onClick={() => del(`/kb/documents/${d.id}`).then(() => qc.invalidateQueries({ queryKey: ["kb"] }), (e) => toast.error(e.message))}>
                        <Trash2 />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>No documents yet</Empty>}
        </Section>
        <Section title="Test retrieval" description="See exactly which passages the agent would use for a question.">
          <form onSubmit={search} className="mb-4 flex gap-2">
            <Input aria-label="Search question" placeholder="What did I build at my last job?" value={q} onChange={(e) => setQ(e.target.value)} />
            <Button type="submit" variant="secondary" disabled={!q.trim()}><Search /> Search</Button>
          </form>
          {hits && (hits.length ? (
            <ol className="flex flex-col gap-3 text-sm" data-testid="hits">
              {hits.map((h) => (
                <li key={h.chunk_id} className="rounded-md border p-3">
                  <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                    <span>{h.title}{h.heading && ` › ${h.heading}`}</span>
                    <span className="num">cos {h.cosine.toFixed(2)}{h.rerank != null && ` · rerank ${h.rerank.toFixed(1)}`}</span>
                  </div>
                  <p className="line-clamp-4">{h.text}</p>
                </li>
              ))}
            </ol>
          ) : <Empty>Nothing relevant. The agent would say it is not sure.</Empty>)}
        </Section>
      </div>
    </>
  )
}
