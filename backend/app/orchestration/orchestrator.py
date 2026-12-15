"""Per-session conversation orchestrator. Transport-agnostic: the WebSocket layer feeds it
VAD/transcript events and forwards what it emits."""
import asyncio
import difflib
import re
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable

from app.agents.prompts import build_messages
from app.agents.style import StyleSource
from app.database.session import SessionLocal
from app.llm import gateway
from app.llm.routing.router import route
from app.memory.summarize import SUMMARIZE_AFTER, summarize
from app.models.entities import Conversation, LatencyMeasurement, Message, User
from app.orchestration.fsm import FSM, S
from app.orchestration.question import detect
from app.rag.retrieval.hybrid import search
from app.tts.providers.worker import TTSUnavailable
from app.tts.streaming.pipeline import SpeechPipeline
from app.tts.streaming.text import SentenceSegmenter

Emit = Callable[[dict, bytes | None], Awaitable[None]]
SPEAK_MODES = {"representative", "practice"}
# modes where other people hear the voice: the AI disclosure is spoken before anything else,
# once per session, and there is no option to skip it
DISCLOSE_MODES = {"meeting", "representative"}


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip()


class EchoGuard:
    """Drops transcripts that are our own synthesized speech picked up by the microphone."""

    def __init__(self, window_s: float = 8.0, threshold: float = 0.6):
        self.recent: deque[tuple[float, str]] = deque(maxlen=20)
        self.window_s, self.threshold = window_s, threshold

    def spoke(self, text: str) -> None:
        self.recent.append((time.monotonic(), _norm(text)))

    def is_echo(self, text: str) -> bool:
        t, now = _norm(text), time.monotonic()
        if not t:
            return False
        recent = " ".join(s for ts, s in self.recent if now - ts <= self.window_s)
        if not recent:
            return False
        if t in recent:
            return True
        return difflib.SequenceMatcher(None, t, recent).find_longest_match().size >= \
            self.threshold * len(t)


