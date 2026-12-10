"""Shared HTTP surface for TTS engine workers. Each engine runs in its own process/venv (their
torch/transformers pins conflict). Reference audio arrives per request from the backend, is
kept in memory only, and the cached speaker conditioning is keyed by voice_id + version."""
import base64
import hmac
import io
import os
import tempfile
import threading
import time
from collections import OrderedDict

import numpy as np
import soundfile as sf
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field


class PrepareIn(BaseModel):
    voice_id: str = Field(max_length=100)
    ref_audio_b64: str
    ref_text: str | None = None


class SynthIn(BaseModel):
    voice_id: str = Field(max_length=100)
    text: str = Field(min_length=1, max_length=2000)
    language: str = "en"


class Engine:
    name = "base"
    model_id = ""
    languages: set[str] = set()
    sample_rate = 24000

    def load(self) -> None: ...
    def prepare(self, wav_path: str, ref_text: str | None): ...
    def synthesize(self, cond, text: str, language: str) -> np.ndarray: ...


def build_app(engine: Engine, max_voices: int = 8) -> FastAPI:
    app = FastAPI(title=f"VoiceTwin TTS worker: {engine.name}")
    token = os.environ.get("VT_WORKER_TOKEN", "")
    lock = threading.Lock()  # one synthesis at a time per process: models aren't thread-safe
    cache: OrderedDict[str, object] = OrderedDict()
    state = {"loaded": False, "load_s": None, "device": os.environ.get("VT_DEVICE", "cpu")}

    def auth(x_worker_token: str | None):
        if not token or not hmac.compare_digest(token, x_worker_token or ""):
            raise HTTPException(401, "bad worker token")

    @app.on_event("startup")
    def _load():
        t = time.perf_counter()
        engine.load()
        state.update(loaded=True, load_s=round(time.perf_counter() - t, 2))

    @app.get("/health")
    def health():
        return {"engine": engine.name, "model": engine.model_id, "sample_rate": engine.sample_rate,
                "languages": sorted(engine.languages), "cached_voices": len(cache), **state}

    @app.post("/prepare")
    def prepare(body: PrepareIn, x_worker_token: str | None = Header(None)):
        auth(x_worker_token)
        t = time.perf_counter()
        with tempfile.NamedTemporaryFile(suffix=".wav") as f:
            f.write(base64.b64decode(body.ref_audio_b64))
            f.flush()
            with lock:
                cond = engine.prepare(f.name, body.ref_text)
        cache[body.voice_id] = cond
        cache.move_to_end(body.voice_id)
        while len(cache) > max_voices:
            cache.popitem(last=False)
        return {"voice_id": body.voice_id, "prepare_ms": round((time.perf_counter() - t) * 1000)}

    @app.delete("/voices/{voice_id}")
    def forget(voice_id: str, x_worker_token: str | None = Header(None)):
        auth(x_worker_token)
        cache.pop(voice_id, None)
        return {"ok": True}

    @app.post("/synthesize")
    def synthesize(body: SynthIn, x_worker_token: str | None = Header(None)):
        auth(x_worker_token)
        if body.language not in engine.languages:
            raise HTTPException(422, f"{engine.name} does not support language {body.language}")
        cond = cache.get(body.voice_id)
        if cond is None:
            raise HTTPException(409, "voice not prepared")
        t = time.perf_counter()
        with lock:
            audio = engine.synthesize(cond, body.text, body.language)
        gen_ms = (time.perf_counter() - t) * 1000
        buf = io.BytesIO()
        sf.write(buf, np.asarray(audio, dtype=np.float32), engine.sample_rate, format="WAV",
                 subtype="PCM_16")
        dur = len(audio) / engine.sample_rate
        return Response(buf.getvalue(), media_type="audio/wav", headers={
            "X-Gen-Ms": f"{gen_ms:.0f}", "X-Audio-S": f"{dur:.3f}",
            "X-RTF": f"{gen_ms / 1000 / max(dur, 1e-6):.3f}", "X-Engine": engine.name})

    return app
