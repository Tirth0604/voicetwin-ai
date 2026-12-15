import numpy as np

from app.voice.cloning import references as r


def test_long_reference_is_cut_in_a_pause():
    audio = np.random.default_rng(0).standard_normal(20 * r.SR).astype(np.float32) * 0.1
    audio[int(6.0 * r.SR):int(6.4 * r.SR)] = 0  # the only pause
    out = r.clip(audio)
    assert 6.0 < len(out) / r.SR < 6.4


def test_short_reference_is_kept_whole():
    audio = np.ones(5 * r.SR, np.float32)
    assert len(r.clip(audio)) == len(audio)
