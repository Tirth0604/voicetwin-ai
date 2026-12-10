"""Real-time STT: real audio streamed through the WebSocket in 32 ms PCM16 frames, real
Whisper inference. Groq tests run only when GROQ_API_KEY is set."""
import os

import jiwer
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.audio.vad.stream import StreamingSegmenter
from tests.audio_fixtures import SR, libri

NORM = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(), jiwer.RemoveMultipleSpaces(),
                      jiwer.Strip(), jiwer.ReduceToListOfListOfWords()])


def _stream_audio(clips, gap_s=1.2):
    gap = np.zeros(int(gap_s * SR), np.float32)
    return np.concatenate([gap] + [x for c in clips for x in (c, gap)])


def _pcm16(a):
    return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()


def test_segmenter_finds_each_utterance_and_skips_silence():
    clips = [a for a, _ in libri()[374][:3]]
    seg = StreamingSegmenter()
    audio = _stream_audio(clips)
    ends = [e for i in range(0, len(audio), 512) for e in seg.feed(audio[i:i + 512])
            if e.kind == "speech_end"] + seg.flush()
    # natural pauses inside a clip may split it, but never merge across the 1.2 s gaps
    assert len(ends) >= 3
    sent = sum(len(e.audio) for e in ends) / SR
    assert sent < sum(len(c) for c in clips) / SR * 1.05  # silence gaps never sent
    assert sent > 0.7 * sum(len(c) for c in clips) / SR


def test_silence_only_sends_nothing():
    seg = StreamingSegmenter()
    noise = (np.random.default_rng(0).standard_normal(SR * 5) * 0.003).astype(np.float32)
    evs = [e for i in range(0, len(noise), 512) for e in seg.feed(noise[i:i + 512])]
    assert not [e for e in evs + seg.flush() if e.kind == "speech_end"]


def _run_ws(client, token, audio, stt):
    events = []
    with client.websocket_connect(f"/ws/audio?token={token}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "start", "language": "en", "stt": stt})
        for i in range(0, len(audio), 512):
            ws.send_bytes(_pcm16(audio[i:i + 512]))
        ws.send_json({"type": "stop"})
        while True:
            e = ws.receive_json()
            events.append(e)
            if e["type"] == "stopped":
                return events


@pytest.fixture
def sync_client():
    from app.core.redis import get_redis
    from app.main import app
    get_redis.cache_clear()
    with TestClient(app) as c:
        r = c.post("/auth/register", json={"email": "ws@example.com",
                                           "password": "correct horse battery"})
        assert r.status_code == 201
        tok = c.post("/auth/login", json={"email": "ws@example.com",
                                          "password": "correct horse battery"}).json()
        yield c, tok["access_token"]
    get_redis.cache_clear()


def test_ws_rejects_missing_token(sync_client):
    from starlette.websockets import WebSocketDisconnect
    c, _ = sync_client
    with pytest.raises(WebSocketDisconnect) as e, c.websocket_connect("/ws/audio?token=bad") as ws:
        ws.receive_json()
    assert e.value.code == 4401


@pytest.mark.parametrize("stt", ["local", pytest.param("groq", marks=pytest.mark.skipif(
    not os.environ.get("GROQ_API_KEY"), reason="GROQ_API_KEY not set"))])
def test_ws_streaming_transcription(sync_client, stt):
    c, token = sync_client
    clips = libri()[6930][:2]
    events = _run_ws(c, token, _stream_audio([a for a, _ in clips]), stt)
    finals = [e for e in events if e["type"] == "transcript.final"]
    assert finals and all(e["provider"] == stt for e in finals)
    assert [e["seq"] for e in finals] == sorted(e["seq"] for e in finals)  # delivered in order
    hyp = " ".join(e["text"] for e in finals)
    ref = " ".join(t for _, t in clips)
    wer = jiwer.wer(ref, hyp, reference_transform=NORM, hypothesis_transform=NORM)
    assert wer < 0.15, (wer, hyp)
    assert any(e["type"] == "level" for e in events)
    stopped = events[-1]
    assert stopped["speech_sent_s"] < stopped["received_s"] - 2  # gaps (3.6 s) never sent
    if stt == "groq":
        assert all(e["cost_usd"] > 0 for e in finals)
