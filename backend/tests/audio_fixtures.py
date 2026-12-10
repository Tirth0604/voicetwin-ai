"""Speech fixtures synthesized with espeak-ng (deterministic, license-free) plus controlled
noise/clipping, so measured quality metrics can be checked against known ground truth."""
import io
import shutil
import subprocess
import tempfile
from functools import lru_cache

import numpy as np
import pytest
import soundfile as sf

from app.audio import io as aio

SR = 16000
TEXT = ("Hello, this is a test of the voice enrollment pipeline. I build machine learning systems, "
        "and today I am recording a reference sample for my voice profile.")

needs_espeak = pytest.mark.skipif(shutil.which("espeak-ng") is None, reason="espeak-ng missing")


@lru_cache
def speech(text: str = TEXT, voice: str = "en-us", pad_s: float = 1.0) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        subprocess.run(["espeak-ng", "-v", voice, "-w", f.name, text], check=True)
        audio = aio.decode(open(f.name, "rb").read(), SR)
    pad = np.zeros(int(pad_s * SR), np.float32)
    return np.concatenate([pad, audio * 0.5, pad]).astype(np.float32)


def add_noise(clean: np.ndarray, snr_db: float, seed: int = 0) -> np.ndarray:
    from app.audio.vad import silero
    mask = silero.speech_mask(silero.frame_probs(clean))
    n = len(mask) * silero.FRAME
    p_speech = (clean[:n].reshape(-1, silero.FRAME) ** 2).mean(axis=1)[mask].mean()
    noise = np.random.default_rng(seed).standard_normal(len(clean)).astype(np.float32)
    noise *= np.sqrt(p_speech / 10 ** (snr_db / 10))
    return (clean + noise).astype(np.float32)


def to_format(audio: np.ndarray, fmt: str) -> bytes:
    wav = io.BytesIO()
    sf.write(wav, audio, SR, format="WAV", subtype="PCM_16")
    if fmt == "wav":
        return wav.getvalue()
    with tempfile.TemporaryDirectory() as d:  # m4a muxer needs a seekable output
        out = f"{d}/out.{fmt}"
        subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", out], input=wav.getvalue(),
                       check=True)
        return open(out, "rb").read()


LIBRI = (__import__("pathlib").Path(__file__).resolve().parents[2]
         / "benchmarks/fixtures/librispeech")


@lru_cache
def libri() -> dict[int, list[tuple[np.ndarray, str]]]:
    """Real human speech (LibriSpeech, CC BY 4.0), grouped by speaker."""
    import json
    by: dict[int, list] = {}
    for m in json.loads((LIBRI / "index.json").read_text()):
        audio = aio.decode((LIBRI / m["file"]).read_bytes(), SR)
        by.setdefault(m["speaker_id"], []).append((audio, m["text"]))
    return by
