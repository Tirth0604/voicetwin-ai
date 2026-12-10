import { raw } from "./api"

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
  { value: "qwen3-tts", label: "Qwen3-TTS (best similarity)" },
  { value: "chatterbox-turbo", label: "Chatterbox Turbo (faster)" },
]
