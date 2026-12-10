from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, benchmarks, health, history, kb, llm, privacy, tts, voice
from app.core.config import get_settings
from app.websocket import audio as ws_audio

app = FastAPI(title="VoiceTwin AI", version="0.1.0")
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
