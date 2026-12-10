"""Choose reference audio for zero-shot cloning: the best accepted, non-held-out sample that
has a transcript (Qwen3 needs ref_text) and 5-15 s of speech (both engines' guidance)."""
import hashlib

from app.models.entities import VoiceSample


def pick(samples: list[VoiceSample]) -> VoiceSample | None:
    ok = [s for s in samples if s.status == "accepted" and not s.held_out]

    def rank(s: VoiceSample):
        speech = (s.quality or {}).get("speech_s", 0)
        return (s.transcript is not None, 5 <= speech <= 15, s.quality_score or 0)
    return max(ok, key=rank, default=None)


def voice_key(profile_id, profile_version: int, sample: VoiceSample) -> str:
    return hashlib.sha256(f"{profile_id}:{profile_version}:{sample.id}".encode()).hexdigest()[:32]
