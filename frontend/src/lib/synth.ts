import { useQuery } from "@tanstack/react-query"
import { api, raw } from "./api"

export type Synth = { url: string; engine: string; genMs: number; rtf: number; audioS: number }

/** Calls /tts/synthesize; the returned WAV carries an "AI-generated" label in its metadata. */
export async function synthesize(profileId: string, text: string, engine?: string): Promise<Synth> {
  const r = await raw("/tts/synthesize", {
    method: "POST",
    body: JSON.stringify({ profile_id: profileId, text, engine: engine || null }),
  })
  return {
    url: URL.createObjectURL(await r.blob()),
    engine: r.headers.get("X-Engine") ?? engine ?? "",
    genMs: Number(r.headers.get("X-Gen-Ms")),
    rtf: Number(r.headers.get("X-RTF")),
    audioS: Number(r.headers.get("X-Audio-S")),
  }
}

export const ENGINES = [
  { value: "chatterbox-turbo", label: "Chatterbox Turbo (runs on CPU)" },
  { value: "qwen3-tts", label: "Qwen3-TTS (optional, needs more RAM)" },
]

/** Engines whose worker is running right now (all of them until the first check answers). */
export function useEngines() {
  const q = useQuery({
    queryKey: ["engines"],
    queryFn: () => api<{ engine: string; available: boolean }[]>("/tts/engines"),
    refetchInterval: 30_000,
  })
  const up = new Set(q.data?.filter((e) => e.available).map((e) => e.engine))
  return q.data ? ENGINES.filter((e) => up.has(e.value)) : ENGINES
}
