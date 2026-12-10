"""Groq Whisper (OpenAI-compatible /audio/transcriptions). Not a streaming API: the caller
sends VAD-bounded utterances, never raw silence."""
import math
import time

import httpx
import numpy as np

from app.audio.io import encode_wav
from app.core.config import get_settings
from app.stt.providers.base import Segment, STTError, Transcript

URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class GroqSTT:
    name = "groq"
    streaming = False

    def __init__(self, model: str = "whisper-large-v3-turbo"):
        self.model = model

    def available(self) -> bool:
        return bool(get_settings().groq_api_key.get_secret_value())

    async def transcribe(self, audio: np.ndarray, language: str | None = None,
                         prompt: str | None = None) -> Transcript:
        s = get_settings()
        data = {"model": self.model, "response_format": "verbose_json", "temperature": "0"}
        if language:
            data["language"] = language
        if prompt:  # technical vocabulary / context biasing
            data["prompt"] = prompt[:800]
        t = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(URL, data=data, files={"file": ("a.wav", encode_wav(audio, 16000),
                                                                 "audio/wav")},
                                 headers={"Authorization":
                                          f"Bearer {s.groq_api_key.get_secret_value()}"})
        except httpx.HTTPError as e:
            raise STTError(f"groq unreachable: {type(e).__name__}") from e
        if r.status_code != 200:
            raise STTError(f"groq HTTP {r.status_code}: {r.text[:200]}")
        j = r.json()
        segs = [Segment(x["start"], x["end"], x["text"].strip(),
                        math.exp(x["avg_logprob"]) if "avg_logprob" in x else None)
                for x in j.get("segments", [])]
        conf = float(np.mean([x.confidence for x in segs if x.confidence is not None])) \
            if segs else None
        audio_s = len(audio) / 16000
        price = s.prices.get(f"groq:{self.model}", {}).get("per_audio_hour", 0)
        return Transcript(j.get("text", "").strip(), self.name, self.model, j.get("language"),
                          audio_s, (time.perf_counter() - t) * 1000, conf, segs,
                          # shortcut: bills measured seconds; Groq may round short requests up
                          audio_s / 3600 * price)