class Orchestrator:
    def __init__(self, user: User, emit: Emit, *, mode: str = "standard",
                 app_mode: str = "practice", owner_name: str = "the owner",
                 synth: Callable[[str], Awaitable[bytes]] | None = None,
                 session_id: uuid.UUID | None = None, require_approval: bool = False,
                 disclosed_ai: bool = False, style_src: StyleSource | None = None):
        self.user, self.emit, self.mode, self.app_mode = user, emit, mode, app_mode
        self.owner_name, self.synth, self.session_id = owner_name, synth, session_id
        self.require_approval, self.disclosed_ai = require_approval, disclosed_ai
        self.fsm = FSM(on_change=self._changed)
        self.task: asyncio.Task | None = None
        self.pipeline: SpeechPipeline | None = None
        self.echo = EchoGuard()
        self.pending_fragment: tuple[float, str] | None = None
        self.answered: deque[tuple[float, str]] = deque(maxlen=50)
        self.history: list[dict] = []
        self.summary: str | None = None
        self.ai_enabled = True
        self.conversation_id: uuid.UUID | None = None
        self.drafts: dict[str, str] = {}
        self._transitions: list[asyncio.Task] = []
        self.style_src = style_src or StyleSource([])
        self.style, self.excerpts = self.style_src.build()
        self.disclosed = False
        self._disclosure_last_seq: int | None = None
        self.text_done = asyncio.Event()  # set once an answer's text is complete (speech may go on)

    def _changed(self, old: S, new: S, reason: str) -> None:
        self._transitions.append(asyncio.ensure_future(self.emit(
            {"type": "state", "from": old.value, "to": new.value, "reason": reason}, None)))

    async def start(self) -> None:
        async with SessionLocal() as db:
            c = Conversation(user_id=self.user.id, session_id=self.session_id,
                             title=f"{self.app_mode} session")
            db.add(c)
            await db.commit()
            self.conversation_id = c.id
        self.fsm.to(S.LISTENING, "session started")

    # ---- inputs from the audio layer ---------------------------------------------------
    async def on_speech_start(self) -> None:
        if self.fsm.state in (S.GENERATING, S.SPEAKING):
            await self.interrupt("participant started speaking")
        if self.fsm.state == S.LISTENING:
            self.fsm.to(S.TRANSCRIBING, "speech detected")

    async def on_transcript(self, text: str, speaker: str = "participant") -> dict:
        """Returns the decision taken (also emitted) so callers/tests can inspect it."""
        if self.fsm.state == S.PAUSED:
            return {"action": "ignored_paused"}
        if self.fsm.state in (S.CANCELLED, S.ERROR):
            self.fsm.to(S.LISTENING, "ready")
        if self.fsm.state == S.LISTENING:  # typed questions skip VAD but not the pipeline
            self.fsm.to(S.TRANSCRIBING, "transcript received")
        if self.echo.is_echo(text):
            return await self._decide("echo_ignored", text)
        now = time.monotonic()
        if self.pending_fragment and now - self.pending_fragment[0] < 4.0:
            text = f"{self.pending_fragment[1]} {text}"
        self.pending_fragment = None
        await self._store("participant", text, speaker_label=speaker)
        d = detect(text)
        if not d.complete:
            self.pending_fragment = (now, text)
            return await self._decide("waiting_for_rest", text, d)
        if not d.is_question:
            return await self._decide("not_a_question", text, d)
        key = _norm(text)
        if any(now - ts < 60 and difflib.SequenceMatcher(None, key, k).ratio() > 0.9
               for ts, k in self.answered):
            return await self._decide("duplicate_ignored", text, d)
        if not self.ai_enabled:
            return await self._decide("human_has_control", text, d)
        self.answered.append((now, key))
        # re-read the state: an earlier answer may have finished (or been paused) during the awaits
        if self.fsm.state in (S.GENERATING, S.SPEAKING):
            await self.interrupt("new question")
        if self.fsm.state == S.PAUSED:
            return {"action": "ignored_paused"}
        if self.fsm.state in (S.CANCELLED, S.ERROR):
            self.fsm.to(S.LISTENING, "ready")
        if self.fsm.state == S.LISTENING:
            self.fsm.to(S.TRANSCRIBING, "new question")
        self.fsm.to(S.QUESTION_READY, d.reason)
        await self._decide("answering", text, d)
        self.task = asyncio.create_task(self._answer(text, time.perf_counter()))
        return {"action": "answering", "question": text}

    async def _decide(self, action: str, text: str, d=None) -> dict:
        if action != "answering" and self.fsm.state == S.TRANSCRIBING:
            self.fsm.to(S.LISTENING, action)
        ev = {"type": "turn", "action": action, "text": text}
        if d:
            ev |= {"intent": d.intent, "follow_up": d.follow_up, "reason": d.reason}
        await self.emit(ev, None)
        return {"action": action, "question": text}

    def disclosure_text(self) -> str:
        return (f"Hi, this is an AI voice assistant speaking on behalf of {self.owner_name}, "
                f"using a synthetic version of their voice. {self.owner_name} can take over at "
                "any time and will confirm any commitments personally.")

    async def disclose(self) -> None:
        """Representative mode opens with the spoken and on-screen AI disclosure on joining."""
        self.fsm.to(S.TRANSCRIBING, "disclosure")
        self.fsm.to(S.QUESTION_READY, "disclosure")
        self.fsm.to(S.GENERATING, "disclosure")
        self.task = asyncio.create_task(self._speak_text(""))
        await self.task

    async def _open_pipeline(self) -> SpeechPipeline:
        """Every spoken turn goes through here. In meeting modes the disclosure is queued first,
        so its audio always reaches listeners before any answer audio. It counts as given only
        once its last chunk was sent; an interrupted disclosure is repeated next time."""
        self.pipeline = SpeechPipeline(self.synth, self._on_audio)
        if self.app_mode in DISCLOSE_MODES and not self.disclosed:
            text = self.disclosure_text()
            seg = SentenceSegmenter()
            n = len(seg.feed(text + " ")) + len(seg.flush())
            self._disclosure_last_seq = n - 1
            await self.emit({"type": "disclosure", "text": text}, None)
            await self.pipeline.feed(text + " ")
        return self.pipeline

    # ---- controls -------------------------------------------------------------------
    async def interrupt(self, reason: str) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - already reported
                pass
        if self.pipeline:
            self.pipeline.cancel()
            self.pipeline = None
        self._disclosure_last_seq = None  # a cut-off disclosure doesn't count
        await self.emit({"type": "playback.stop", "reason": reason}, None)
        if self.fsm.state in (S.GENERATING, S.SPEAKING, S.QUESTION_READY):
            self.fsm.to(S.CANCELLED, reason)
            self.fsm.to(S.LISTENING, "ready")

    async def pause(self) -> None:
        await self.interrupt("paused")
        if self.fsm.state != S.PAUSED:
            if self.fsm.state not in (S.LISTENING, S.IDLE, S.CANCELLED, S.TRANSCRIBING):
                self.fsm.to(S.LISTENING, "pausing")
            self.fsm.to(S.PAUSED, "owner paused")

    async def resume(self) -> None:
        if self.fsm.state == S.PAUSED:
            self.fsm.to(S.LISTENING, "owner resumed")

    async def takeover(self) -> None:
        """Human takeover: stop AI speech immediately; keep transcribing, never auto-answer."""
        self.ai_enabled = False
        await self.interrupt("human takeover")
        await self.emit({"type": "takeover", "ai_enabled": False}, None)

    async def release(self) -> None:
        self.ai_enabled = True
        await self.emit({"type": "takeover", "ai_enabled": True}, None)

    async def approve(self, draft_id: str, edited_text: str | None = None) -> None:
        text = edited_text or self.drafts.pop(draft_id, None)
        if text is None or not self.synth or self.fsm.state == S.PAUSED:
            return
        if self.fsm.state == S.SPEAKING:  # a previous approved answer: the new one replaces it
            await self.interrupt("new approved answer")
        elif self.task and not self.task.done():  # the drafting turn is still wrapping up
            await self.task
        if self.fsm.state != S.LISTENING:
            self.fsm.to(S.LISTENING, "ready")
        self.fsm.to(S.TRANSCRIBING, "owner approved draft")
        self.fsm.to(S.QUESTION_READY, "owner approved")
        self.fsm.to(S.GENERATING, "approved draft")
        self.task = asyncio.create_task(self._speak_text(text))

    # ---- answering ------------------------------------------------------------------
    async def _answer(self, question: str, t0: float, note: str | None = None) -> None:
        try:
            self.fsm.to(S.GENERATING, "answering")
            rt = route(question, self.mode)
            async with SessionLocal() as db:
                hits = await search(db, self.user.id, question, k=4)
            t_ret = time.perf_counter()
            msgs = build_messages(self.owner_name, self.mode, question, hits, self.history,
                                  self.summary, self.style, disclosed_ai=self.disclosed_ai,
                                  excerpts=self.excerpts)
            if note:
                msgs[-1]["content"] += f"\n\n{note}"
            speak = self.synth is not None and self.app_mode in SPEAK_MODES and \
                not self.require_approval
            if speak:
                await self._open_pipeline()
            parts, done, t_first = [], None, None
            async for ev in gateway.generate(self.user, msgs, question, self.mode,
                                             session_id=self.session_id,
                                             use_cache=not hits and not rt.personal and not note):
                if isinstance(ev, gateway.Done):
                    done = ev
                    continue
                if t_first is None:
                    t_first = time.perf_counter()
                parts.append(ev)
                await self.emit({"type": "answer.delta", "delta": ev}, None)
                if self.pipeline:
                    await self.pipeline.feed(ev)
            answer = "".join(parts).strip()
            sources = [{"title": h.title, "heading": h.heading, "chunk_id": str(h.chunk_id)}
                       for h in hits]
            await self.emit({"type": "answer.done", "text": answer, "sources": sources,
                             "model": done.model if done else None,
                             "usage": done.usage if done else None,
                             "cost_usd": done.cost_usd if done else 0,
                             "cache": done.cache if done else None,
                             "retrieval_ms": round((t_ret - t0) * 1000),
                             "llm_ttft_ms": round((t_first - t0) * 1000) if t_first else None,
                             "speak": speak}, None)
            self.text_done.set()
            self.history += [{"role": "user", "content": question},
                             {"role": "assistant", "content": answer}]
            await self._store("assistant", answer, sources=sources)
            if self.require_approval:
                draft_id = uuid.uuid4().hex[:8]
                self.drafts[draft_id] = answer
                await self.emit({"type": "approval.required", "draft_id": draft_id,
                                 "text": answer}, None)
            if self.pipeline:
                await self.pipeline.finish()
                if self.pipeline and self.pipeline.first_audio_t:
                    await self._latency("question_to_first_audio",
                                        (self.pipeline.first_audio_t - t0) * 1000)
                self.pipeline = None
            if t_first:
                await self._latency("question_to_first_token", (t_first - t0) * 1000)
            if self.fsm.state in (S.GENERATING, S.SPEAKING):
                self.fsm.to(S.LISTENING, "answer complete")
            if len(self.history) >= SUMMARIZE_AFTER * 2:
                self.summary = await summarize(self.user, self.summary, self.history[:-6])
                self.history = self.history[-6:]
        except asyncio.CancelledError:
            raise
        except (gateway.BudgetExceeded, gateway.RateLimited, gateway.LLMError) as e:
            await self.emit({"type": "error", "where": "llm", "message": str(e)}, None)
            self._recover(e)
        except TTSUnavailable as e:  # the text answer was already delivered
            await self.emit({"type": "error", "where": "voice", "message": str(e)}, None)
            self._recover(e)

    def _recover(self, e: Exception) -> None:
        if self.pipeline:
            self.pipeline.cancel()
            self.pipeline = None
        self.fsm.to(S.ERROR, type(e).__name__)
        self.fsm.to(S.LISTENING, "recovered")

    async def _speak_text(self, text: str) -> None:
        await self._open_pipeline()
        try:
            await self.pipeline.feed(text + " ")
            await self.pipeline.finish()
        except TTSUnavailable as e:
            await self.emit({"type": "error", "where": "voice", "message": str(e)}, None)
            self._recover(e)
            return
        self.pipeline = None
        if self.fsm.state in (S.GENERATING, S.SPEAKING):
            self.fsm.to(S.LISTENING, "spoken")

    async def _on_audio(self, meta: dict, wav: bytes | None) -> None:
        if self.fsm.state == S.GENERATING:
            self.fsm.to(S.SPEAKING, "first audio")
        self.echo.spoke(meta["text"])
        await self.emit(meta, wav)
        if self._disclosure_last_seq is not None and meta.get("seq", -1) >= \
                self._disclosure_last_seq:
            self.disclosed, self._disclosure_last_seq = True, None

    async def _store(self, role: str, text: str, speaker_label: str | None = None,
                     sources: list | None = None) -> None:
        if not self.conversation_id:
            return
        async with SessionLocal() as db:
            db.add(Message(user_id=self.user.id, conversation_id=self.conversation_id,
                           role=role, speaker_label=speaker_label, display_text=text,
                           is_question=detect(text).is_question if role != "assistant"
                           else None, sources=sources))
            await db.commit()

    async def _latency(self, stage: str, ms: float) -> None:
        async with SessionLocal() as db:
            db.add(LatencyMeasurement(user_id=self.user.id, session_id=self.session_id,
                                      stage=stage, ms=ms))
            await db.commit()
