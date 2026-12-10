from functools import lru_cache

import numpy as np
import torch

FRAME = 512  # Silero needs 512-sample frames at 16 kHz (32 ms)
SR = 16000


@lru_cache
def _model():
    from silero_vad import load_silero_vad
    torch.set_num_threads(1)
    return load_silero_vad()


def frame_probs(audio: np.ndarray) -> np.ndarray:
    """Speech probability for each 32 ms frame (16 kHz mono)."""
    model = _model()
    model.reset_states()
    n = len(audio) // FRAME
    x = torch.from_numpy(audio[: n * FRAME].astype(np.float32))
    with torch.inference_mode():
        return np.array([model(x[i * FRAME:(i + 1) * FRAME], SR).item() for i in range(n)])


def speech_mask(probs: np.ndarray, threshold: float = 0.5, hangover: int = 3) -> np.ndarray:
    """Binary mask with short hangover so word endings aren't clipped."""
    mask = probs >= threshold
    out = mask.copy()
    for i in np.flatnonzero(mask):
        out[i: i + hangover + 1] = True
    return out


def segments(mask: np.ndarray, min_gap_frames: int = 10) -> list[tuple[int, int]]:
    """Merge speech runs separated by < min_gap_frames into (start, end) frame ranges."""
    runs: list[list[int]] = []
    for i, m in enumerate(mask):
        if not m:
            continue
        if runs and i - runs[-1][1] <= min_gap_frames:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    return [(a, b) for a, b in runs]
