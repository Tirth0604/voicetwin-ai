"""Real-time audio ingestion over WebSocket.

Client -> server: one JSON {"type":"start","language":"en","stt":"groq"|"local",
"vocabulary":"..."} then binary frames of 16 kHz mono PCM16 little-endian; JSON
{"type":"stop"} / {"type":"ping"}. Server -> client: JSON events (ready, level, speech_start,
speech_end, transcript.final, error, pong). Auth: access token in the `token` query param
(browsers can't set headers on WebSockets); use wss:// in production."""
import asyncio
import json
import time
import uuid

import jwt
import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.agents.style import load_style
from app.audio.vad.stream import StreamingSegmenter
from app.auth.security import decode_token
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.entities import ApiUsageRecord, Session, User
from app.orchestration.fsm import InvalidTransition
from app.orchestration.orchestrator import Orchestrator
from app.orchestration.practice import PracticeCoach
from app.sessions import registry
from app.stt import router as stt
from app.stt.providers.base import STTError

router = APIRouter()
MAX_FRAME_BYTES = 64_000


async def _auth(ws: WebSocket) -> User | None:
    token = ws.query_params.get("token", "")
    try:
        payload = decode_token(token, "access")
        async with SessionLocal() as db:
            user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.InvalidTokenError, ValueError, KeyError):
        return None
    if user is None or user.token_version != payload.get("ver"):
        return None
    return user


