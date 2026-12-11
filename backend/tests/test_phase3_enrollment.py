import numpy as np
import pytest

from app.audio import io as aio
from app.audio.preprocessing import pipeline
from app.audio.vad import silero
from tests.audio_fixtures import SR, add_noise, needs_espeak, speech, to_format
from tests.conftest import make_user

pytestmark = needs_espeak


# ---------- pure pipeline -------------------------------------------------------------------

@pytest.mark.parametrize("target", [10, 20, 30])
def test_snr_measurement_within_3db(target):
    m = pipeline.measure(add_noise(speech(), target))
    assert m["snr_db"] == pytest.approx(target, abs=3)


def test_clipping_detected_and_rejected():
    clipped = np.clip(speech() * 8, -1, 1)
    p = pipeline.process(clipped)
    assert p.report.clipping_pct > 0.1
    assert not p.report.accepted and any("Clipping" in r for r in p.report.reasons)


def test_noisy_sample_rejected_clean_accepted():
    assert pipeline.process(speech()).report.accepted
    noisy = pipeline.process(add_noise(speech(), 5))
    assert not noisy.report.accepted and any("noise" in r for r in noisy.report.reasons)
    assert noisy.report.score < pipeline.process(speech()).report.score


def test_moderate_noise_accepted_with_tip():
    rep = pipeline.process(add_noise(speech(), 12)).report
    assert rep.accepted and any("background noise" in t for t in rep.tips)


def test_slight_clipping_accepted_with_tip():
    a = speech()
    a[: int(len(a) * 0.005)] = 1.0  # 0.5% clipped: a tip, not a rejection
    rep = pipeline.process(a).report
    assert rep.accepted and any("clipping" in t for t in rep.tips)


def test_silence_rejected():
    rep = pipeline.process(np.zeros(SR * 5, np.float32)).report
    assert not rep.accepted and any("Too little speech" in r for r in rep.reasons)


def test_trim_and_loudness_normalization():
    a = speech(pad_s=2.0)
    p = pipeline.process(a * 0.1)
    assert len(p.audio) < len(a) - SR * 3  # most of the 4 s padding removed
    import pyloudnorm as pyln
    assert pyln.Meter(SR).integrated_loudness(p.audio.astype(np.float64)) == pytest.approx(
        pipeline.TARGET_LUFS, abs=1.0)
    assert np.abs(p.audio).max() <= 0.98


def test_vad_frame_latency_under_50ms():
    import time
    a = speech()
    t = time.perf_counter()
    probs = silero.frame_probs(a)
    per_frame_ms = (time.perf_counter() - t) * 1000 / len(probs)
    assert per_frame_ms < 50


def test_vad_segments_speech():
    probs = silero.frame_probs(speech())
    mask = silero.speech_mask(probs)
    assert 0.3 < mask.mean() < 0.95  # padding detected as non-speech, speech detected


def test_near_duplicate_detection():
    a = speech()
    reenc = aio.decode(to_format(a, "mp3"), SR)[: len(a)]
    other = speech("A completely different sentence about cooking pasta on a Sunday.")
    fa, fr, fo = (pipeline.fingerprint(x) for x in (a, reenc, other))
    assert pipeline.is_near_duplicate(fa, len(a) / SR, fr, len(reenc) / SR)
    assert not pipeline.is_near_duplicate(fa, len(a) / SR, fo, len(other) / SR)


@pytest.mark.parametrize("fmt", ["wav", "mp3", "flac", "m4a"])
def test_decode_formats(fmt):
    out = aio.decode(to_format(speech(), fmt), SR)
    assert abs(len(out) - len(speech())) < SR * 0.2


def test_decode_rejects_non_audio():
    with pytest.raises(aio.AudioDecodeError):
        aio.decode(b"definitely not audio" * 100, SR)


# ---------- API -----------------------------------------------------------------------------

async def _consent(client, h, accepted=True):
    return await client.post("/voice/consent", headers=h, json={
        "statement_version": "v1", "subject_name": "Owner", "accepted": accepted})


async def _setup(client, email="owner@example.com"):
    t = await make_user(client, email)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    c = (await _consent(client, h)).json()
    p = (await client.post("/voice/profiles", headers=h,
                           json={"name": "main", "consent_id": c["id"]})).json()
    return h, c, p


