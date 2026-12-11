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
    tips: list[str] = field(default_factory=list)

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


# Hard limits reject only takes a cloning model cannot use; anything between the hard limit
# and the ideal is accepted with a tip, so ordinary laptop mics and rooms are not turned away.
HARD_SNR_DB, IDEAL_SNR_DB = 8.0, 15.0
HARD_CLIP_PCT, IDEAL_CLIP_PCT = 2.0, 0.1
HARD_PEAK_DBFS, IDEAL_PEAK_DBFS = -45.0, -35.0


def score(m: dict, min_speech_s: float = 3.0) -> tuple[float, list[str], list[str]]:
    """0-100 suitability for cloning reference, hard rejection reasons, and soft tips."""
    reasons: list[str] = []
    tips: list[str] = []
    ratio = m["speech_s"] / m["duration_s"] if m["duration_s"] else 0
    if m["speech_s"] < min_speech_s:
        reasons.append(f"Too little speech ({m['speech_s']:.1f}s < {min_speech_s:.0f}s); "
                       "read the whole script")
    if m["clipping_pct"] > HARD_CLIP_PCT:
        reasons.append(f"Clipping on {m['clipping_pct']:.1f}% of samples is too heavy; "
                       "lower the mic volume in your sound settings")
    elif m["clipping_pct"] > IDEAL_CLIP_PCT:
        tips.append("Slight clipping; a little lower mic volume would sound cleaner")
    snr = m["snr_db"]
    if snr is not None and snr < HARD_SNR_DB:
        reasons.append(f"Too much background noise (SNR {snr:.0f} dB); move somewhere quieter")
    elif snr is not None and snr < IDEAL_SNR_DB:
        tips.append(f"Some background noise (SNR {snr:.0f} dB); a quieter room improves the clone")
    if m["peak_dbfs"] < HARD_PEAK_DBFS:
        reasons.append("Recording is almost silent; check the right microphone is selected")
    elif m["peak_dbfs"] < IDEAL_PEAK_DBFS:
        tips.append("Quiet recording; move a little closer to the microphone")
    snr_part = 40 * min(max(((snr if snr is not None else 30) - 10) / 25, 0), 1)
    clip_part = 20 * max(1 - m["clipping_pct"] / 0.5, 0)
    ratio_part = 20 * min(ratio / 0.7, 1)
    len_part = 20 * min(m["speech_s"] / 10, 1)
    return round(snr_part + clip_part + ratio_part + len_part, 1), reasons, tips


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
    s, reasons, tips = score(m)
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
                           accepted=not reasons, reasons=reasons, tips=tips)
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
    # 0.97: a re-encoded copy scores ~0.99, while re-reading the same script scores lower
    return float(fp_a @ fp_b) > 0.97
