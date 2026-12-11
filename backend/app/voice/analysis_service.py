"""Runs acoustic analysis + speaker embedding for a sample and keeps the profile summary."""
import numpy as np

from app.audio.analysis import acoustic
from app.audio.vad import silero
from app.voice.embeddings import ecapa

SAME_SPEAKER_MIN = 0.5   # calibrated on LibriSpeech fixtures: same >= 0.72, different <= 0.25
MULTI_SPEAKER_MIN = 0.65  # single speaker >= 0.85, two speakers 0.43
# Enrollment rejects only below these; between them and the values above it accepts with a tip.
# Real laptop mics and rooms score lower than studio fixtures, but different people stay <= 0.43.
SAME_SPEAKER_HARD = 0.35
MULTI_SPEAKER_HARD = 0.5


def speech_only(audio: np.ndarray) -> np.ndarray:
    """Drop pauses so a window of breath or room noise is not mistaken for a second voice."""
    mask = silero.speech_mask(silero.frame_probs(audio))
    n = len(mask) * silero.FRAME
    if not mask.any():
        return audio
    return audio[:n].reshape(-1, silero.FRAME)[mask].ravel()


def analyze_sample(audio: np.ndarray, transcript: str | None) -> tuple[dict, np.ndarray, float]:
    return acoustic.analyze(audio, transcript), ecapa.embed(audio), \
        ecapa.multi_speaker_score(speech_only(audio))


def speaker_check(emb: np.ndarray, others: list[np.ndarray]) -> float | None:
    """Similarity of a new sample to the centroid of the profile's existing accepted samples."""
    if not others:
        return None
    c = np.mean(others, axis=0)
    return ecapa.cosine(emb, c)
