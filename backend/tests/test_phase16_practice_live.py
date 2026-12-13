"""Practice mode, the mandatory meeting disclosure and style matching. The LLM is a scripted
stand-in (no API key in CI); speech recognition in the WebSocket test is real local Whisper."""
import asyncio
import io
import re
import time
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents.style import StyleSource, style_from
from app.database.session import SessionLocal
from app.llm import gateway
from app.models.entities import Message, User
from app.orchestration.fsm import S
from app.orchestration.orchestrator import Orchestrator
from app.orchestration.practice import PracticeCoach, parse_feedback
from tests.audio_fixtures import SR, needs_espeak, speech
from tests.conftest import make_user

QUESTION = "Tell me about a project you are proud of?"
MODEL_ANSWER = ("So, basically, I built a voice agent that answers in my own voice. "
                "I measured latency on every stage and cut it a lot.")
FEEDBACK = ('{"score": 7, "strengths": ["Concrete project"], '
            '"improvements": ["Lead with the result", "Give a number"], "summary": "Solid start."}')
OWNER_SPEECH = ["So basically I'm the kind of person who likes building things end to end, "
                "you know, like I don't stop at the prototype.",
                "So I'd say the voice project was basically my favourite, I mean it was hard "
                "but I learned a ton.",
                "Yeah so I'm pretty comfortable with Python and I've shipped a couple of APIs."]


def fake_llm(calls: list):
    async def generate(user, messages, question, mode="standard", session_id=None,
                       use_cache=True, route_override=None):
        calls.append(messages)
        system = messages[0]["content"]
        text = QUESTION if "Ask exactly ONE" in system else FEEDBACK if "speaking coach" in system \
            else MODEL_ANSWER
        for w in re.findall(r"\S+\s*", text):
            await asyncio.sleep(0.005)
            yield w
        yield gateway.Done(text, "fake", {}, {}, 0.0, 1.0, 2.0)
    return generate


async def silence_synth(text: str) -> bytes:
    await asyncio.sleep(0.02)
    buf = io.BytesIO()
    sf.write(buf, np.zeros(2400, np.float32), 24000, format="WAV")
    return buf.getvalue()


@pytest.fixture
async def user(client):
    await make_user(client)
    async with SessionLocal() as db:
        return (await db.scalars(select(User))).one()


@pytest.fixture
def llm(monkeypatch):
    calls: list = []
    monkeypatch.setattr(gateway, "generate", fake_llm(calls))
    return calls


def recorder():
    events: list[tuple[dict, bytes | None]] = []

    async def emit(ev, wav):
        events.append((ev, wav))
    return events, emit


# ---------- style ------------------------------------------------------------------------
def test_style_profile_from_owner_speech():
    style, excerpts = style_from(OWNER_SPEECH, {"summary": {"rhythm.words_per_minute": 152.4}},
                                 {"tone": "warm"})
    assert "'basically'" in style["fillers"] and "'so'" in style["fillers"]
    assert style["contractions"].startswith("uses")
    assert "'so'" in style["openers"]
    assert style["pace"] == "speaks at about 152 words per minute"
    assert style["tone"] == "warm"
    assert excerpts[0].startswith("Yeah so")  # newest first
    assert style_from(["Too short to learn from."]) == ({}, [])


