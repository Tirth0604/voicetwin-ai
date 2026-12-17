import { useAuth } from "./store"

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
export const WS = API.replace(/^http/, "ws")

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}

async function refreshTokens(): Promise<boolean> {
  const { refresh, set, clear } = useAuth.getState()
  if (!refresh) return false
  const r = await fetch(`${API}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refresh }),
  })
  if (!r.ok) {
    clear()
    return false
  }
  const t = await r.json()
  set({ access: t.access_token, refresh: t.refresh_token })
  return true
}

/** fetch with bearer auth, one silent refresh on 401, FastAPI `detail` surfaced as the error. */
export async function raw(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = useAuth.getState().access
  if (token) headers.set("Authorization", `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json")
  // a lost connection would otherwise leave a page loading forever; the query client retries it
  const signal = init.signal ?? (init.method && init.method !== "GET" ? undefined : AbortSignal.timeout(10_000))
  const r = await fetch(`${API}${path}`, { ...init, headers, signal })
  if (r.status === 401 && retry && (await refreshTokens())) return raw(path, init, false)
  if (!r.ok) {
    let msg = r.statusText
    try {
      const j = await r.json()
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j)
    } catch {}
    throw new ApiError(r.status, msg)
  }
  return r
}

export async function api<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  const r = await raw(path, init)
  return r.status === 204 ? (undefined as T) : r.json()
}

export const post = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, {
    method: "POST",
    body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
  })
export const put = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) })
export const del = (path: string) => api(path, { method: "DELETE" })

export const usd = (v: number) => (v === 0 ? "$0" : v < 0.01 ? `$${v.toFixed(6)}` : `$${v.toFixed(4)}`)

export type Profile = {
  id: string
  name: string
  version: number
  is_active: boolean
  owner_verified: boolean
  accepted_speech_s: number
  enrollment_level: string | null
}
