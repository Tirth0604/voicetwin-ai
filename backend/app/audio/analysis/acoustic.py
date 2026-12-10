"""Acoustic and speaking-style analysis. Praat (via Parselmouth) for voice-quality measures,
Librosa for spectral features, Silero VAD for pause structure. Every number is measured from
audio; nothing is estimated from priors."""
import re

import librosa
import numpy as np
import parselmouth
from parselmouth.praat import call

from app.audio.vad import silero

SR = silero.SR


def _f(x) -> float | None:
    x = float(x)
    return None if not np.isfinite(x) else round(x, 4)


def pitch_stats(snd: parselmouth.Sound, floor: float = 65, ceiling: float = 500) -> dict:
    pitch = snd.to_pitch_ac(pitch_floor=floor, pitch_ceiling=ceiling)
    f0 = pitch.selected_array["frequency"]
    f0 = f0[f0 > 0]
    if len(f0) < 5:
        return {"f0_mean_hz": None, "voiced_frames": int(len(f0))}
    semis = 12 * np.log2(f0 / np.median(f0))
    return {
        "f0_mean_hz": _f(f0.mean()), "f0_median_hz": _f(np.median(f0)),
        "f0_std_hz": _f(f0.std()), "f0_p5_hz": _f(np.percentile(f0, 5)),
        "f0_p95_hz": _f(np.percentile(f0, 95)),
        "pitch_range_semitones": _f(np.percentile(semis, 95) - np.percentile(semis, 5)),
        "voiced_frames": int(len(f0)),
        "f0_histogram": np.histogram(f0, bins=24, range=(floor, ceiling))[0].tolist(),
    }


def voice_quality(snd: parselmouth.Sound, floor: float = 65, ceiling: float = 500) -> dict:
    pp = call(snd, "To PointProcess (periodic, cc)", floor, ceiling)
    harm = call(snd, "To Harmonicity (cc)", 0.01, floor, 0.1, 1.0)
    return {
        "jitter_local_pct": _f(call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3) * 100),
        "shimmer_local_pct": _f(call([snd, pp], "Get shimmer (local)", 0, 0, 0.0001, 0.02, 1.3,
                                     1.6) * 100),
        "hnr_db": _f(call(harm, "Get mean", 0, 0)),
    }


def formants(snd: parselmouth.Sound, max_formant: float = 5500) -> dict:
    """Mean F1-F3 over voiced frames only (unvoiced frames give meaningless formants)."""
    fm = snd.to_formant_burg(maximum_formant=max_formant)
    pitch = snd.to_pitch_ac()
    out: dict[str, float | None] = {}
    times = [t for t in pitch.xs() if pitch.get_value_at_time(t) == pitch.get_value_at_time(t)
             and pitch.get_value_at_time(t) > 0]
    for n in (1, 2, 3):
        vals = np.array([fm.get_value_at_time(n, t) for t in times])
        vals = vals[np.isfinite(vals)]
        out[f"f{n}_hz"] = _f(np.median(vals)) if len(vals) else None
    return out


def spectral(audio: np.ndarray) -> dict:
    S = np.abs(librosa.stft(audio, n_fft=1024, hop_length=256))
    rms = librosa.feature.rms(S=S, frame_length=1024)[0]
    voiced = rms > np.percentile(rms, 30)
    cent = librosa.feature.spectral_centroid(S=S, sr=SR)[0][voiced]
    bw = librosa.feature.spectral_bandwidth(S=S, sr=SR)[0][voiced]
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(librosa.feature.melspectrogram(
        S=S ** 2, sr=SR)), n_mfcc=13)[:, voiced]
    return {
        "spectral_centroid_hz": _f(cent.mean()), "spectral_bandwidth_hz": _f(bw.mean()),
        "mfcc_mean": [round(float(x), 3) for x in mfcc.mean(axis=1)],
        "mfcc_std": [round(float(x), 3) for x in mfcc.std(axis=1)],
        "rms_dbfs_mean": _f(20 * np.log10(rms[voiced].mean() + 1e-12)),
        "loudness_variation_db": _f(np.std(20 * np.log10(rms[voiced] + 1e-12))),
    }