# ---------- practice mode ----------------------------------------------------------------
async def test_practice_round_trip(user, llm):
    events, emit = recorder()
    o = PracticeCoach(user, emit, kind="interview", topic="ML engineer", owner_name="Tirth",
                      synth=silence_synth, style_src=StyleSource(OWNER_SPEECH[:2]))
    await o.start()
    await o.next_question()
    q = next(e for e, _ in events if e["type"] == "practice.question")
    assert q["text"] == QUESTION and q["n"] == 1
    assert "ML engineer" in llm[0][0]["content"]

    # the browser reads the question aloud; the mic hearing it again must not count as an answer
    assert (await o.on_transcript(QUESTION))["action"] == "echo_ignored"
    attempt = "Yeah so I built a voice agent, basically it talks in my voice."
    assert (await o.on_transcript(attempt))["action"] == "heard"
    t0 = time.perf_counter()
    await o.finish_answer()
    await o.task

    types = [e["type"] for e, _ in events]
    fb = next(e for e, _ in events if e["type"] == "practice.feedback")
    assert fb["score"] == 7 and fb["improvements"] == ["Lead with the result", "Give a number"]
    assert fb["answer"] == attempt
    done = next(e for e, _ in events if e["type"] == "answer.done")
    assert done["text"] == MODEL_ANSWER and done["speak"] is True
    chunks = [(e, w) for e, w in events if e["type"] == "audio.chunk"]
    assert len(chunks) == 2 and all(w[:4] == b"RIFF" for _, w in chunks)
    assert "disclosure" not in types  # only the owner hears practice audio
    assert time.perf_counter() - t0 < 2  # scripted LLM: this is pipeline overhead only
    assert o.fsm.state == S.LISTENING

    model_prompt = next(m for m in llm if "Ask exactly" not in m[0]["content"]
                        and "coach" not in m[0]["content"])
    assert "first person" in model_prompt[0]["content"]
    assert "Verbatim excerpts" in model_prompt[0]["content"]
    assert attempt in model_prompt[-1]["content"]  # model answer builds on their own attempt
    assert attempt in o.excerpts[0]  # their newest answer now shapes the style
    async with SessionLocal() as db:
        roles = [m.role for m in (await db.scalars(select(Message)
                                                   .order_by(Message.created_at))).all()]
    assert roles == ["participant", "owner", "assistant"]


async def test_practice_ignores_speech_before_a_question_and_barge_in(user, llm):
    events, emit = recorder()
    o = PracticeCoach(user, emit, owner_name="Tirth", synth=silence_synth)
    await o.start()
    assert (await o.on_transcript("hello there"))["action"] == "no_question_yet"
    await o.next_question()
    await o.finish_answer()  # no answer given: still coached
    await asyncio.sleep(0.05)
    await o.on_speech_start()  # owner talks over the model answer: it stops at once
    assert any(e["type"] == "playback.stop" for e, _ in events)
    assert o.fsm.state == S.LISTENING


def test_feedback_parsing_tolerates_prose():
    assert parse_feedback(f"Here you go:\n```json\n{FEEDBACK}\n```")["score"] == 7
    assert parse_feedback("Nice answer overall.") == {
        "score": None, "strengths": [], "improvements": [], "summary": "Nice answer overall."}


# ---------- meeting disclosure -----------------------------------------------------------
async def test_meeting_speech_always_starts_with_disclosure(user, llm):
    events, emit = recorder()
    o = Orchestrator(user, emit, app_mode="meeting", owner_name="Tirth", synth=silence_synth,
                     require_approval=True)
    await o.start()
    await o.on_transcript("What is the status of the voice project?")
    await o.task
    draft = next(e for e, _ in events if e["type"] == "approval.required")
    assert not any(e["type"] == "audio.chunk" for e, _ in events)  # nothing spoken unapproved

    await o.approve(draft["draft_id"])
    await o.task
    spoken = [e["text"] for e, _ in events if e["type"] == "audio.chunk"]
    disclosure = next(e["text"] for e, _ in events if e["type"] == "disclosure")
    assert "AI voice assistant" in disclosure and "Tirth" in disclosure
    assert " ".join(spoken).startswith(disclosure.split(".")[0])
    assert o.disclosed

    n = len(events)
    await o.on_transcript("And when will it ship?")
    await o.task
    draft = [e for e, _ in events[n:] if e["type"] == "approval.required"][0]
    await o.approve(draft["draft_id"])
    await o.task
    assert not any(e["type"] == "disclosure" for e, _ in events[n:])  # once per meeting


