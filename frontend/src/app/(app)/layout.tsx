"use client"
import {
  AudioLines, BookOpen, Briefcase, ChartColumn, FlaskConical, Gauge, History, LayoutDashboard,
  LogOut, Mic, Radio, Settings, ShieldCheck, SlidersHorizontal, Users, Wallet, OctagonX,
} from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel,
  SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { post } from "@/lib/api"
import { useAuth } from "@/lib/store"

const NAV = [
  { label: "Overview", items: [{ href: "/", title: "Dashboard", icon: LayoutDashboard }] },
  {
    label: "Voice",
    items: [
      { href: "/enroll", title: "Enrollment", icon: Mic },
      { href: "/analysis", title: "Voice analysis", icon: AudioLines },
      { href: "/studio", title: "Voice studio", icon: SlidersHorizontal },
      { href: "/compare", title: "Comparison lab", icon: FlaskConical },
    ],
  },
  {
    label: "Agent",
    items: [
      { href: "/live", title: "Live agent", icon: Radio },
      { href: "/interview", title: "Mock interview", icon: Briefcase },
      { href: "/meeting", title: "Meeting copilot", icon: Users },
      { href: "/kb", title: "Knowledge base", icon: BookOpen },
      { href: "/history", title: "History", icon: History },
    ],
  },
  {
    label: "Measure",
    items: [
      { href: "/benchmarks", title: "Benchmarks", icon: Gauge },
      { href: "/costs", title: "Cost analytics", icon: Wallet },
    ],
  },
  {
    label: "Account",
    items: [
      { href: "/settings", title: "Settings", icon: Settings },
      { href: "/privacy", title: "Privacy", icon: ShieldCheck },
    ],
  },
]

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter()
  const path = usePathname()
  const { access, email, clear } = useAuth()
  const [ready, setReady] = useState(false)

  // zustand/persist hydrates from localStorage after the first client render
  useEffect(() => {
    const done = () => setReady(true)
    if (useAuth.persist.hasHydrated()) done()
    return useAuth.persist.onFinishHydration(done)
  }, [])
  useEffect(() => {
    if (ready && !access) router.replace("/login")
  }, [ready, access, router])

  async function emergencyStop() {
    try {
      const r = await post<{ stopped_sessions: number }>("/emergency-stop")
      toast.success(`Stopped ${r.stopped_sessions} live session(s)`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  if (!ready || !access) return null
  return (
    <SidebarProvider>
      <Sidebar>
        <SidebarHeader>
          <div className="flex items-center gap-2 px-2 py-1.5">
            <ChartColumn className="size-4" aria-hidden />
            <span className="font-semibold tracking-tight">VoiceTwin</span>
          </div>
        </SidebarHeader>
        <SidebarContent>
          {NAV.map((g) => (
            <SidebarGroup key={g.label}>
              <SidebarGroupLabel>{g.label}</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {g.items.map((i) => (
                    <SidebarMenuItem key={i.href}>
                      <SidebarMenuButton isActive={path === i.href} render={<Link href={i.href} />}>
                        <i.icon />
                        <span>{i.title}</span>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </SidebarContent>
        <SidebarFooter>
          <div className="truncate px-2 text-xs text-muted-foreground">{email}</div>
          <Button variant="ghost" size="sm" className="justify-start" onClick={() => { clear(); router.replace("/login") }}>
            <LogOut /> Sign out
          </Button>
        </SidebarFooter>
      </Sidebar>
      <SidebarInset>
        <header className="sticky top-0 z-10 flex h-12 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur">
          <SidebarTrigger />
          <Separator orientation="vertical" className="h-4" />
          <span className="text-sm text-muted-foreground">
            {NAV.flatMap((g) => g.items).find((i) => i.href === path)?.title}
          </span>
          <Button variant="destructive" size="sm" className="ml-auto" onClick={emergencyStop}>
            <OctagonX /> Emergency stop
          </Button>
        </header>
        <div className="mx-auto w-full max-w-6xl p-6">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  )
}
