import asyncio
import contextlib
import logging

import numpy as np
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, benchmarks, health, history, kb, llm, privacy, tts, voice
from app.core.config import get_settings
from app.websocket import audio as ws_audio

log = logging.getLogger(__name__)


def _warm_up() -> None:
    """Load the audio models and compile the analysis code before anyone records: on a slow PC
    that first run takes over a minute, which looks like a frozen page."""
    from app.audio.preprocessing import pipeline
    from app.rag.embeddings import embed_query
    from app.stt.providers.local import LocalWhisperSTT
    from app.voice.analysis_service import analyze_sample
    t = np.arange(4 * pipeline.SR) / pipeline.SR
    audio = (0.1 * np.sin(2 * np.pi * 150 * t)).astype(np.float32)
    for step in (lambda: pipeline.process(audio), lambda: pipeline.fingerprint(audio),
                 lambda: analyze_sample(audio, None), lambda: LocalWhisperSTT().text(audio, "en"),
                 lambda: embed_query("hello")):
        try:
            step()
        except Exception:  # only a head start: the real request reports its own error
            log.warning("model warm-up step failed", exc_info=True)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(asyncio.to_thread(_warm_up)) \
        if get_settings().env != "test" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="VoiceTwin AI", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Engine", "X-Gen-Ms", "X-RTF", "X-Audio-S", "X-Synthetic"])
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(voice.router)
app.include_router(tts.router)
app.include_router(llm.router)
app.include_router(kb.router)
app.include_router(privacy.router)
app.include_router(benchmarks.router)
app.include_router(history.router)
app.include_router(ws_audio.router)