async def test_approving_the_moment_a_draft_arrives(user, llm):
    events, emit = recorder()
    o = Orchestrator(user, emit, app_mode="meeting", owner_name="Tirth", synth=silence_synth,
                     require_approval=True)
    await o.start()
    await o.on_transcript("What is the status of the voice project?")
    while not any(e["type"] == "approval.required" for e, _ in events):
        await asyncio.sleep(0.001)
    draft = next(e for e, _ in events if e["type"] == "approval.required")
    await o.approve(draft["draft_id"])  # the drafting turn hasn't finished yet
    await o.task
    assert any(e["type"] == "audio.chunk" for e, _ in events)
    assert o.fsm.state == S.LISTENING


async def test_interrupted_disclosure_is_repeated(user, llm):
    async def slow(text):
        await asyncio.sleep(0.3)
        return await silence_synth(text)
    events, emit = recorder()
    o = Orchestrator(user, emit, app_mode="representative", owner_name="Tirth", synth=slow,
                     disclosed_ai=True)
    await o.start()
    task = asyncio.create_task(o.disclose())
    await asyncio.sleep(0.1)
    await o.interrupt("cut off")
    await asyncio.gather(task, return_exceptions=True)
    assert not o.disclosed
    await o.on_transcript("Can you share the timeline?")
    await o.task
    types = [e["type"] for e, _ in events]
    assert types.count("disclosure") == 2
    last = len(types) - 1 - types[::-1].index("disclosure")
    assert "audio.chunk" in types[last:] and o.disclosed


# ---------- end to end over the WebSocket: real STT -> LLM -> voice ------------------------
@needs_espeak
def test_ws_practice_end_to_end(monkeypatch, llm):
    import app.voice.cloning.service as cloning
    from app.core.redis import get_redis
    from app.main import app

    async def fake_profile(db, user, pid, engine):
        return silence_synth, SimpleNamespace(id=None, analysis=None, style_preferences=None)
    monkeypatch.setattr(cloning, "synth_for_profile", fake_profile)
    get_redis.cache_clear()
    answer = "I built a voice agent that answers questions in my own voice."
    audio = speech(answer)
    pcm = (np.clip(np.concatenate([audio, np.zeros(SR, np.float32)]), -1, 1) * 32767) \
        .astype("<i2").tobytes()
    with TestClient(app) as c:
        c.post("/auth/register", json={"email": "p@example.com", "password": "correct horse 1"})
        tok = c.post("/auth/login", json={"email": "p@example.com",
                                          "password": "correct horse 1"}).json()["access_token"]
        with c.websocket_connect(f"/ws/audio?token={tok}") as ws:
            ws.receive_json()
            ws.send_json({"type": "start", "agent": True, "app_mode": "practice", "stt": "local",
                          "language": "en", "profile_id": "00000000-0000-0000-0000-000000000000",
                          "practice_kind": "meeting", "practice_topic": "the Q3 roadmap",
                          "owner_name": "Tirth"})

            def next_event():
                e = ws.receive_json()
                if "bytes" in e:
                    assert ws.receive_bytes()[:4] == b"RIFF"
                assert e["type"] != "error", e
                return e

            def until(kind):
                seen = [next_event()]
                while seen[-1]["type"] != kind:
                    seen.append(next_event())
                return seen
            ready = until("agent.ready")[-1]
            assert ready["speaks"] is True
            ws.send_json({"type": "next_question"})
            assert until("practice.question")[-1]["text"] == QUESTION
            for i in range(0, len(pcm), 1024):  # 32 ms frames, like the browser worklet
                ws.send_bytes(pcm[i:i + 1024])
            heard = until("practice.heard")[-1]["text"].lower()
            assert "voice agent" in heard and "own voice" in heard
            ws.send_json({"type": "answer_done"})
            types: set[str] = set()
            while not {"answer.done", "practice.feedback", "audio.chunk"} <= types:
                types.add(next_event()["type"])
            ws.send_json({"type": "stop"})
    get_redis.cache_clear()
    assert "the Q3 roadmap" in llm[0][0]["content"]
