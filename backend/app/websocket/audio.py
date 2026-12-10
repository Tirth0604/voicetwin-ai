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

from app.audio.vad.stream import StreamingSegmenter
from app.auth.security import decode_token
from app.database.session import SessionLocal
from app.models.entities import ApiUsageRecord, User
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

    order = {"seq": 0, "last": None}

    async def finalize(audio: np.ndarray, t_end: float, seq: int, prev: asyncio.Task | None):
        try:
            tr = await stt.transcribe(audio, cfg["language"], cfg["vocabulary"],
                                      [cfg["stt"]] if cfg["stt"] else None)
        except STTError as e:
            tr, err = None, str(e)
        if prev is not None:  # transcribe in parallel, but deliver in utterance order
            await asyncio.wait([prev])
        if tr is None:
            await ws.send_json({"type": "error", "where": "stt", "seq": seq, "message": err})
            return
        stats["speech_sent_s"] += tr.audio_s
        if tr.cost_usd:
            async with SessionLocal() as db:
                db.add(ApiUsageRecord(user_id=user.id, kind="stt", provider=tr.provider,
                                      model_id=tr.model, audio_seconds=tr.audio_s,
                                      cost_usd=tr.cost_usd))
                await db.commit()
        await ws.send_json({
            "type": "transcript.final", "seq": seq, "text": tr.text, "language": tr.language,
            "confidence": tr.confidence, "provider": tr.provider, "model": tr.model,
            "audio_s": round(tr.audio_s, 3), "stt_ms": round(tr.latency_ms),
            "finalize_ms": round((time.perf_counter() - t_end) * 1000),
            "cost_usd": tr.cost_usd,
            "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in tr.segments]})

    try:
        await ws.send_json({"type": "ready", "session_id": session_id})
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                b = msg["bytes"]
                if len(b) > MAX_FRAME_BYTES or len(b) % 2:
                    await ws.send_json({"type": "error", "message": "bad audio frame"})
                    continue
                pcm = np.frombuffer(b, dtype="<i2").astype(np.float32) / 32768
                stats["received_s"] += len(pcm) / 16000
                for ev in seg.feed(pcm):
                    if ev.kind == "level":
                        await ws.send_json({"type": "level", "rms_db": round(ev.rms_db, 1),
                                            "speech_prob": round(ev.prob, 3)})
                    elif ev.kind == "speech_start":
                        await ws.send_json({"type": "speech_start"})
                    elif ev.kind == "speech_end":
                        await ws.send_json({"type": "speech_end",
                                            "audio_s": round(len(ev.audio) / 16000, 3)})
                        order["seq"] += 1
                        t = asyncio.create_task(finalize(ev.audio, time.perf_counter(),
                                                         order["seq"], order["last"]))
                        order["last"] = t
                        pending.add(t)
                        t.add_done_callback(pending.discard)
                continue
            data = json.loads(msg.get("text") or "{}")
            if data.get("type") == "start":
                cfg.update({k: data.get(k) for k in cfg})
            elif data.get("type") == "ping":
                await ws.send_json({"type": "pong", "t": data.get("t")})
            elif data.get("type") == "stop":
                if pending:
                    await asyncio.gather(*pending)
                for ev in seg.flush():
                    order["seq"] += 1
                    await finalize(ev.audio, time.perf_counter(), order["seq"], None)
                await ws.send_json({"type": "stopped", **{k: round(v, 3)
                                                         for k, v in stats.items()}})
    except WebSocketDisconnect:
        pass
    finally:
        for t in pending:
            t.cancel()