@router.websocket("/ws/audio")
async def audio_ws(ws: WebSocket):
    user = await _auth(ws)
    if user is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    seg = StreamingSegmenter()
    cfg = {"language": None, "stt": None, "vocabulary": None}
    session_id = ws.query_params.get("session_id") or str(uuid.uuid4())
    pending: set[asyncio.Task] = set()
    stats = {"speech_sent_s": 0.0, "received_s": 0.0}
    agent: dict = {"o": None}
    send_lock = asyncio.Lock()

    async def emit(ev: dict, wav: bytes | None) -> None:
        async with send_lock:  # JSON header and its binary audio must stay adjacent
            if wav is not None:
                ev = ev | {"bytes": len(wav)}
            try:
                await ws.send_json(ev)
                if wav is not None:
                    await ws.send_bytes(wav)
            except (WebSocketDisconnect, RuntimeError):
                pass  # client already gone (closed tab, emergency stop); nothing left to tell it

    async def send(ev: dict) -> None:
        await emit(ev, None)

    class Handle:
        async def emergency_stop(self):
            if agent["o"]:
                await agent["o"].pause()
            await emit({"type": "emergency_stop"}, None)
            await ws.close(code=4000)
    handle = Handle()
    registry.add(user.id, handle)

    async def start_agent(data: dict) -> None:
        from app.voice.cloning.service import synth_for_profile
        app_mode = data.get("app_mode", "practice")
        if app_mode not in ("practice", "meeting", "representative", "offline"):
            # "interview"/"studio" (speaking answers to whoever asks, undisclosed) were removed
            raise ValueError("unknown app_mode")
        synth, prof = None, None
        async with SessionLocal() as db:
            sess = Session(user_id=user.id, mode=app_mode,
                           ai_disclosed=app_mode in ("representative", "meeting"),
                           config={k: data.get(k) for k in ("mode", "profile_id", "engine")})
            if data.get("profile_id"):
                from app.core.config import get_settings
                st = get_settings()
                engine = data.get("engine") or (st.default_tts_engine if st.has_gpu
                                                else st.live_tts_engine_cpu)
                synth, prof = await synth_for_profile(db, user, uuid.UUID(data["profile_id"]),
                                                      engine)
                if app_mode == "representative":
                    from app.security.representative import assert_representative_allowed
                    await assert_representative_allowed(db, user, prof)
                sess.voice_profile_id = prof.id
            db.add(sess)
            await db.commit()
            style_src = await load_style(db, user.id, prof)
        common = dict(mode=data.get("mode", "standard"), synth=synth, session_id=sess.id,
                      owner_name=data.get("owner_name") or "the owner", style_src=style_src)
        if app_mode == "practice":
            o = PracticeCoach(user, emit, kind=str(data.get("practice_kind") or "interview"),
                              topic=str(data.get("practice_topic") or ""), **common)
        else:
            o = Orchestrator(user, emit, app_mode=app_mode, require_approval=app_mode == "meeting",
                             disclosed_ai=app_mode == "representative", **common)
        agent["o"] = o
        await o.start()
        await emit({"type": "agent.ready", "session_id": str(sess.id),
                    "speaks": synth is not None, "style": o.style}, None)
        if app_mode == "representative" and synth:
            await o.disclose()

    order = {"seq": 0, "last": None}

    async def finalize(audio: np.ndarray, t_end: float, seq: int, prev: asyncio.Task | None):
        try:
            # the chosen provider first, the others as fallback (e.g. Groq's 20 RPM free-tier limit)
            order = [cfg["stt"], *[p for p in get_settings().stt_order if p != cfg["stt"]]] \
                if cfg["stt"] else None
            tr = await stt.transcribe(audio, cfg["language"], cfg["vocabulary"], order)
        except STTError as e:
            tr, err = None, str(e)
        if prev is not None:  # transcribe in parallel, but deliver in utterance order
            await asyncio.wait([prev])
        if tr is None:
            await send({"type": "error", "where": "stt", "seq": seq, "message": err})
            return
        stats["speech_sent_s"] += tr.audio_s
        if agent["o"] and tr.text:
            asyncio.ensure_future(agent["o"].on_transcript(tr.text))
        if tr.cost_usd:
            async with SessionLocal() as db:
                db.add(ApiUsageRecord(user_id=user.id, kind="stt", provider=tr.provider,
                                      model_id=tr.model, audio_seconds=tr.audio_s,
                                      cost_usd=tr.cost_usd))
                await db.commit()
        await send({
            "type": "transcript.final", "seq": seq, "text": tr.text, "language": tr.language,
            "confidence": tr.confidence, "provider": tr.provider, "model": tr.model,
            "audio_s": round(tr.audio_s, 3), "stt_ms": round(tr.latency_ms),
            "finalize_ms": round((time.perf_counter() - t_end) * 1000),
            "cost_usd": tr.cost_usd,
            "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in tr.segments]})

    try:
        await send({"type": "ready", "session_id": session_id})
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                b = msg["bytes"]
                if len(b) > MAX_FRAME_BYTES or len(b) % 2:
                    await send({"type": "error", "message": "bad audio frame"})
                    continue
                pcm = np.frombuffer(b, dtype="<i2").astype(np.float32) / 32768
                stats["received_s"] += len(pcm) / 16000
                for ev in seg.feed(pcm):
                    if ev.kind == "level":
                        await send({"type": "level", "rms_db": round(ev.rms_db, 1),
                                            "speech_prob": round(ev.prob, 3)})
                    elif ev.kind == "speech_start":
                        await send({"type": "speech_start"})
                        if agent["o"]:
                            await agent["o"].on_speech_start()
                    elif ev.kind == "speech_end":
                        await send({"type": "speech_end",
                                            "audio_s": round(len(ev.audio) / 16000, 3)})
                        order["seq"] += 1
                        t = asyncio.create_task(finalize(ev.audio, time.perf_counter(),
                                                         order["seq"], order["last"]))
                        order["last"] = t
                        pending.add(t)
                        t.add_done_callback(pending.discard)
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            o = agent["o"]
            if kind == "start":
                cfg.update({k: data.get(k) for k in cfg})
                if data.get("agent"):
                    try:
                        await start_agent(data)
                    except Exception as e:  # noqa: BLE001 - report setup failures to client
                        detail = getattr(e, "detail", None) or str(e)
                        await emit({"type": "error", "where": "agent", "message": detail}, None)
            elif kind in ("next_question", "answer_done") and isinstance(o, PracticeCoach):
                try:
                    if kind == "next_question":  # an LLM call: don't hold up incoming audio
                        t = asyncio.create_task(o.next_question())
                        pending.add(t)
                        t.add_done_callback(pending.discard)
                    else:
                        await o.finish_answer()
                except InvalidTransition as e:
                    await send({"type": "error", "where": "agent", "message": str(e)})
            elif kind in ("ask", "pause", "resume", "takeover", "release", "stop_speaking",
                          "approve") and o:
                try:
                    if kind == "ask":  # typed question
                        await o.on_transcript(str(data.get("text", ""))[:2000], speaker="typed")
                    elif kind == "stop_speaking":
                        await o.interrupt("owner pressed stop")
                    elif kind == "approve":
                        await o.approve(str(data.get("draft_id")), data.get("text"))
                    else:
                        await getattr(o, kind)()
                except InvalidTransition as e:  # report it; one bad transition must not end the call
                    await send({"type": "error", "where": "agent", "message": str(e)})
            elif data.get("type") == "ping":
                await send({"type": "pong", "t": data.get("t")})
            elif data.get("type") == "stop":
                if pending:
                    await asyncio.gather(*pending)
                for ev in seg.flush():
                    order["seq"] += 1
                    await finalize(ev.audio, time.perf_counter(), order["seq"], None)
                await send({"type": "stopped", **{k: round(v, 3)
                                                         for k, v in stats.items()}})
    except WebSocketDisconnect:
        pass
    finally:
        registry.remove(user.id, handle)
        if agent["o"]:
            await agent["o"].interrupt("session closed")
        for t in pending:
            t.cancel()
