"""End-to-end check of practice mode and the meeting disclosure against a running API, over the
same WebSocket the browser uses: real speech in -> local Whisper -> LLM -> cloned voice out.

A LibriSpeech speaker (CC BY 4.0) stands in for the owner: two clips enroll the voice, a third
(never used for enrollment) is streamed in as the owner's spoken practice answer, and the
cloned answer is compared with held-out clips of that speaker and of other speakers (ECAPA).

Usage: python benchmarks/practice_meeting_e2e.py --api http://localhost:8000 --out DIR
Needs the API, Postgres, Redis, the Chatterbox worker and an LLM (Groq key or local)."""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf
import websockets

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backend"))
from app.audio import io as aio  # noqa: E402
from app.voice.embeddings import ecapa  # noqa: E402

LIBRI = ROOT / "fixtures/librispeech"
SR = 16000


def speakers() -> dict[int, list[tuple[Path, str]]]:
    by: dict[int, list] = {}
    for m in json.loads((LIBRI / "index.json").read_text()):
        by.setdefault(m["speaker_id"], []).append((LIBRI / m["file"], m["text"]))
    return by


async def setup(c: httpx.AsyncClient, clips) -> tuple[dict, str]:
    email = f"e2e-{int(time.time())}@example.com"
    (await c.post("/auth/register", json={"email": email, "password": "correct horse 1"})) \
        .raise_for_status()
    tok = (await c.post("/auth/login", json={"email": email, "password": "correct horse 1"})) \
        .json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    for name, cat in (("resume.md", "resume"), ("projects.md", "project")):
        (await c.post("/kb/documents", headers=h, data={"category": cat}, files={
            "file": (name, (ROOT / "fixtures/kb" / name).read_bytes())})).raise_for_status()
    st = (await c.get("/voice/consent/statement")).json()
    consent = (await c.post("/voice/consent", headers=h, json={
        "kind": "voice_enrollment", "statement_version": st["version"], "subject_name": "Owner",
        "accepted": True})).json()
    p = (await c.post("/voice/profiles", headers=h, json={
        "name": "owner", "consent_id": consent["id"]})).json()["id"]
    for path, text in clips:
        r = await c.post(f"/voice/profiles/{p}/samples", headers=h, data={"transcript": text.lower()},
                         files={"file": (path.name, path.read_bytes())})
        assert r.json()["status"] == "accepted", r.text
    return {"token": tok, "h": h}, p


class Session:
    def __init__(self, ws):
        self.ws, self.t0, self.log, self.audio = ws, time.perf_counter(), [], []

    async def next(self, timeout=600) -> dict:
        ev = json.loads(await asyncio.wait_for(self.ws.recv(), timeout))
        ev["_t_ms"] = round((time.perf_counter() - self.t0) * 1000)
        if "bytes" in ev:
            self.audio.append((ev, await self.ws.recv()))
        self.log.append(ev)
        if ev["type"] == "error":
            raise RuntimeError(ev)
        return ev

    async def until(self, kind: str) -> dict:
        while (ev := await self.next())["type"] != kind:
            pass
        return ev


def wav_cat(chunks) -> np.ndarray:
    return np.concatenate([aio.decode(w, SR) for _, w in chunks]) if chunks else np.zeros(1)


