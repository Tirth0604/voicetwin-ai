"""HTTP client for a TTS engine worker (see tts_workers/). Conditioning is prepared lazily and
reused; a 409 from the worker (restart/eviction) triggers one re-prepare."""
import base64

import httpx

from app.tts.providers.base import Reference, SynthResult


class TTSUnavailable(RuntimeError):
    pass


class WorkerTTS:
    def __init__(self, name: str, base_url: str, token: str, timeout: float = 300):
        self.name, self.base_url, self.token, self.timeout = name, base_url, token, timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout,
                                 headers={"X-Worker-Token": self.token})

    async def health(self) -> dict:
        try:
            async with self._client() as c:
                r = await c.get("/health", timeout=3)
                r.raise_for_status()
                return {"available": True, **r.json()}
        except httpx.HTTPError as e:
            return {"available": False, "engine": self.name, "error": type(e).__name__}

    async def synthesize(self, voice_key: str, text: str, language: str,
                         reference: Reference) -> SynthResult:
        prepared_ms = None
        try:
            async with self._client() as c:
                for attempt in (0, 1):
                    r = await c.post("/synthesize", json={"voice_id": voice_key, "text": text,
                                                          "language": language})
                    if r.status_code == 409 and attempt == 0:
                        p = await c.post("/prepare", json={
                            "voice_id": voice_key, "ref_text": reference.text,
                            "ref_audio_b64": base64.b64encode(reference.wav).decode()})
                        p.raise_for_status()
                        prepared_ms = p.json()["prepare_ms"]
                        continue
                    break
        except httpx.HTTPError as e:
            raise TTSUnavailable(f"{self.name} unreachable: {type(e).__name__}") from e
        if r.status_code == 422:
            raise ValueError(r.json().get("detail", "unsupported request"))
        if r.status_code != 200:
            raise TTSUnavailable(f"{self.name} failed with HTTP {r.status_code}")
        h = r.headers
        return SynthResult(r.content, self.name, float(h["X-Gen-Ms"]), float(h["X-Audio-S"]),
                           float(h["X-RTF"]), prepared_ms)


def get_provider(engine: str) -> WorkerTTS:
    from app.core.config import get_settings
    s = get_settings()
    if engine not in s.tts_workers:
        raise KeyError(engine)
    return WorkerTTS(engine, s.tts_workers[engine], s.worker_token.get_secret_value())
