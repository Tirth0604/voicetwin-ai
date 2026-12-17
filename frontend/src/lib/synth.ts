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

export type Engine = { engine: string; loaded?: boolean; device?: string; error?: string }

const LABELS: Record<string, string> = {
  zipvoice: "ZipVoice (runs on CPU)",
  "qwen3-tts": "Qwen3-TTS",
  "chatterbox-turbo": "Chatterbox Turbo",
}

export function useEngines() {
  return useQuery({
    queryKey: ["engines"],
    queryFn: () => api<Engine[]>("/tts/engines"),
    // an engine that is still loading its model shows up without a page reload
    refetchInterval: (q) => (q.state.data?.every((e) => e.loaded) ? false : 5000),
  })
}

/** Only engines that can speak right now, as Choice items. */
export const engineItems = (engines?: Engine[]) =>
  (engines ?? []).filter((e) => e.loaded).map((e) => ({ value: e.engine, label: LABELS[e.engine] ?? e.engine }))
