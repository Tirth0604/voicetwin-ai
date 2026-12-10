"use client"
import { useQuery } from "@tanstack/react-query"
import { api, type Profile } from "@/lib/api"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"

export function PageHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <header className="mb-6 flex flex-col gap-1">
      <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
      {children && <p className="max-w-2xl text-sm text-muted-foreground">{children}</p>}
    </header>
  )
}

export function Section({
  title,
  description,
  children,
  className,
}: {
  title: string
  description?: React.ReactNode
  children: React.ReactNode
  className?: string
}) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

export function Choice({
  value,
  onChange,
  items,
  label,
  placeholder = "Choose…",
  className,
}: {
  value: string | null
  onChange: (v: string) => void
  items: { value: string; label: string }[]
  label: string
  placeholder?: string
  className?: string
}) {
  return (
    <Select items={items} value={value} onValueChange={(v) => v != null && onChange(String(v))}>
      <SelectTrigger aria-label={label} className={className ?? "w-56"}>
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {items.map((i) => (
          <SelectItem key={i.value} value={i.value}>
            {i.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="num text-lg">{value}</span>
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </div>
  )
}

export function useProfiles() {
  return useQuery({ queryKey: ["profiles"], queryFn: () => api<Profile[]>("/voice/profiles") })
}

export function ProfilePicker({ value, onChange, className }: { value: string | null; onChange: (v: string) => void; className?: string }) {
  const { data = [] } = useProfiles()
  const items = data
    .filter((p) => p.is_active)
    .map((p) => ({ value: p.id, label: `${p.name} v${p.version}${p.owner_verified ? " · verified" : ""}` }))
  return <Choice label="Voice profile" value={value} onChange={onChange} items={items} placeholder="Voice profile" className={className} />
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="py-6 text-center text-sm text-muted-foreground">{children}</p>
}
