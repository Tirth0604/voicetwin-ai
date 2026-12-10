"""Objective clone-quality metrics against held-out recordings of the same speaker.
Speaker similarity is an ECAPA cosine (verification score), not a % of identity."""
import re
from functools import lru_cache

import jiwer
import numpy as np
from scipy.stats import wasserstein_distance

from app.audio.analysis import acoustic
from app.voice.embeddings import ecapa

SR = 16000


@lru_cache
def _asr():
    from faster_whisper import WhisperModel
    return WhisperModel("small", device="cpu", compute_type="int8")


def transcribe(audio: np.ndarray, language: str = "en") -> str:
    segs, _ = _asr().transcribe(audio, language=language, beam_size=1, vad_filter=False)
    return " ".join(s.text for s in segs).strip()


_norm = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(), jiwer.RemoveMultipleSpaces(),
                       jiwer.Strip(), jiwer.ReduceToListOfListOfWords()])
_norm_c = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(),
                         jiwer.RemoveMultipleSpaces(), jiwer.Strip(),
                         jiwer.ReduceToListOfListOfChars()])


def _log_f0(audio: np.ndarray) -> np.ndarray:
    import parselmouth
    p = parselmouth.Sound(audio.astype(np.float64), SR).to_pitch_ac(pitch_floor=60,
                                                                    pitch_ceiling=500)
    f = p.selected_array["frequency"]
    return np.log2(f[f > 0])


def speaker_profile(clips: list[np.ndarray]) -> dict:
    """Reference statistics from the speaker's real held-out recordings."""
    rh = [acoustic.analyze(c)["rhythm"] for c in clips]
    return {"emb": [ecapa.embed(c) for c in clips],
            "log_f0": np.concatenate([_log_f0(c) for c in clips]),
            "art_rate": float(np.mean([r["articulation_rate_syl_per_s"] for r in rh])),
            "pause_rate": float(np.mean([r["pause_rate_per_min"] or 0 for r in rh]))}


def evaluate(audio: np.ndarray, text: str, ref: dict, impostors: list[np.ndarray],
             language: str = "en") -> dict:
    emb = ecapa.embed(audio)
    hyp = transcribe(audio, language)
    lf0 = _log_f0(audio)
    rh = acoustic.analyze(audio)["rhythm"]
    words_t, words_h = re.findall(r"\w+", text.lower()), re.findall(r"\w+", hyp.lower())
    repeated = sum(1 for a, b in zip(words_h, words_h[1:], strict=False) if a == b) - \
        sum(1 for a, b in zip(words_t, words_t[1:], strict=False) if a == b)
    return {
        "speaker_sim": float(np.mean([ecapa.cosine(emb, e) for e in ref["emb"]])),
        "impostor_sim_max": float(max(ecapa.cosine(emb, e) for e in impostors)),
        "wer": float(jiwer.wer(text, hyp, reference_transform=_norm, hypothesis_transform=_norm)),
        "cer": float(jiwer.cer(text, hyp, reference_transform=_norm_c,
                               hypothesis_transform=_norm_c)),
        "transcript": hyp,
        "f0_median_shift_semitones": float(12 * (np.median(lf0) - np.median(ref["log_f0"])))
        if len(lf0) else None,
        "f0_distribution_w1_semitones": float(12 * wasserstein_distance(lf0, ref["log_f0"]))
        if len(lf0) else None,
        "art_rate_dev_pct": float(100 * (rh["articulation_rate_syl_per_s"] - ref["art_rate"])
                                  / ref["art_rate"]),
        "pause_rate_per_min": rh["pause_rate_per_min"],
        "long_internal_silences": sum(1 for p in rh["pause_durations_s"] if p > 1.0),
        "repeated_words": max(repeated, 0),
        "clipping_pct": float((np.abs(audio) >= 0.999).mean() * 100),
        "duration_s": len(audio) / SR,
    }
