"""Runs acoustic analysis + speaker embedding for a sample and keeps the profile summary."""
import numpy as np

from app.audio.analysis import acoustic
from app.voice.embeddings import ecapa

SAME_SPEAKER_MIN = 0.5   # calibrated on LibriSpeech fixtures: same >= 0.72, different <= 0.25
MULTI_SPEAKER_MIN = 0.65  # single speaker >= 0.85, two speakers 0.43


def analyze_sample(audio: np.ndarray, transcript: str | None) -> tuple[dict, np.ndarray, float]:
    return acoustic.analyze(audio, transcript), ecapa.embed(audio), \
        ecapa.multi_speaker_score(audio)


def speaker_check(emb: np.ndarray, others: list[np.ndarray]) -> float | None:
    """Similarity of a new sample to the centroid of the profile's existing accepted samples."""
    if not others:
        return None
    c = np.mean(others, axis=0)
    return ecapa.cosine(emb, c)
