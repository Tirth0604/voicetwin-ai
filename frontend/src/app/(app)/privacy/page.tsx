"use client"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, Trash2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Choice, PageHeader, Section } from "@/components/common"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { api, del, put, raw } from "@/lib/api"
import { useAuth } from "@/lib/store"

export default function Privacy() {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<{ email: string; retention_days: number | null }>("/auth/me") })
  const [picked, setRetention] = useState<string | null>(null)
  const retention = picked ?? (me.data?.retention_days ? String(me.data.retention_days) : "keep")
  const [confirm, setConfirm] = useState("")
  const clear = useAuth((s) => s.clear)

  async function saveRetention(v: string) {
    setRetention(v)
    try {
      await put("/privacy/retention", { retention_days: v === "keep" ? null : Number(v) })
      toast.success("Retention saved")
      qc.invalidateQueries({ queryKey: ["me"] })
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function exportData() {
    try {
      const r = await raw("/privacy/export", { signal: AbortSignal.timeout(300_000) })
      const a = document.createElement("a")
      a.href = URL.createObjectURL(await r.blob())
      a.download = "voicetwin-export.zip"
      a.click()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function deleteAccount() {
    try {
      await del("/privacy/account")
      clear()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Privacy">
        Your recordings, voice embeddings and documents are encrypted with a key unique to your account. You can take
        everything out or delete everything at any time.
      </PageHeader>
      <div className="grid gap-4 md:grid-cols-2">
        <Section title="Retention" description="Recordings and conversations older than this are deleted automatically.">
          <Choice label="Retention" value={retention} onChange={saveRetention} items={[
            { value: "keep", label: "Keep until I delete" }, { value: "7", label: "7 days" },
            { value: "30", label: "30 days" }, { value: "90", label: "90 days" }, { value: "365", label: "1 year" },
          ]} />
        </Section>
        <Section title="Export" description="A zip of your consents, profiles, samples metadata, sessions, messages, documents, usage and audit log.">
          <Button variant="outline" onClick={exportData}><Download /> Export my data</Button>
        </Section>
        <Section title="Delete account" description="Deletes your account, every recording, voice profile, document and log. This cannot be undone.">
          <Dialog>
            <DialogTrigger render={<Button variant="destructive"><Trash2 /> Delete everything</Button>} />
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Delete your account?</DialogTitle>
                <DialogDescription>All recordings, voice profiles, documents and history are erased permanently. Type DELETE to confirm.</DialogDescription>
              </DialogHeader>
              <Input aria-label="Type DELETE to confirm" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
              <DialogFooter>
                <DialogClose render={<Button variant="outline">Cancel</Button>} />
                <Button variant="destructive" disabled={confirm !== "DELETE"} onClick={deleteAccount}>Delete permanently</Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </Section>
      </div>
    </>
  )
}
