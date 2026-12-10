"""SpeechBrain ECAPA-TDNN speaker embeddings (192-d, VoxCeleb-trained). Cosine similarity is
a verification score, not a percentage of "sameness"."""
import os
from functools import lru_cache

import numpy as np
import torch

MODEL_ID = "speechbrain/spkrec-ecapa-voxceleb"
SR = 16000


@lru_cache
def _model():
    from speechbrain.inference.speaker import EncoderClassifier
    savedir = os.path.join(os.environ.get("VT_MODEL_DIR", os.path.expanduser("~/.vt/models")),
                           "ecapa")
    return EncoderClassifier.from_hparams(source=MODEL_ID, savedir=savedir,
                                          run_opts={"device": "cpu"})


def embed(audio: np.ndarray) -> np.ndarray:
    """audio: mono float32 16 kHz -> L2-normalised 192-d float32 vector."""
    with torch.inference_mode():
        e = _model().encode_batch(torch.from_numpy(audio.astype(np.float32))[None]).squeeze()
    v = e.numpy().astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-12)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-12))


def windowed(audio: np.ndarray, win_s: float = 3.0, hop_s: float = 1.5) -> np.ndarray:
    win, hop = int(win_s * SR), int(hop_s * SR)
    if len(audio) <= win:
        return embed(audio)[None]
    return np.stack([embed(audio[i:i + win]) for i in range(0, len(audio) - win + 1, hop)])


def multi_speaker_score(audio: np.ndarray) -> float:
    """Lowest similarity between any window and the clip centroid. A single speaker stays
    high; a second voice pulls some windows away. Threshold is calibrated in tests."""
    w = windowed(audio)
    if len(w) < 2:
        return 1.0
    c = w.mean(axis=0)
    return float(min(cosine(x, c) for x in w))


def to_bytes(v: np.ndarray) -> bytes:
    return v.astype(np.float32).tobytes()


def from_bytes(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)
