"""Practice mode. The agent plays an interviewer or a meeting participant: it asks a question
(the browser reads it in a different, generic voice), listens to the owner's spoken answer,
then speaks a model answer in the owner's cloned voice and style and shows feedback.
Only the owner hears any of it; this mode never answers other people's questions."""
import asyncio
import json
import re
import time

from app.agents.prompts import context_block
from app.database.session import SessionLocal
from app.llm import gateway
from app.llm.routing.router import Route
from app.orchestration.fsm import S
from app.orchestration.orchestrator import Orchestrator
from app.rag.retrieval.hybrid import search

ROLES = {"interview": "a friendly but probing job interviewer for {topic}",
         "meeting": "a colleague in a work meeting about {topic}"}
DEFAULT_TOPIC = {"interview": "a software engineering role", "meeting": "the owner's current project"}
QUESTION_ROUTE = Route("simple", True, "low", 120)
FEEDBACK_ROUTE = Route("complex", True, "low", 450)


def parse_feedback(text: str) -> dict:
    """The model is asked for JSON; tolerate code fences or prose around it."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        d = {}
    if not isinstance(d, dict) or not d:
        return {"score": None, "strengths": [], "improvements": [], "summary": text.strip()}
    score = d.get("score")
    return {"score": max(1, min(10, int(score))) if isinstance(score, int | float) else None,
            "strengths": [str(x) for x in d.get("strengths") or []][:3],
            "improvements": [str(x) for x in d.get("improvements") or []][:3],
            "summary": str(d.get("summary") or "")}


class PracticeCoach(Orchestrator):
    def __init__(self, *a, kind: str = "interview", topic: str = "", **kw):
        kw["app_mode"] = "practice"
        super().__init__(*a, **kw)
        self.kind = kind if kind in ROLES else "interview"
        self.topic = (topic or "").strip()[:200] or DEFAULT_TOPIC[self.kind]
        self.current: str | None = None
        self.asked: list[str] = []
        self.heard: list[str] = []

    # ---- the agent asks ------------------------------------------------------------
    async def next_question(self) -> None:
        await self.interrupt("next question")
        self.heard = []
        async with SessionLocal() as db:
            hits = await search(db, self.user.id, f"{self.topic} experience projects skills", k=3)
        avoid = "; ".join(self.asked[-8:]) or "none yet"
        msgs = [{"role": "system", "content":
                 f"You are {ROLES[self.kind].format(topic=self.topic)}, talking to "
                 f"{self.owner_name}. Ask exactly ONE natural spoken question, under 30 words, "
                 "with no preamble and no answer. Mix general questions with ones about the "
                 "owner's background in the CONTEXT. Don't repeat earlier questions."},
                {"role": "user", "content": f"{context_block(hits)}\n\nEarlier questions: {avoid}"}]
        try:
            q = await self._complete(msgs, "practice question", QUESTION_ROUTE)
        except (gateway.BudgetExceeded, gateway.RateLimited, gateway.LLMError) as e:
            await self.emit({"type": "error", "where": "llm", "message": str(e)}, None)
            return
        q = q.strip().strip('"').split("\n")[0].strip()
        self.current = q
        self.asked.append(q)
        self.echo.spoke(q)  # the browser reads it aloud; don't transcribe it as the owner's answer
        await self._store("participant", q, speaker_label=f"practice_{self.kind}")
        await self.emit({"type": "practice.question", "text": q, "n": len(self.asked),
                         "kind": self.kind}, None)

    # ---- the owner answers -----------------------------------------------------------
    async def on_speech_start(self) -> None:
        if self.fsm.state in (S.GENERATING, S.SPEAKING):  # owner talks over the model answer
            await self.interrupt("owner started speaking")

    async def on_transcript(self, text: str, speaker: str = "owner") -> dict:
        if self.fsm.state == S.PAUSED:
            return {"action": "ignored_paused"}
        if self.echo.is_echo(text):
            return await self._decide("echo_ignored", text)
        if not self.current:
            return await self._decide("no_question_yet", text)
        self.heard.append(text)
        await self._store("owner", text, speaker_label=speaker)
        await self.emit({"type": "practice.heard", "text": " ".join(self.heard)}, None)
        return {"action": "heard", "text": text}

    async def finish_answer(self) -> None:
        if not self.current:
            return
        if self.fsm.state in (S.GENERATING, S.SPEAKING):
            return  # already coaching this answer
        if self.fsm.state in (S.CANCELLED, S.ERROR):
            self.fsm.to(S.LISTENING, "ready")
        q, attempt, t0 = self.current, " ".join(self.heard).strip(), time.perf_counter()
        if attempt:  # their own words are the best style sample there is
            self.style_src.texts.append(attempt)
            self.style, self.excerpts = self.style_src.build()
        self.fsm.to(S.TRANSCRIBING, "answer finished")
        self.fsm.to(S.QUESTION_READY, "answer finished")
        self.task = asyncio.create_task(self._coach(q, attempt, t0))

    async def _coach(self, q: str, attempt: str, t0: float) -> None:
        note = (f'My own first try at this answer was: "{attempt}". Keep my true points and my '
                "way of saying things, fix what was weak, and add nothing that isn't in the "
                "CONTEXT.") if attempt else None
        self.text_done.clear()
        # the spoken model answer goes first; feedback is generated while it is being spoken,
        # so the two LLM calls never compete for the time to first audio
        ans = asyncio.create_task(self._answer(q, t0, note=note))
        text = asyncio.ensure_future(self.text_done.wait())
        try:
            await asyncio.wait([ans, text], return_when=asyncio.FIRST_COMPLETED)
            await self._feedback(q, attempt)
            await ans
        finally:
            ans.cancel()
            text.cancel()

    async def _feedback(self, q: str, attempt: str) -> None:
        async with SessionLocal() as db:
            hits = await search(db, self.user.id, q, k=4)
        msgs = [{"role": "system", "content":
                 f"You are a supportive speaking coach for {self.owner_name}, who is practicing "
                 f"{'interviews' if self.kind == 'interview' else 'speaking up in meetings'}. "
                 "Judge the answer for relevance, structure, clarity and confidence. Check any "
                 "personal claims against the CONTEXT and flag ones it doesn't support. Reply "
                 'with JSON only: {"score": 1-10, "strengths": [max 2 short strings], '
                 '"improvements": [max 3 short, concrete strings], "summary": one sentence}.'},
                {"role": "user", "content": f"{context_block(hits)}\n\nQUESTION: {q}\n\n"
                 f"ANSWER (speech transcript): {attempt or '(no answer given)'}"}]
        try:
            text = await self._complete(msgs, f"feedback {q}", FEEDBACK_ROUTE)
        except (gateway.BudgetExceeded, gateway.RateLimited, gateway.LLMError) as e:
            await self.emit({"type": "error", "where": "feedback", "message": str(e)}, None)
            return
        await self.emit({"type": "practice.feedback", "question": q, "answer": attempt}
                        | parse_feedback(text), None)

    async def _complete(self, msgs: list[dict], key: str, rt: Route) -> str:
        out = ""
        async for ev in gateway.generate(self.user, msgs, key, "practice",
                                         session_id=self.session_id, use_cache=False,
                                         route_override=rt):
            if isinstance(ev, gateway.Done):
                return ev.text
            out += ev
        return out
