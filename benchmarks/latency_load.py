"""Black-box latency and load benchmark against a running VoiceTwin API (Phase 14).

Measures, over HTTP/WebSocket exactly as the frontend uses them:
  * end of speech -> final transcript, per STT provider (LibriSpeech clips, WER too)
  * practice answer handed in -> first LLM token and -> full model answer (text-only agent)
  * practice answer handed in -> first synthesized audio chunk (cloned voice)
  * concurrency: N users asking at once (time to first token, errors) and parallel KB searches

Usage: python benchmarks/latency_load.py --api http://localhost:8000 [--users 8]
Needs the API with Postgres, Redis, the TTS workers and a Groq key. Results go to
benchmarks/results/latency_<utc>.json and LATENCY.md. Hardware is recorded with the results."""
import argparse
import asyncio
import json
import os
import platform
import re
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jiwer
import numpy as np
import redis
import soundfile as sf
import websockets

ROOT = Path(__file__).resolve().parent
FIX = ROOT / "fixtures"
PASSWORD = "correct-horse-battery"
QUESTIONS = [q for q, _ in json.loads((ROOT / "datasets/rag_labels.json").read_text())]


def pct(xs, p):
    return round(float(np.percentile(xs, p)), 1) if xs else None


def summary(xs):
    return {"n": len(xs), "p50_ms": pct(xs, 50), "p95_ms": pct(xs, 95),
            "mean_ms": round(statistics.fmean(xs), 1) if xs else None}


async def make_user(c: httpx.AsyncClient, tag: str, voice: bool) -> dict:
    email = f"bench-{tag}-{int(time.time() * 1000)}@example.com"
    (await c.post("/auth/register", json={"email": email, "password": PASSWORD})).raise_for_status()
    t = (await c.post("/auth/login", json={"email": email, "password": PASSWORD})).json()
    h = {"Authorization": f"Bearer {t['access_token']}"}
    for name, cat in (("resume.md", "resume"), ("projects.md", "project")):
        (await c.post("/kb/documents", headers=h, data={"category": cat},
                      files={"file": (name, (FIX / "kb" / name).read_bytes())})).raise_for_status()
    profile = None
    if voice:
        st = (await c.get("/voice/consent/statement")).json()
        consent = (await c.post("/voice/consent", headers=h, json={
            "kind": "voice_enrollment", "statement_version": st["version"],
            "subject_name": "Benchmark", "accepted": True})).json()
        profile = (await c.post("/voice/profiles", headers=h, json={
            "name": "bench", "consent_id": consent["id"]})).json()["id"]
        clip = FIX / "librispeech/1272-128104-0000.flac"
        s = (await c.post(f"/voice/profiles/{profile}/samples", headers=h,
                          files={"file": (clip.name, clip.read_bytes())})).json()
        assert s["status"] == "accepted", s
    return {"token": t["access_token"], "h": h, "profile": profile}


def ws_url(api: str, token: str) -> str:
    return api.replace("http", "ws", 1) + f"/ws/audio?token={token}"


async def recv_json(ws, until: set[str], timeout: float = 120):
    """Next JSON event whose type is in `until`; binary audio frames are skipped."""
    while True:
        m = await asyncio.wait_for(ws.recv(), timeout)
        if isinstance(m, bytes):
            continue
        ev = json.loads(m)
        if ev["type"] in until:
            return ev
        if ev["type"] == "error":
            raise RuntimeError(ev)


async def stt_latency(api: str, user: dict, provider: str) -> dict:
    clips = json.loads((FIX / "librispeech/index.json").read_text())
    lat, refs, hyps, used = [], [], [], []
    async with websockets.connect(ws_url(api, user["token"]), max_size=None) as ws:
        await recv_json(ws, {"ready"})
        await ws.send(json.dumps({"type": "start", "language": "en", "stt": provider}))
        for c in clips:
            audio, sr = sf.read(FIX / "librispeech" / c["file"], dtype="float32")
            assert sr == 16000
            audio = np.concatenate([np.zeros(4800, np.float32), audio, np.zeros(19200, np.float32)])
            pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
            for i in range(0, len(pcm), 1024):  # 512-sample frames, sent faster than real time
                await ws.send(pcm[i:i + 1024])
            await ws.send(json.dumps({"type": "stop"}))  # flush; VAD may split a clip at pauses
            parts = []
            while (ev := await recv_json(ws, {"transcript.final", "stopped"}))["type"] != "stopped":
                lat.append(ev["finalize_ms"])
                parts.append(ev["text"])
                used.append(ev["provider"])
            refs.append(c["text"].lower())
            hyps.append(" ".join(parts).lower())
            if provider == "groq":
                await asyncio.sleep(4)  # stay under the free tier's 20 requests per minute
    norm = jiwer.Compose([jiwer.RemovePunctuation(), jiwer.ToLowerCase(), jiwer.RemoveMultipleSpaces(),
                          jiwer.Strip(), jiwer.ReduceToListOfListOfWords()])
    wer = jiwer.wer(refs, hyps, reference_transform=norm, hypothesis_transform=norm)
    return summary(lat) | {"wer": round(wer, 4), "measure": "end of speech -> final transcript",
                           "served_by": {p: used.count(p) for p in set(used)}}


