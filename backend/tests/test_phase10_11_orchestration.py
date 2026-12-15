"""Orchestration with the real Groq LLM and real hybrid retrieval. Speech synthesis here is a
timing stub (silence with a delay) so control logic (interruptions, ordering, backpressure)
is deterministic; real TTS voices are covered in test_phase5 and the e2e benchmark."""
import asyncio
import io
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from sqlalchemy import select

from app.database.session import SessionLocal
from app.models.entities import Message, User
from app.orchestration.fsm import FSM, InvalidTransition, S
from app.orchestration.orchestrator import Orchestrator
from app.orchestration.question import detect
from app.tts.providers.worker import TTSUnavailable
from app.tts.streaming.pipeline import SpeechPipeline
from app.tts.streaming.text import SentenceSegmenter, normalize
from tests.conftest import make_user

ROOT = Path(__file__).resolve().parents[2]
needs_groq = pytest.mark.skipif(not os.environ.get("GROQ_API_KEY"), reason="GROQ_API_KEY unset")


# ---------- pure logic -------------------------------------------------------------------
def test_fsm_happy_path_and_invalid_transition():
    f = FSM()
    for s in (S.LISTENING, S.TRANSCRIBING, S.QUESTION_READY, S.GENERATING, S.SPEAKING,
              S.LISTENING, S.PAUSED, S.LISTENING):
        f.to(s)
    with pytest.raises(InvalidTransition):
        f.to(S.SPEAKING)  # can't start speaking without a question and generation


def test_question_detection_f1():
    data = json.loads((ROOT / "benchmarks/datasets/question_labels.json").read_text())
    pred = [(detect(q).is_question, label) for q, label in data]
    tp = sum(p and y for p, y in pred)
    fp = sum(p and not y for p, y in pred)
    fn = sum(y and not p for p, y in pred)
    f1 = 2 * tp / (2 * tp + fp + fn)
    assert f1 >= 0.9, f1


def test_incomplete_turn_detection():
    data = json.loads((ROOT / "benchmarks/datasets/incomplete_labels.json").read_text())
    acc = sum(detect(q).complete == label for q, label in data) / len(data)
    assert acc >= 0.9, acc


def test_detection_is_fast():
    t = time.perf_counter()
    for _ in range(1000):
        detect("So how would you design a rate limiter for a public API")
    assert (time.perf_counter() - t) < 0.15  # 1000 calls well under the 150 ms budget


def test_sentence_segmentation_streaming():
    seg = SentenceSegmenter()
    text = ("Sure. I built a retrieval system, e.g. for clinical notes, that reached 0.86 recall. "
            "It used BM25 and dense vectors! Then I measured latency.")
    out = []
    for i in range(0, len(text), 3):  # token-sized deltas
        out += seg.feed(text[i:i + 3])
    out += seg.flush()
    assert out == ["Sure. I built a retrieval system, e.g. for clinical notes, that reached 0.86 "
                   "recall.", "It used BM25 and dense vectors!", "Then I measured latency."]


def test_normalization_for_speech():
    n = normalize("**Cut** p95 latency by 38% to 120ms on 2025-03-14 using the API, $1,200.")
    assert "38 percent" not in n and "thirty-eight percent" in n
    assert "one hundred and twenty milliseconds" in n and "March fourteenth, 2025" not in n
    assert "A P I" in n and "*" not in n and "one thousand, two hundred dollars" in n
    assert normalize("Use PostgreSQL with pgvector") == "Use Postgres Q L with P G vector"


async def _silence_synth(delay=0.2):
    async def synth(text: str) -> bytes:
        await asyncio.sleep(delay)
        buf = io.BytesIO()
        sf.write(buf, np.zeros(2400, np.float32), 24000, format="WAV")
        return buf.getvalue()
    return synth


async def test_pipeline_backpressure_and_order():
    events = []

    async def emit(meta, wav):
        events.append(meta)
    p = SpeechPipeline(await _silence_synth(0.05), emit, max_pending=2)
    for i in range(8):
        await p.feed(f"This is sentence number {i} for testing. ")
    await p.finish()
    assert [e["seq"] for e in events] == list(range(8))
    assert p.max_seen_pending <= 2


