import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.database.session import SessionLocal, engine
from app.models import entities as E
from tests.audio_fixtures import libri, needs_espeak, speech, to_format
from tests.conftest import make_user


@pytest.fixture(autouse=True)
def _storage(tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("VT_WORKER_TOKEN", "devtoken")
    from app.core.config import get_settings
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


async def _profile(client, email="owner@example.com", clips=None):
    t = await make_user(client, email)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    c = (await client.post("/voice/consent", headers=h, json={
        "statement_version": "v1", "subject_name": "Owner", "accepted": True})).json()
    p = (await client.post("/voice/profiles", headers=h,
                           json={"name": "main", "consent_id": c["id"]})).json()
    for audio, text in clips or []:
        r = await client.post(f"/voice/profiles/{p['id']}/samples", headers=h,
                              data={"transcript": text},
                              files={"file": ("s.flac", to_format(audio, "flac"))})
        assert r.json()["status"] == "accepted", r.json()
    return h, p, t


ESPEAK_CLIPS = [(speech("I am recording my first sample for the voice profile today."), None),
                (speech("Here is another longer sentence so that the profile has enough clear speech."), None)]


@needs_espeak
async def test_owner_verification_liveness_and_voice(client):
    h, p, _ = await _profile(client, clips=ESPEAK_CLIPS)
    url = f"/voice/profiles/{p['id']}"
    # no challenge -> refused
    r = await client.post(url + "/verify", headers=h,
                          files={"file": ("v.wav", to_format(speech("hello"), "wav"))})
    assert r.status_code == 409
    # replayed old recording (doesn't say the phrase) -> fails
    await client.post(url + "/verify/challenge", headers=h)
    r = (await client.post(url + "/verify", headers=h, files={
        "file": ("v.wav", to_format(ESPEAK_CLIPS[0][0], "wav"))})).json()
    assert not r["verified"] and r["text_score"] < 0.75
    # a different person whose words match the challenge -> fails on voice. We set the
    # expected phrase to what this impostor clip actually says to isolate the voice check.
    await client.post(url + "/verify/challenge", headers=h)
    imp_audio, imp_text = libri()[sorted(libri())[0]][0]
    from app.core.redis import get_redis
    await get_redis().set(f"verify:{p['id']}", imp_text.lower(), ex=60)
    r = (await client.post(url + "/verify", headers=h, files={
        "file": ("v.flac", to_format(imp_audio, "flac"))})).json()
    assert not r["verified"] and r["text_score"] >= 0.75 and r["voice_score"] < 0.5, r
    # the enrolled voice saying the fresh phrase -> verified
    ph = (await client.post(url + "/verify/challenge", headers=h)).json()["phrase"]
    r = (await client.post(url + "/verify", headers=h, files={
        "file": ("v.wav", to_format(speech(ph), "wav"))})).json()
    assert r["verified"], r
    assert (await client.get(url, headers=h)).json()["owner_verified"]


def _ws_client():
    from app.core.redis import get_redis
    from app.main import app
    get_redis.cache_clear()
    return TestClient(app)


def _login(c, email="rep@example.com"):
    c.post("/auth/register", json={"email": email, "password": "correct horse battery"})
    return c.post("/auth/login", json={"email": email,
                                       "password": "correct horse battery"}).json()


def test_representative_mode_requires_verification_and_consent():
    import asyncio
    with _ws_client() as c:
        tok = _login(c)
        h = {"Authorization": f"Bearer {tok['access_token']}"}
        cons = c.post("/voice/consent", headers=h, json={
            "statement_version": "v1", "subject_name": "Owner", "accepted": True}).json()
        p = c.post("/voice/profiles", headers=h, json={"name": "m",
                                                       "consent_id": cons["id"]}).json()
        a, t = libri()[sorted(libri())[1]][0]
        c.post(f"/voice/profiles/{p['id']}/samples", headers=h, data={"transcript": t.lower()},
               files={"file": ("s.flac", to_format(a, "flac"))})

        def start():
            with c.websocket_connect(f"/ws/audio?token={tok['access_token']}") as ws:
                ws.receive_json()
                ws.send_json({"type": "start", "agent": True, "app_mode": "representative",
                              "profile_id": p["id"], "owner_name": "Alex"})
                return ws.receive_json()
        ev = start()
        assert ev["type"] == "error" and "verified" in ev["message"]
        asyncio.run(_mark_verified(p["id"]))
        ev = start()
        assert ev["type"] == "error" and "authorization" in ev["message"]
        r = c.post("/voice/consent", headers=h, json={
            "kind": "representative_mode", "statement_version": "v1", "subject_name": "Alex",
            "accepted": True})
        assert r.status_code == 201
        try:
            up = httpx.get("http://localhost:8101/health", timeout=2).status_code == 200
        except httpx.HTTPError:
            up = False
        if not up:
            pytest.skip("chatterbox worker not running for the disclosure audio")
        with c.websocket_connect(f"/ws/audio?token={tok['access_token']}") as ws:
            ws.receive_json()
            ws.send_json({"type": "start", "agent": True, "app_mode": "representative",
                          "profile_id": p["id"], "owner_name": "Alex",
                          "engine": "chatterbox-turbo"})
            seen = []
            while "audio.chunk" not in seen:
                e = ws.receive_json()
                seen.append(e["type"])
                if e["type"] == "disclosure":
                    assert "AI voice assistant" in e["text"]
                if e["type"] == "audio.chunk":
                    assert ws.receive_bytes()[:4] == b"RIFF"
            # the disclosure comes before any audio
            assert seen.index("disclosure") < seen.index("audio.chunk")


async def _mark_verified(pid):
    import uuid
    async with SessionLocal() as db:
        await db.execute(update(E.VoiceProfile).where(E.VoiceProfile.id == uuid.UUID(pid))
                         .values(owner_verified=True))
        await db.commit()


def test_emergency_stop_closes_live_sessions():
    from starlette.websockets import WebSocketDisconnect
    with _ws_client() as c:
        tok = _login(c, "stop@example.com")
        with c.websocket_connect(f"/ws/audio?token={tok['access_token']}") as ws:
            ws.receive_json()
            r = c.post("/emergency-stop", headers={"Authorization":
                                                   f"Bearer {tok['access_token']}"})
            assert r.json()["stopped_sessions"] == 1
            assert ws.receive_json()["type"] == "emergency_stop"
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


async def test_export_and_full_deletion(client, _storage):
    clips = libri()[sorted(libri())[2]][:1]
    h, p, _ = await _profile(client, clips=[(a, t.lower()) for a, t in clips])
    await client.post("/kb/documents", headers=h, data={"category": "faq"},
                      files={"file": ("faq.md", b"# FAQ\n\nI like tea more than coffee.")})
    z = zipfile.ZipFile(io.BytesIO((await client.get("/privacy/export", headers=h)).content))
    names = z.namelist()
    assert "voice_samples.json" in names and any(n.endswith("_processed.wav") for n in names)
    assert json.loads(z.read("knowledge_documents.json"))[0]["title"] == "faq"
    assert list(_storage.rglob("*.bin"))
    assert (await client.delete("/privacy/account", headers=h)).status_code == 204
    assert not list(_storage.rglob("*.bin"))
    async with engine.connect() as conn:
        for model in (E.User, E.VoiceProfile, E.VoiceSample, E.SpeakerEmbedding,
                      E.KnowledgeDocument, E.DocumentChunk, E.ConsentRecord):
            assert (await conn.execute(select(func.count()).select_from(model))).scalar() == 0
        actions = (await conn.execute(select(E.AuditLog.action, E.AuditLog.user_id)
                                      .where(E.AuditLog.action == "privacy.account_deleted"))
                   ).all()
    assert actions == [("privacy.account_deleted", None)]
    assert (await client.get("/auth/me", headers=h)).status_code == 401


async def test_cross_user_sweep(client):
    clips = libri()[sorted(libri())[2]][:1]
    h1, p1, _ = await _profile(client, "a@example.com", [(a, t.lower()) for a, t in clips])
    d1 = (await client.post("/kb/documents", headers=h1, data={"category": "faq"},
                            files={"file": ("f.md", b"secret fact about A")})).json()
    s1 = (await client.get(f"/voice/profiles/{p1['id']}/samples", headers=h1)).json()[0]
    t2 = await make_user(client, "b@example.com")
    h2 = {"Authorization": f"Bearer {t2['access_token']}"}
    for method, url in [("get", f"/voice/profiles/{p1['id']}"),
                        ("get", f"/voice/profiles/{p1['id']}/samples"),
                        ("get", f"/voice/profiles/{p1['id']}/analysis"),
                        ("delete", f"/voice/profiles/{p1['id']}"),
                        ("get", f"/voice/samples/{s1['id']}/audio"),
                        ("delete", f"/voice/samples/{s1['id']}"),
                        ("delete", f"/kb/documents/{d1['id']}"),
                        ("post", f"/voice/profiles/{p1['id']}/verify/challenge")]:
        r = await getattr(client, method)(url, headers=h2)
        assert r.status_code == 404, (method, url, r.status_code)
    r = await client.post("/tts/synthesize", headers=h2, json={"profile_id": p1["id"],
                                                               "text": "hi"})
    assert r.status_code == 404
    assert (await client.get("/kb/search", headers=h2, params={"q": "secret fact"})).json() == []
    exp = zipfile.ZipFile(io.BytesIO((await client.get("/privacy/export", headers=h2)).content))
    assert json.loads(exp.read("voice_samples.json")) == []


async def test_retention_job(client, _storage):
    clips = libri()[sorted(libri())[2]][:1]
    h, p, _ = await _profile(client, clips=[(a, t.lower()) for a, t in clips])
    assert (await client.put("/privacy/retention", headers=h,
                             json={"retention_days": 30})).status_code == 200
    async with SessionLocal() as db:
        await db.execute(update(E.VoiceSample).values(
            created_at=datetime.now(UTC) - timedelta(days=31)))
        await db.commit()
    from app.security.retention import run
    assert (await run())["samples"] == 1
    assert (await client.get(f"/voice/profiles/{p['id']}/samples", headers=h)).json() == []
    assert not list(_storage.rglob("*.bin"))