async def agent_turns(api: str, user: dict, questions: list[str], profile: str | None = None,
                      engine: str | None = None) -> dict:
    ttft, total, first_audio, errors = [], [], [], []
    async with websockets.connect(ws_url(api, user["token"]), max_size=None) as ws:
        await recv_json(ws, {"ready"})
        await ws.send(json.dumps({"type": "start", "agent": True, "app_mode": "practice",
                                  "mode": "short", "profile_id": profile, "engine": engine,
                                  "owner_name": "Alex"}))
        await recv_json(ws, {"agent.ready"})
        for q in questions:
            # practice: the agent asks, the benchmark question is sent as the typed answer, and
            # the clock starts when the answer is handed in for coaching
            await ws.send(json.dumps({"type": "next_question"}))
            await recv_json(ws, {"practice.question"})
            await ws.send(json.dumps({"type": "ask", "text": q}))
            await recv_json(ws, {"practice.heard"})
            t0 = time.perf_counter()
            await ws.send(json.dumps({"type": "answer_done"}))
            got_token = got_audio = done = None
            try:
                while True:
                    m = await asyncio.wait_for(ws.recv(), 180)
                    if isinstance(m, bytes):
                        continue
                    ev = json.loads(m)
                    now = (time.perf_counter() - t0) * 1000
                    if ev["type"] == "answer.delta" and got_token is None:
                        got_token = now
                    elif ev["type"] == "audio.chunk" and got_audio is None:
                        got_audio = now
                    elif ev["type"] == "error":
                        errors.append(ev.get("message"))
                        break
                    elif ev["type"] == "answer.done":
                        total.append(now)
                        done = True
                        if not profile:
                            break
                    elif ev["type"] == "state" and ev["to"].lower() == "listening" and done:
                        break  # spoken answer finished
            except TimeoutError:
                errors.append("timeout")
            if got_token is not None:
                ttft.append(got_token)
            if got_audio is not None:
                first_audio.append(got_audio)
        await ws.send(json.dumps({"type": "stop"}))
    out = {"first_token": summary(ttft), "answer_done": summary(total), "errors": errors}
    if profile:
        out["first_audio"] = summary(first_audio)
    return out


async def concurrent_users(api: str, users: list[dict], per_user: int) -> dict:
    t0 = time.perf_counter()
    qs = [QUESTIONS[i::len(users)][:per_user] for i in range(len(users))]
    res = await asyncio.gather(*(agent_turns(api, u, q) for u, q in zip(users, qs, strict=True)),
                               return_exceptions=True)
    ttft, errors = [], []
    for r in res:
        if isinstance(r, Exception):
            errors.append(repr(r))
            continue
        errors += r["errors"]
    # recompute percentiles over all individual turns
    for r in res:
        if not isinstance(r, Exception) and r["first_token"]["n"]:
            ttft.append(r["first_token"])
    turns = sum(x["n"] for x in ttft)
    return {"users": len(users), "questions_per_user": per_user, "answered": turns,
            "errors": errors, "wall_s": round(time.perf_counter() - t0, 1),
            "first_token_p50_of_user_p50s_ms": pct([x["p50_ms"] for x in ttft], 50),
            "first_token_worst_user_p95_ms": max((x["p95_ms"] for x in ttft), default=None)}