async def _broken_synth(text: str) -> bytes:
    raise TTSUnavailable("zipvoice unreachable")


async def test_voice_engine_down_does_not_hang_the_answer():
    async def emit(meta, wav): ...
    p = SpeechPipeline(_broken_synth, emit, max_pending=2)
    with pytest.raises(TTSUnavailable):
        async with asyncio.timeout(5):
            for i in range(8):
                await p.feed(f"This is sentence number {i} for testing. ")
            await p.finish()


# ---------- orchestrator with real LLM + RAG ------------------------------------------
@pytest.fixture
async def orch(client, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    t = await make_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    for name, cat in (("resume.md", "resume"), ("projects.md", "project")):
        await client.post("/kb/documents", headers=h, data={"category": cat},
                          files={"file": (name, (ROOT / "benchmarks/fixtures/kb" / name)
                                          .read_bytes())})
    async with SessionLocal() as db:
        user = (await db.scalars(select(User))).one()
    events: list[tuple[float, dict, bytes | None]] = []

    async def emit(ev, wav):
        events.append((time.perf_counter(), ev, wav))
    o = Orchestrator(user, emit, mode="standard", app_mode="practice",
                     owner_name="Alex Rivera", synth=await _silence_synth())
    await o.start()
    yield o, events
    get_settings.cache_clear()


def _types(events):
    return [e["type"] for _, e, _ in events]


async def _wait(o):
    if o.task:
        await o.task


@needs_groq
async def test_grounded_personal_answer_with_sources(orch):
    o, events = orch
    r = await o.on_transcript("Where did you do your machine learning internship?")
    assert r["action"] == "answering"
    await _wait(o)
    done = next(e for _, e, _ in events if e["type"] == "answer.done")
    assert "Saarthi" in done["text"] and done["sources"]
    assert "*" not in done["text"] and "#" not in done["text"]  # speakable, no Markdown
    assert o.fsm.state == S.LISTENING
    states = [e["to"] for _, e, _ in events if e["type"] == "state"]
    assert states[-4:] == ["QUESTION_READY", "GENERATING", "SPEAKING", "LISTENING"]
    async with SessionLocal() as db:
        roles = [m.role for m in (await db.scalars(select(Message)
                                                   .order_by(Message.created_at))).all()]
    assert roles == ["participant", "assistant"]


@needs_groq
async def test_unknown_personal_fact_is_not_invented(orch):
    o, events = orch
    await o.on_transcript("What was your salary at your last job?")
    await _wait(o)
    done = next(e for _, e, _ in events if e["type"] == "answer.done")
    assert "not sure" in done["text"].lower() or "don't" in done["text"].lower()
    assert not any(ch.isdigit() for ch in done["text"].replace("2027", "").replace("2025", "")
                   .replace("2024", "")), done["text"]


@needs_groq
async def test_first_sentence_synthesis_starts_before_llm_finishes(orch):
    o, events = orch
    o.mode = "detailed"
    await o.on_transcript("Explain how you built MedInsight AI and what you measured.")
    await _wait(o)
    t_done = next(t for t, e, _ in events if e["type"] == "answer.done")
    chunks = [t for t, e, _ in events if e["type"] == "audio.chunk"]
    deltas = [t for t, e, _ in events if e["type"] == "answer.delta"]
    assert len(chunks) >= 3 and deltas
    # the first sentence was queued while tokens were still arriving
    assert o.task.done() and min(chunks) - 0.2 < t_done


async def test_voice_failure_is_reported_and_session_recovers(orch):
    o, events = orch
    o.synth = _broken_synth
    for a in (S.TRANSCRIBING, S.QUESTION_READY, S.GENERATING):
        o.fsm.to(a, "test")
    await o._speak_text("A sentence that can not be spoken.")
    assert o.fsm.state == S.LISTENING and o.pipeline is None
    assert any(e["type"] == "error" and e["where"] == "voice" for _, e, _ in events)


async def test_statement_filler_duplicate_and_incomplete(orch):
    o, _ = orch
    assert (await o.on_transcript("Thanks for joining us today."))["action"] == "not_a_question"
    assert (await o.on_transcript("Okay"))["action"] == "not_a_question"
    r = await o.on_transcript("Can you tell me about the")
    assert r["action"] == "waiting_for_rest"
    o.ai_enabled = False  # don't call the LLM in this test
    r = await o.on_transcript("project you are most proud of?")
    assert r["action"] == "human_has_control"
    assert r["question"] == "Can you tell me about the project you are most proud of?"


@needs_groq
async def test_duplicate_question_not_answered_twice(orch):
    o, _ = orch
    await o.on_transcript("What is your CGPA?")
    await _wait(o)
    assert (await o.on_transcript("what is your CGPA"))["action"] == "duplicate_ignored"


@needs_groq
async def test_own_voice_echo_is_ignored(orch):
    o, events = orch
    await o.on_transcript("Where are you based?")
    await _wait(o)
    spoken = next(e for _, e, _ in events if e["type"] == "audio.chunk")["text"]
    assert (await o.on_transcript(spoken))["action"] == "echo_ignored"


@needs_groq
async def test_interruption_stops_playback(orch):
    o, events = orch
    o.synth = await _silence_synth(1.0)  # slow speech so we can barge in mid-answer
    o.mode = "detailed"
    await o.on_transcript("Tell me about all of your projects.")
    for _ in range(100):
        if o.fsm.state == S.SPEAKING:
            break
        await asyncio.sleep(0.05)
    assert o.fsm.state == S.SPEAKING
    t = time.perf_counter()
    await o.on_speech_start()
    assert time.perf_counter() - t < 0.2
    assert o.task.cancelled() and "playback.stop" in _types(events)
    assert o.fsm.state == S.TRANSCRIBING
    n = len([1 for _, e, _ in events if e["type"] == "audio.chunk"])
    await asyncio.sleep(1.5)
    assert len([1 for _, e, _ in events if e["type"] == "audio.chunk"]) == n  # nothing more


async def test_pause_and_takeover(orch):
    o, _ = orch
    await o.pause()
    assert o.fsm.state == S.PAUSED
    assert (await o.on_transcript("What is Docker?"))["action"] == "ignored_paused"
    await o.resume()
    await o.takeover()
    assert (await o.on_transcript("What is Docker?"))["action"] == "human_has_control"


@needs_groq
async def test_meeting_copilot_requires_approval(orch):
    o, events = orch
    o.app_mode, o.require_approval = "meeting", True
    await o.on_transcript("What database did you use at CampusConnect?")
    await _wait(o)
    assert "audio.chunk" not in _types(events)  # nothing spoken without approval
    draft = next(e for _, e, _ in events if e["type"] == "approval.required")
    o.app_mode = "studio"
    await o.approve(draft["draft_id"])
    await o.task
    assert "audio.chunk" in _types(events)


@needs_groq
async def test_question_arriving_as_previous_answer_finishes(orch):
    """Found by the load benchmark: a typed question sent right after answer.done hit
    LISTENING -> QUESTION_READY because the earlier answer finished during on_transcript's awaits,
    and the exception closed the WebSocket."""
    o, events = orch
    o.fsm.to(S.TRANSCRIBING, "t")
    o.fsm.to(S.QUESTION_READY, "t")
    o.fsm.to(S.GENERATING, "simulated in-flight answer")
    real_store = o._store

    async def store_then_finish(*a, **kw):
        await real_store(*a, **kw)
        if o.fsm.state == S.GENERATING:
            o.fsm.to(S.LISTENING, "previous answer complete")  # what _answer does concurrently
    o._store = store_then_finish
    r = await o.on_transcript("What database did you use at CampusConnect?")
    assert r["action"] == "answering"
    await _wait(o)
    assert "answer.done" in _types(events)
