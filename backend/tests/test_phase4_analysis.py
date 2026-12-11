import itertools

import numpy as np
import pytest

from app.audio.analysis import acoustic
from app.voice import analysis_service as va
from app.voice.embeddings import ecapa
from tests.audio_fixtures import SR, libri, to_format
from tests.conftest import make_user


def pulse_train(f0: float, jitter: float, seconds: float = 2.0, seed: int = 0):
    """Glottal-like pulse train with controlled period perturbation; returns audio and the
    ground-truth local jitter computed from the generated periods."""
    rng = np.random.default_rng(seed)
    periods, t = [], 0.0
    while t < seconds:
        p = (1 / f0) * (1 + rng.uniform(-jitter, jitter))
        periods.append(p)
        t += p
    times = np.cumsum(periods)
    x = np.zeros(int(seconds * SR) + SR)
    x[(times * SR).astype(int)] = 1.0
    import scipy.signal as ss
    b, a = ss.butter(2, 900 / (SR / 2))
    x = ss.lfilter(b, a, x)[: int(seconds * SR)]
    periods = np.array(periods[:-1])
    truth = np.mean(np.abs(np.diff(periods))) / periods.mean() * 100
    return (0.5 * x / np.abs(x).max()).astype(np.float32), truth


def test_pitch_on_pure_tone():
    t = np.arange(SR * 3) / SR
    r = acoustic.analyze((0.3 * np.sin(2 * np.pi * 120 * t)).astype(np.float32))
    assert r["pitch"]["f0_mean_hz"] == pytest.approx(120, abs=1)
    assert r["voice_quality"]["hnr_db"] > 40
    assert r["voice_quality"]["jitter_local_pct"] < 0.1


@pytest.mark.parametrize("jit", [0.01, 0.03])
def test_jitter_matches_ground_truth(jit):
    audio, truth = pulse_train(150, jit)
    measured = acoustic.analyze(audio)["voice_quality"]["jitter_local_pct"]
    assert measured == pytest.approx(truth, rel=0.35)


def test_analysis_on_real_speech_is_plausible():
    audio, text = libri()[1272][0]
    r = acoustic.analyze(audio, text)
    assert 70 < r["pitch"]["f0_median_hz"] < 300
    assert 200 < r["formants"]["f1_hz"] < 900 and 900 < r["formants"]["f2_hz"] < 2500
    assert 0 < r["voice_quality"]["jitter_local_pct"] < 5
    assert 2 < r["rhythm"]["articulation_rate_syl_per_s"] < 8
    assert 80 < r["rhythm"]["words_per_minute"] < 260
    assert len(r["spectral"]["mfcc_mean"]) == 13


def test_pause_detection():
    import librosa
    (a, _), (b, _) = libri()[374][:2]
    a, b = librosa.effects.trim(a, top_db=30)[0], librosa.effects.trim(b, top_db=30)[0]
    gap = np.zeros(int(0.8 * SR), np.float32)
    alone = sum(acoustic.analyze(x)["rhythm"]["pause_count"] for x in (a, b))
    r = acoustic.analyze(np.concatenate([a, gap, b]))["rhythm"]
    assert r["pause_count"] == alone + 1  # the inserted gap, plus the speaker's own pauses
    assert any(abs(d - 0.8) < 0.15 for d in r["pause_durations_s"])


def test_ecapa_separates_real_speakers():
    by = libri()
    emb = {(spk, i): ecapa.embed(a) for spk, clips in by.items() for i, (a, _) in enumerate(clips)}
    same, diff = [], []
    for (k1, e1), (k2, e2) in itertools.combinations(emb.items(), 2):
        (same if k1[0] == k2[0] else diff).append(ecapa.cosine(e1, e2))
    assert min(same) > va.SAME_SPEAKER_MIN > max(diff)


def test_multi_speaker_score():
    s = list(libri())
    one = np.concatenate([libri()[s[0]][0][0], libri()[s[0]][1][0]])
    two = np.concatenate([libri()[s[0]][0][0], libri()[s[1]][0][0]])
    assert ecapa.multi_speaker_score(one) > va.MULTI_SPEAKER_MIN > ecapa.multi_speaker_score(two)


def test_pauses_do_not_look_like_a_second_speaker():
    s = list(libri())
    a, b = libri()[s[0]][0][0], libri()[s[0]][1][0]
    hiss = np.random.default_rng(0).normal(0, 0.003, 16000 * 4).astype(np.float32)
    one = np.concatenate([a, hiss, b, hiss])
    two = np.concatenate([a, hiss, libri()[s[1]][0][0]])
    assert ecapa.multi_speaker_score(va.speech_only(one)) > va.MULTI_SPEAKER_MIN
    assert ecapa.multi_speaker_score(va.speech_only(two)) < va.MULTI_SPEAKER_HARD


def test_aggregate_is_duration_weighted():
    out = acoustic.aggregate([{"duration_s": 1, "pitch": {"f0": 100}},
                              {"duration_s": 3, "pitch": {"f0": 200}}])
    assert out["pitch.f0"] == 175


async def test_api_speaker_safeguards_and_analysis(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    t = await make_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    c = (await client.post("/voice/consent", headers=h, json={
        "statement_version": "v1", "subject_name": "Owner", "accepted": True})).json()
    p = (await client.post("/voice/profiles", headers=h,
                           json={"name": "main", "consent_id": c["id"]})).json()
    url = f"/voice/profiles/{p['id']}/samples"
    spk = list(libri())
    owner, other = libri()[spk[0]], libri()[spk[1]]

    async def up(audio, text=None):
        data = {"transcript": text} if text else {}
        r = await client.post(url, headers=h, data=data,
                              files={"file": ("s.flac", to_format(audio, "flac"))})
        assert r.status_code == 201, r.text
        return r.json()

    first = await up(*owner[0])
    assert first["status"] == "accepted", first
    assert (await up(*owner[1]))["status"] == "accepted"
    wrong = await up(*other[0])
    assert wrong["status"] == "rejected" and "does not match" in wrong["rejection_reason"]
    mixed = await up(np.concatenate([owner[2][0], other[1][0]]))
    assert mixed["status"] == "rejected" and "More than one voice" in mixed["rejection_reason"]

    an = (await client.get(f"/voice/profiles/{p['id']}/analysis", headers=h)).json()
    assert len(an["samples"]) == 2 and an["summary"]["pitch.f0_median_hz"] > 0

    from sqlalchemy import select

    from app.database.session import engine
    from app.models.entities import SpeakerEmbedding
    async with engine.connect() as conn:
        blobs = (await conn.execute(select(SpeakerEmbedding.encrypted_vector))).scalars().all()
    assert len(blobs) == 4 and all(len(b) != 192 * 4 for b in blobs)  # encrypted, not raw
    get_settings.cache_clear()