def syllable_nuclei(snd: parselmouth.Sound) -> int:
    """De Jong & Wempe style syllable count: voiced intensity peaks that stand out (>2 dB dip
    between them) and are above the utterance's median intensity."""
    inten = snd.to_intensity(minimum_pitch=50)
    vals, times = inten.values[0], inten.xs()
    pitch = snd.to_pitch_ac()
    thresh = np.median(vals)
    peaks = [i for i in range(1, len(vals) - 1)
             if vals[i] > vals[i - 1] and vals[i] >= vals[i + 1] and vals[i] > thresh]
    kept: list[int] = []
    for i in peaks:
        if kept and min(vals[kept[-1]:i + 1]) > min(vals[i], vals[kept[-1]]) - 2:
            if vals[i] > vals[kept[-1]]:
                kept[-1] = i
            continue
        kept.append(i)
    return sum(1 for i in kept if (pitch.get_value_at_time(times[i]) or 0) > 0)


def rhythm(audio: np.ndarray, snd: parselmouth.Sound, transcript: str | None) -> dict:
    mask = silero.speech_mask(silero.frame_probs(audio))
    frame_s = silero.FRAME / SR
    segs = silero.segments(mask, min_gap_frames=1)
    pauses = [(b2 - a1) * frame_s for (_, a1), (b2, _) in zip(segs, segs[1:], strict=False)
              if (b2 - a1) * frame_s >= 0.25]
    if segs:
        total = (segs[-1][1] - segs[0][0]) * frame_s
    else:
        total = 0.0
    phonation = max(total - sum(pauses), 1e-6)
    syl = syllable_nuclei(snd)
    words = len(re.findall(r"\b\w+\b", transcript)) if transcript else None
    return {
        "speaking_time_s": _f(total), "phonation_time_s": _f(phonation),
        "pause_count": len(pauses), "pause_rate_per_min": _f(len(pauses) / total * 60)
        if total else None,
        "pause_mean_s": _f(np.mean(pauses)) if pauses else 0.0,
        "pause_durations_s": [round(p, 3) for p in pauses],
        "syllables": syl, "speech_rate_syl_per_s": _f(syl / total) if total else None,
        "articulation_rate_syl_per_s": _f(syl / phonation),
        "words_per_minute": _f(words / total * 60) if words and total else None,
    }


def analyze(audio: np.ndarray, transcript: str | None = None) -> dict:
    """audio: mono float32 16 kHz. Pitch floor/ceiling adapt to the speaker after a first pass,
    as Praat practice recommends, so low and high voices are both tracked accurately."""
    snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=SR)
    first = pitch_stats(snd)
    floor, ceiling = 65.0, 500.0
    if first.get("f0_median_hz"):
        floor = max(50.0, 0.65 * first["f0_p5_hz"])
        ceiling = min(700.0, 1.6 * first["f0_p95_hz"])
    p = pitch_stats(snd, floor, ceiling)
    max_formant = 5000 if (p.get("f0_median_hz") or 200) < 160 else 5500
    return {
        "pitch": p, "voice_quality": voice_quality(snd, floor, ceiling),
        "formants": formants(snd, max_formant), "spectral": spectral(audio),
        "rhythm": rhythm(audio, snd, transcript), "duration_s": _f(len(audio) / SR),
    }


def aggregate(results: list[dict]) -> dict:
    """Duration-weighted mean of scalar features across samples for the profile summary."""
    def walk(prefix, objs, weights, out):
        first = objs[0]
        for k, v in first.items():
            vals = [o.get(k) for o in objs]
            if isinstance(v, dict):
                walk(f"{prefix}{k}.", vals, weights, out)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                pairs = [(x, w) for x, w in zip(vals, weights, strict=False)
                         if isinstance(x, (int, float))]
                if pairs:
                    out[f"{prefix}{k}"] = round(sum(x * w for x, w in pairs)
                                                / sum(w for _, w in pairs), 4)
    out: dict[str, float] = {}
    if results:
        walk("", results, [r.get("duration_s") or 1 for r in results], out)
    return out