async def test_profile_requires_consent(client, tmp_path, monkeypatch):
    t = await make_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert (await _consent(client, h, accepted=False)).status_code == 400
    import uuid
    r = await client.post("/voice/profiles", headers=h,
                          json={"name": "x", "consent_id": str(uuid.uuid4())})
    assert r.status_code == 403


async def test_upload_list_rank_play_delete(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    h, _, p = await _setup(client)
    url = f"/voice/profiles/{p['id']}/samples"
    good = await client.post(url, headers=h, data={"script_id": "conv-1"},
                             files={"file": ("a.mp3", to_format(speech(), "mp3"))})
    assert good.status_code == 201, good.text
    assert good.json()["status"] == "accepted" and good.json()["language"] == "en"
    noisy = await client.post(url, headers=h, files={
        "file": ("b.flac", to_format(add_noise(speech("Another clean sentence for testing the "
                                                      "noise rejection path of the pipeline."),
                                               5), "flac"))})
    assert noisy.json()["status"] == "rejected"
    dup = await client.post(url, headers=h, files={"file": ("a.mp3", to_format(speech(), "mp3"))})
    assert dup.status_code == 409
    ranked = (await client.get(url + "?ranked=true", headers=h)).json()
    assert [s["status"] for s in ranked] == ["accepted", "rejected"]
    assert "fingerprint" not in ranked[0]["quality"]
    audio = await client.get(f"/voice/samples/{good.json()['id']}/audio", headers=h)
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
    # encrypted at rest: no file on disk is a readable WAV/MP3
    files = list(tmp_path.rglob("*.bin"))
    assert len(files) == 4 and all(f.read_bytes()[:4] not in (b"RIFF", b"ID3\x03") for f in files)
    prof = (await client.get(f"/voice/profiles/{p['id']}", headers=h)).json()
    assert prof["accepted_speech_s"] > 3
    assert (await client.delete(f"/voice/samples/{good.json()['id']}", headers=h)).status_code \
        == 204
    assert len(list(tmp_path.rglob("*.bin"))) == 2
    get_settings.cache_clear()


async def test_cross_user_isolation(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    h1, c1, p1 = await _setup(client, "a@example.com")
    s = (await client.post(f"/voice/profiles/{p1['id']}/samples", headers=h1,
                           files={"file": ("a.wav", to_format(speech(), "wav"))})).json()
    t2 = await make_user(client, "b@example.com")
    h2 = {"Authorization": f"Bearer {t2['access_token']}"}
    assert (await client.get(f"/voice/profiles/{p1['id']}", headers=h2)).status_code == 404
    assert (await client.get(f"/voice/samples/{s['id']}/audio", headers=h2)).status_code == 404
    assert (await client.delete(f"/voice/samples/{s['id']}", headers=h2)).status_code == 404
    r = await client.post("/voice/profiles", headers=h2, json={"name": "steal",
                                                               "consent_id": c1["id"]})
    assert r.status_code == 403
    get_settings.cache_clear()


async def test_revoked_consent_blocks_uploads(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    h, c, p = await _setup(client)
    assert (await client.post(f"/voice/consent/{c['id']}/revoke", headers=h)).status_code == 204
    r = await client.post(f"/voice/profiles/{p['id']}/samples", headers=h,
                          files={"file": ("a.wav", to_format(speech(), "wav"))})
    assert r.status_code == 403
    get_settings.cache_clear()


async def test_scripts_cover_required_styles(client):
    cats = {s["category"] for s in (await client.get("/voice/scripts")).json()["scripts"]}
    assert {"conversational", "professional", "technical", "fast", "slow", "question",
            "emotion", "short", "long"} <= cats


async def test_recheck_accepts_takes_rejected_by_stricter_rules(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    h, _, p = await _setup(client)
    url = f"/voice/profiles/{p['id']}/samples"
    monkeypatch.setattr(pipeline, "HARD_PEAK_DBFS", 10.0)  # a gate too strict for any take
    r = await client.post(url, headers=h, files={"file": ("a.wav", to_format(speech(), "wav"))})
    assert r.json()["status"] == "rejected"
    monkeypatch.setattr(pipeline, "HARD_PEAK_DBFS", -45.0)
    out = (await client.post(url + "/recheck", headers=h)).json()
    assert [s["status"] for s in out] == ["accepted"] and out[0]["rejection_reason"] is None
    prof = (await client.get(f"/voice/profiles/{p['id']}", headers=h)).json()
    assert prof["accepted_speech_s"] > 3
    get_settings.cache_clear()