async def parallel_search(c: httpx.AsyncClient, user: dict, n: int) -> dict:
    async def one(q):
        t = time.perf_counter()
        r = await c.get("/kb/search", headers=user["h"], params={"q": q, "k": 4})
        r.raise_for_status()
        return (time.perf_counter() - t) * 1000
    t0 = time.perf_counter()
    lat = await asyncio.gather(*(one(QUESTIONS[i % len(QUESTIONS)]) for i in range(n)))
    return summary(list(lat)) | {"concurrent": n, "wall_s": round(time.perf_counter() - t0, 2)}


async def main(api: str, n_users: int) -> None:
    # benchmark harness only: lift the per-IP registration limit for the accounts it creates
    r = redis.Redis.from_url(os.environ.get("VT_REDIS_URL", "redis://localhost:6379/0"))
    for k in r.scan_iter("rl:*"):
        r.delete(k)
    async with httpx.AsyncClient(base_url=api, timeout=300) as c:
        main_user = await make_user(c, "main", voice=True)
        for k in r.scan_iter("rl:*"):
            r.delete(k)
        res = {"created": datetime.now(UTC).isoformat(), "api": api,
               "hardware": {"platform": platform.platform(), "cpu_count": os.cpu_count(),
                            "gpu": os.environ.get("BENCH_GPU") or None}}
        print("STT…")
        res["stt"] = {p: await stt_latency(api, main_user, p) for p in ("groq", "local")}
        print("agent text…")
        res["agent_text"] = await agent_turns(api, main_user, QUESTIONS[:12])
        print("agent voice…")
        res["agent_voice_chatterbox"] = await agent_turns(api, main_user, QUESTIONS[12:17],
                                                          main_user["profile"], "chatterbox-turbo")
        print("search…")
        res["kb_search_parallel"] = await parallel_search(c, main_user, 20)
        print("load…")
        users = []
        for i in range(n_users):
            if i % 4 == 0:
                for k in r.scan_iter("rl:*"):
                    r.delete(k)
            users.append(await make_user(c, f"load{i}", voice=False))
        res["load"] = await concurrent_users(api, users, per_user=3)
        for u in [main_user, *users]:
            await c.delete("/privacy/account", headers=u["h"])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "results" / f"latency_{stamp}.json"
    # provider errors quote the account's organization id; keep it out of committed results
    text = re.sub(r"org_[A-Za-z0-9]+", "org_[redacted]", json.dumps(res, indent=1))
    res = json.loads(text)
    out.write_text(text)
    (ROOT / "results/LATENCY.md").write_text(render(res, out.name))
    print(json.dumps(res, indent=1))


def render(r: dict, fname: str) -> str:
    hw = r["hardware"]
    row = lambda name, s: f"| {name} | {s['n']} | {s['p50_ms']} | {s['p95_ms']} |"  # noqa: E731
    lines = [f"# Latency and load ({'GPU: ' + hw['gpu'] if hw['gpu'] else 'CPU only'}, "
             f"{hw['cpu_count']} vCPU)", "", f"Raw: `{fname}` · {r['created']}", "",
             "| Stage | n | p50 ms | p95 ms |", "|---|---|---|---|"]
    for p, s in r["stt"].items():
        lines.append(row(f"STT {p}: end of speech → final transcript (WER {s['wer']:.1%})", s))
    lines.append(row("Practice answer handed in → first LLM token", r["agent_text"]["first_token"]))
    lines.append(row("Practice answer handed in → full text answer", r["agent_text"]["answer_done"]))
    v = r["agent_voice_chatterbox"]
    lines.append(row("Practice answer handed in → first cloned-voice audio (Chatterbox, CPU)", v["first_audio"]))
    lines.append(row(f"KB search, {r['kb_search_parallel']['concurrent']} in parallel",
                     r["kb_search_parallel"]))
    ld = r["load"]
    lines += ["", f"Load: {ld['users']} users × {ld['questions_per_user']} questions at once: "
              f"{ld['answered']} answered, {len(ld['errors'])} errors, median user p50 first token "
              f"{ld['first_token_p50_of_user_p50s_ms']} ms, worst user p95 "
              f"{ld['first_token_worst_user_p95_ms']} ms, wall {ld['wall_s']} s.",
              "", "Errors: " + (", ".join(map(str, ld["errors"] + r["agent_text"]["errors"]
                                              + v["errors"])) or "none")]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--api", default="http://localhost:8000")
    a.add_argument("--users", type=int, default=8)
    args = a.parse_args()
    asyncio.run(main(args.api, args.users))