async def practice(api: str, user: dict, profile: str, answer_clip: Path) -> dict:
    url = api.replace("http", "ws", 1) + f"/ws/audio?token={user['token']}"
    async with websockets.connect(url, max_size=None) as ws:
        s = Session(ws)
        await s.until("ready")
        await ws.send(json.dumps({"type": "start", "agent": True, "app_mode": "practice",
                                  "stt": "local", "language": "en", "profile_id": profile,
                                  "engine": "chatterbox-turbo", "mode": "short",
                                  "practice_kind": "interview",
                                  "practice_topic": "an ML engineer role", "owner_name": "Alex"}))
        ready = await s.until("agent.ready")
        t = time.perf_counter()
        await ws.send(json.dumps({"type": "next_question"}))
        q = await s.until("practice.question")
        q_ms = (time.perf_counter() - t) * 1000
        audio = aio.decode(answer_clip.read_bytes(), SR)
        pcm = (np.clip(np.concatenate([audio, np.zeros(SR, np.float32)]), -1, 1) * 32767) \
            .astype("<i2").tobytes()
        for i in range(0, len(pcm), 1024):  # real-time pacing, 32 ms frames like the browser
            await ws.send(pcm[i:i + 1024])
            await asyncio.sleep(0.032)
        t_end = time.perf_counter()
        heard = await s.until("practice.heard")
        stt_ms = (time.perf_counter() - t_end) * 1000
        t_done = time.perf_counter()
        await ws.send(json.dumps({"type": "answer_done"}))
        fb = done = None
        while not (fb and done and s.log[-1]["type"] == "state" and s.log[-1]["to"] == "LISTENING"):
            ev = await s.next()
            fb = ev if ev["type"] == "practice.feedback" else fb
            done = ev if ev["type"] == "answer.done" else done
        await ws.send(json.dumps({"type": "stop"}))
    t_done_ms = round((t_done - s.t0) * 1000)
    return {"ready": ready, "question": q["text"], "question_ms": round(q_ms),
            "heard": heard["text"], "stt_after_speech_end_ms": round(stt_ms),
            "feedback": {k: fb[k] for k in ("score", "strengths", "improvements", "summary")},
            "model_answer": done["text"], "llm_first_token_ms": done.get("llm_ttft_ms"),
            "model_answer_text_done_ms": done["_t_ms"] - t_done_ms,
            "feedback_ms": fb["_t_ms"] - t_done_ms,
            "first_cloned_audio_ms": s.audio[0][0]["_t_ms"] - t_done_ms if s.audio else None,
            "spoken_chunks": len(s.audio), "chunks": s.audio}


async def meeting(api: str, user: dict, profile: str) -> dict:
    url = api.replace("http", "ws", 1) + f"/ws/audio?token={user['token']}"
    async with websockets.connect(url, max_size=None) as ws:
        s = Session(ws)
        await s.until("ready")
        await ws.send(json.dumps({"type": "start", "agent": True, "app_mode": "meeting",
                                  "profile_id": profile, "engine": "chatterbox-turbo",
                                  "mode": "short", "owner_name": "Alex"}))
        await s.until("agent.ready")
        await ws.send(json.dumps({"type": "ask", "text": "Alex, what did you build at your internship?"}))
        draft = await s.until("approval.required")
        spoken_before_approval = len(s.audio)
        await ws.send(json.dumps({"type": "approve", "draft_id": draft["draft_id"]}))
        disclosure = await s.until("disclosure")
        while not (s.log[-1]["type"] == "state" and s.log[-1]["to"] == "LISTENING"):
            await s.until("state")
        await ws.send(json.dumps({"type": "stop"}))
    texts = [e["text"] for e, _ in s.audio]
    return {"draft": draft["text"], "audio_before_approval": spoken_before_approval,
            "disclosure": disclosure["text"], "spoken_order": texts, "chunks": s.audio}


async def main(api: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    by = speakers()
    owner = sorted(by)[0]
    clips = by[owner]
    async with httpx.AsyncClient(base_url=api, timeout=600) as c:
        user, profile = await setup(c, clips[:2])
    p = await practice(api, user, profile, clips[2][0])
    m = await meeting(api, user, profile)
    clone = wav_cat(p["chunks"])
    sf.write(out / "practice-model-answer-cloned.wav", clone, SR)
    sf.write(out / "meeting-disclosure-then-answer.wav", wav_cat(m["chunks"]), SR)
    e = ecapa.embed(clone)
    own = [ecapa.cosine(e, ecapa.embed(aio.decode(f.read_bytes(), SR))) for f, _ in clips[3:]]
    other = [ecapa.cosine(e, ecapa.embed(aio.decode(f.read_bytes(), SR)))
             for spk, cl in by.items() if spk != owner for f, _ in cl[:2]]
    res = {k: v for k, v in p.items() if k != "chunks"} | {
        "voice_similarity_to_owner": round(float(np.mean(own)), 3),
        "voice_similarity_to_other_speakers_max": round(float(max(other)), 3),
        "meeting": {k: v for k, v in m.items() if k != "chunks"}}
    (out / "practice_meeting_e2e.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--out", default=str(ROOT / "results/practice_e2e"))
    a = ap.parse_args()
    asyncio.run(main(a.api, Path(a.out)))
