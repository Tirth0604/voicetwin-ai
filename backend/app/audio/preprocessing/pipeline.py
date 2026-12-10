"""Enrollment-sample preprocessing: measure, gently clean, trim, normalize, score.

Cleaning is deliberately conservative (partial spectral gating, no EQ/pitch change) so the
speaker's timbre and accent are preserved. Echo cancellation happens at capture time in the
browser (getUserMedia echoCancellation); it cannot be undone after recording."""
from dataclasses import asdict, dataclass, field

import noisereduce as nr
import numpy as np
import pyloudnorm as pyln

from app.audio.vad import silero

SR = silero.SR
TARGET_LUFS = -20.0
EPS = 1e-12


@dataclass
class QualityReport:
    duration_s: float
    speech_s: float
    speech_ratio: float
    snr_db: float | None
    clipping_pct: float
    peak_dbfs: float
    lufs: float | None
    score: float
    accepted: bool
    reasons: list[str] = field(default_factory=list)

    def dict(self) -> dict:
        return asdict(self)


def _db(p: float) -> float:
    return 10 * np.log10(max(p, EPS))


def measure(audio: np.ndarray, mask: np.ndarray | None = None) -> dict:
    if mask is None:
        mask = silero.speech_mask(silero.frame_probs(audio))
    n = len(mask) * silero.FRAME
    frames = audio[:n].reshape(-1, silero.FRAME) if n else np.zeros((0, silero.FRAME))
    power = (frames ** 2).mean(axis=1) if len(frames) else np.array([])
    sp, ns = power[mask], power[~mask]
    snr = None
    if len(sp) and len(ns) >= 5:
        noise = float(np.median(ns))
        snr = _db(max(float(sp.mean()) - noise, EPS) / max(noise, EPS))
    clipping = float((np.abs(audio) >= 0.999).mean() * 100) if len(audio) else 0.0
    peak = float(np.abs(audio).max()) if len(audio) else 0.0
    lufs = None
    if len(audio) >= SR // 2:
        val = pyln.Meter(SR).integrated_loudness(audio.astype(np.float64))
        lufs = None if np.isinf(val) else float(val)
    return {"duration_s": len(audio) / SR, "speech_s": float(mask.sum() * silero.FRAME / SR),
            "snr_db": snr, "clipping_pct": clipping, "peak_dbfs": 20 * np.log10(max(peak, EPS)),
            "lufs": lufs}


def score(m: dict, min_speech_s: float = 3.0) -> tuple[float, list[str]]:
    """0-100 suitability for cloning reference. Thresholds follow common zero-shot TTS guidance:
    clean (>= 20 dB SNR), unclipped, mostly speech."""
    reasons: list[str] = []
    ratio = m["speech_s"] / m["duration_s"] if m["duration_s"] else 0
    if m["speech_s"] < min_speech_s:
        reasons.append(f"Too little speech ({m['speech_s']:.1f}s < {min_speech_s:.0f}s)")
    if m["clipping_pct"] > 0.1:
        reasons.append(f"Clipping on {m['clipping_pct']:.2f}% of samples; lower input gain")
    if m["snr_db"] is not None and m["snr_db"] < 15:
        reasons.append(f"Background noise too high (SNR {m['snr_db']:.0f} dB < 15 dB)")
    if m["peak_dbfs"] < -35:
        reasons.append("Recording is too quiet; move closer to the microphone")
    snr_part = 40 * min(max(((m["snr_db"] if m["snr_db"] is not None else 30) - 10) / 25, 0), 1)
    clip_part = 20 * max(1 - m["clipping_pct"] / 0.5, 0)
    ratio_part = 20 * min(ratio / 0.7, 1)
    len_part = 20 * min(m["speech_s"] / 10, 1)
    return round(snr_part + clip_part + ratio_part + len_part, 1), reasons


@dataclass
class Processed:
    audio: np.ndarray
    report: QualityReport
    segments_s: list[tuple[float, float]]


def process(audio: np.ndarray, denoise: bool = True) -> Processed:
    """audio: mono float32 at 16 kHz (see app.audio.io.decode)."""
    probs = silero.frame_probs(audio)
    mask = silero.speech_mask(probs)
    m = measure(audio, mask)
    s, reasons = score(m)
    clean = audio
    segs = silero.segments(mask)
    if segs:
        pad = 6  # keep ~200 ms of natural lead-in/out
        a = max(segs[0][0] - pad, 0) * silero.FRAME
        b = min(segs[-1][1] + pad, len(mask)) * silero.FRAME
        clean = audio[a:b]
        offset = a / SR
    else:
        offset = 0.0
    if denoise and len(clean) > SR // 2 and (m["snr_db"] is None or m["snr_db"] < 35):
        clean = nr.reduce_noise(y=clean, sr=SR, stationary=True, prop_decrease=0.6)
    loud = pyln.Meter(SR).integrated_loudness(clean.astype(np.float64)) if len(clean) > SR // 2 \
        else float("-inf")
    if np.isfinite(loud):
        clean = pyln.normalize.loudness(clean.astype(np.float64), loud, TARGET_LUFS)
        peak = np.abs(clean).max()
        if peak > 0.98:  # never introduce clipping when normalizing
            clean = clean * (0.98 / peak)
    report = QualityReport(duration_s=m["duration_s"], speech_s=m["speech_s"],
                           speech_ratio=m["speech_s"] / m["duration_s"] if m["duration_s"] else 0,
                           snr_db=m["snr_db"], clipping_pct=m["clipping_pct"],
                           peak_dbfs=m["peak_dbfs"], lufs=m["lufs"], score=s,
                           accepted=not reasons, reasons=reasons)
    seg_s = [(a * silero.FRAME / SR - offset, b * silero.FRAME / SR - offset) for a, b in segs]
    return Processed(clean.astype(np.float32), report, seg_s)


def fingerprint(audio: np.ndarray, frames: int = 100) -> np.ndarray:
    """Time-aligned log-mel fingerprint (silence-trimmed, resampled to a fixed frame count) for
    detecting the same take re-uploaded or re-encoded. MFCC averages are not enough: two
    different sentences from one speaker look alike on average."""
    import librosa
    y, _ = librosa.effects.trim(audio, top_db=35)
    mel = librosa.power_to_db(librosa.feature.melspectrogram(y=y, sr=SR, n_mels=32) + 1e-10)
    idx = np.linspace(0, mel.shape[1] - 1, frames)
    fp = np.stack([np.interp(idx, np.arange(mel.shape[1]), band) for band in mel])
    fp = fp - fp.mean(axis=1, keepdims=True)
    return (fp / (np.linalg.norm(fp) + EPS)).ravel()


def is_near_duplicate(fp_a: np.ndarray, dur_a: float, fp_b: np.ndarray, dur_b: float) -> bool:
    if abs(dur_a - dur_b) > 0.05 * max(dur_a, dur_b) or fp_a.shape != fp_b.shape:
        return False
    return float(fp_a @ fp_b) > 0.9
