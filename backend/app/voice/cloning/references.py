"""Choose reference audio for zero-shot cloning: the best accepted, non-held-out sample with
5-15 s of speech, cut to a short clip together with the words actually spoken in it."""
import hashlib
from functools import lru_cache

import numpy as np

from app.audio import io as audio_io
from app.models.entities import VoiceSample
from app.stt.providers.local import LocalWhisperSTT
from app.tts.providers.base import Reference

SR = 16000
MIN_S, MAX_S = 4.0, 8.0  # more reference makes every sentence slower without a closer match


def pick(samples: list[VoiceSample]) -> VoiceSample | None:
    ok = [s for s in samples if s.status == "accepted" and not s.held_out]

    def rank(s: VoiceSample):
        speech = (s.quality or {}).get("speech_s", 0)
        return (5 <= speech <= 15, s.quality_score or 0)
    return max(ok, key=rank, default=None)


def voice_key(profile_id, profile_version: int, sample: VoiceSample) -> str:
    return hashlib.sha256(f"{profile_id}:{profile_version}:{sample.id}".encode()).hexdigest()[:32]


def clip(audio: np.ndarray) -> np.ndarray:
    """Cut long audio at its quietest moment between MIN_S and MAX_S, so no word is split."""
    if len(audio) <= MAX_S * SR:
        return audio
    win = SR // 10
    seg = audio[int(MIN_S * SR):int(MAX_S * SR)]
    power = np.convolve(seg ** 2, np.ones(win), "valid")
    return audio[:int(MIN_S * SR) + int(power.argmin()) + win // 2]


@lru_cache(maxsize=8)
def build(wav: bytes) -> Reference:
    """Blocking. The text always comes from the clip itself: a script can be read differently or
    stopped early, uploads have no script, and a mismatch makes the cloned speech garbled."""
    audio = clip(audio_io.decode(wav, SR))
    return Reference(audio_io.encode_wav(audio, SR), LocalWhisperSTT().text(audio, "en"))
