"""LLM token stream -> sentences -> normalized speech text -> TTS -> ordered audio chunks.
Synthesis runs concurrently with generation; a bounded queue applies backpressure so a long
answer can't pile up unbounded audio, and cancel() stops everything at once."""
import asyncio
import time
from collections.abc import Awaitable, Callable

from app.tts.streaming.text import SentenceSegmenter, normalize

Synth = Callable[[str], Awaitable[bytes]]


class SpeechPipeline:
    def __init__(self, synth: Synth, emit: Callable[[dict, bytes | None], Awaitable[None]],
                 max_pending: int = 3, pronunciations: dict | None = None):
        self.synth, self.emit = synth, emit
        self.q: asyncio.Queue[str | None] = asyncio.Queue(maxsize=max_pending)
        self.seg = SentenceSegmenter()
        self.pron = pronunciations
        self.worker = asyncio.create_task(self._run())
        self.first_audio_t: float | None = None
        self.spoken: list[str] = []
        self.max_seen_pending = 0

    async def feed(self, delta: str) -> None:
        for s in self.seg.feed(delta):
            await self._put(s)

    async def _put(self, sentence: str) -> None:
        await self.q.put(sentence)  # blocks when max_pending reached: backpressure
        self.max_seen_pending = max(self.max_seen_pending, self.q.qsize())

    async def finish(self) -> None:
        for s in self.seg.flush():
            await self._put(s)
        await self.q.put(None)
        await self.worker

    def cancel(self) -> None:
        self.worker.cancel()

    async def _run(self) -> None:
        idx = 0
        while (sentence := await self.q.get()) is not None:
            speech = normalize(sentence, self.pron)
            if not speech:
                continue
            t = time.perf_counter()
            try:
                wav = await self.synth(speech)
            except Exception:
                # keep emptying the queue, or feed() would block forever on a full one; the error
                # reaches the caller through finish()
                while await self.q.get() is not None:
                    pass
                raise
            if self.first_audio_t is None:
                self.first_audio_t = time.perf_counter()
            self.spoken.append(sentence)
            await self.emit({"type": "audio.chunk", "seq": idx, "text": sentence,
                             "speech_text": speech,
                             "synth_ms": round((time.perf_counter() - t) * 1000)}, wav)
            idx += 1
