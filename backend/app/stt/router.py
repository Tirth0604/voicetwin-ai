"""Pick the first available STT provider in configured order; fall back on failure."""
import logging

import numpy as np

from app.core.config import get_settings
from app.stt.providers.base import STTError, Transcript
from app.stt.providers.groq import GroqSTT
from app.stt.providers.local import LocalWhisperSTT

log = logging.getLogger(__name__)
PROVIDERS = {"groq": GroqSTT, "local": LocalWhisperSTT}


async def transcribe(audio: np.ndarray, language: str | None = None, prompt: str | None = None,
                     order: list[str] | None = None) -> Transcript:
    errors = []
    for name in order or get_settings().stt_order:
        p = PROVIDERS[name]()
        if not p.available():
            continue
        try:
            return await p.transcribe(audio, language, prompt)
        except STTError as e:
            log.warning("stt provider %s failed: %s", name, e)
            errors.append(str(e))
    raise STTError("; ".join(errors) or "no STT provider available")
