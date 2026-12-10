"""Real-inference tests against running TTS workers (tts_workers/). They skip, loudly, when a
worker isn't running; nothing here is mocked."""
import io

import httpx
import numpy as np
import pytest
import soundfile as sf

from app.audio import io as aio
from app.voice import analysis_service as va
from app.voice.embeddings import ecapa
from tests.audio_fixtures import libri, to_format
from tests.conftest import make_user

ENGINES = {"chatterbox-turbo": "http://localhost:8101", "qwen3-tts": "http://localhost:8102"}


def _up(url: str) -> bool:
    try:
        return httpx.get(url + "/health", timeout=2).json().get("loaded", False)
    except httpx.HTTPError:
        return False


@pytest.fixture
async def enrolled(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("VT_WORKER_TOKEN", "devtoken")
    from app.core.config import get_settings
    get_settings.cache_clear()
    t = await make_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    c = (await client.post("/voice/consent", headers=h, json={
        "statement_version": "v1", "subject_name": "Owner", "accepted": True})).json()
    p = (await client.post("/voice/profiles", headers=h,
                           json={"name": "main", "consent_id": c["id"]})).json()
    spk = sorted(libri())[0]
    for audio, text in libri()[spk][:2]:
        r = await client.post(f"/voice/profiles/{p['id']}/samples", headers=h,
                              data={"transcript": text.lower()},
                              files={"file": ("s.flac", to_format(audio, "flac"))})
        assert r.json()["status"] == "accepted"
    yield h, p, spk
    get_settings.cache_clear()


@pytest.mark.parametrize("engine", list(ENGINES))
async def test_clone_sounds_like_owner(enrolled, client, engine):
    if not _up(ENGINES[engine]):
        pytest.skip(f"{engine} worker not running")
    h, p, spk = enrolled
    body = {"profile_id": p["id"], "text": "I designed the retrieval pipeline and measured the "
            "latency on every stage.", "engine": engine}
    r1 = await client.post("/tts/synthesize", headers=h, json=body, timeout=600)
    assert r1.status_code == 200, r1.text
    assert r1.headers["X-Synthetic"] == "true" and "X-Prepare-Ms" in r1.headers
    with sf.SoundFile(io.BytesIO(r1.content)) as f:
        assert "AI-generated" in (f.comment or "")
    audio = aio.decode(r1.content)
    assert 2 < len(audio) / 16000 < 15
    emb = ecapa.embed(audio)
    held_out = [ecapa.embed(a) for a, _ in libri()[spk][2:]]  # never used as reference
    others = [ecapa.embed(a) for s, clips in libri().items() if s != spk for a, _ in clips[:2]]
    own = np.mean([ecapa.cosine(emb, e) for e in held_out])
    other = max(ecapa.cosine(emb, e) for e in others)
    assert own > va.SAME_SPEAKER_MIN and own > other + 0.2, (own, other)
    r2 = await client.post("/tts/synthesize", headers=h, json=body, timeout=600)
    assert r2.status_code == 200 and "X-Prepare-Ms" not in r2.headers  # cached conditioning


async def test_unsupported_language_rejected(enrolled, client):
    if not _up(ENGINES["chatterbox-turbo"]):
        pytest.skip("chatterbox worker not running")
    h, p, _ = enrolled
    r = await client.post("/tts/synthesize", headers=h, json={
        "profile_id": p["id"], "text": "Bonjour", "engine": "chatterbox-turbo", "language": "fr"},
        timeout=600)
    assert r.status_code == 422


async def test_worker_down_returns_503(enrolled, client, monkeypatch):
    h, p, _ = enrolled
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "tts_workers", {"qwen3-tts": "http://localhost:9"})
    r = await client.post("/tts/synthesize", headers=h,
                          json={"profile_id": p["id"], "text": "hi", "engine": "qwen3-tts"})
    assert r.status_code == 503


async def test_revoked_consent_blocks_synthesis(enrolled, client):
    h, p, _ = enrolled
    prof = (await client.get("/voice/profiles", headers=h)).json()[0]
    from sqlalchemy import select

    from app.database.session import engine
    from app.models.entities import VoiceProfile
    async with engine.connect() as conn:
        cid = (await conn.execute(select(VoiceProfile.consent_id))).scalar_one()
    await client.post(f"/voice/consent/{cid}/revoke", headers=h)
    r = await client.post("/tts/synthesize", headers=h,
                          json={"profile_id": prof["id"], "text": "hello"})
    assert r.status_code == 403
