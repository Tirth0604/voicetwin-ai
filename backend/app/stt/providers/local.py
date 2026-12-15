"""Local Faster-Whisper (CTranslate2). Zero API cost; compute is the cost."""
import asyncio
import math
import time
from functools import lru_cache

import numpy as np

from app.core.config import get_settings
from app.stt.providers.base import Segment, Transcript


@lru_cache
def _model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cpu", compute_type="int8")


class LocalWhisperSTT:
    name = "local"
    streaming = False

    def __init__(self, model: str | None = None):
        self.model = model or get_settings().local_whisper_model

    def available(self) -> bool:
        return True

    def _run(self, audio, language, prompt):
        segs, info = _model(self.model).transcribe(audio, language=language, beam_size=1,
                                                   initial_prompt=prompt, vad_filter=False,
                                                   # timestamp mode can end the transcript after a
                                                   # short heading and drop the rest of the speech
                                                   without_timestamps=True)
        segs = list(segs)
        return segs, info

    def text(self, audio: np.ndarray, language: str | None = None) -> str:
        return " ".join(s.text.strip() for s in self._run(audio, language, None)[0]).strip()

    async def transcribe(self, audio: np.ndarray, language: str | None = None,
                         prompt: str | None = None) -> Transcript:
        t = time.perf_counter()
        segs, info = await asyncio.to_thread(self._run, audio, language, prompt)
        out = [Segment(s.start, s.end, s.text.strip(), math.exp(s.avg_logprob)) for s in segs]
        conf = float(np.mean([s.confidence for s in out])) if out else None
        return Transcript(" ".join(s.text for s in out).strip(), self.name, self.model,
                          info.language, len(audio) / 16000, (time.perf_counter() - t) * 1000,
                          conf, out, 0.0)
