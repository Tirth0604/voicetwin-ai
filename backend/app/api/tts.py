import io
import uuid

import soundfile as sf
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_user
from app.core.config import get_settings
from app.database.session import get_db
from app.models.entities import LatencyMeasurement, User
from app.security.audit import audit
from app.tts.providers.worker import TTSUnavailable, get_provider
from app.tts.streaming.text import normalize
from app.voice.cloning.service import load_profile, reference_for

router = APIRouter(prefix="/tts", tags=["tts"])


class SynthIn(BaseModel):
    profile_id: uuid.UUID
    text: str = Field(min_length=1, max_length=1000)
    engine: str | None = None
    language: str = "en"


@router.get("/engines")
async def engines() -> list[dict]:
    return [await get_provider(name).health() for name in get_settings().tts_workers]


def label_synthetic(wav: bytes) -> bytes:
    """Embed an AI-generated disclosure in the WAV INFO chunk of every exported file."""
    data, sr = sf.read(io.BytesIO(wav), dtype="float32")
    out = io.BytesIO()
    with sf.SoundFile(out, "w", sr, 1 if data.ndim == 1 else data.shape[1], format="WAV",
                      subtype="PCM_16") as f:
        f.comment = "AI-generated synthetic speech (VoiceTwin AI)"
        f.software = "VoiceTwin AI"
        f.write(data)
    return out.getvalue()


@router.post("/synthesize")
async def synthesize(body: SynthIn, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)) -> Response:
    p = await load_profile(db, user, body.profile_id)
    key, reference, ref = await reference_for(db, user, p)
    engine = body.engine or get_settings().default_tts_engine
    try:
        provider = get_provider(engine)
    except KeyError:
        raise HTTPException(400, f"Unknown engine {engine}") from None
    try:
        r = await provider.synthesize(key, normalize(body.text), body.language, reference)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except TTSUnavailable as e:
        raise HTTPException(503, str(e)) from None
    db.add(LatencyMeasurement(user_id=user.id, stage=f"tts_total:{engine}", ms=r.gen_ms,
                              warm=r.prepared_ms is None))
    audit(db, "tts.synthesize", user.id, str(p.id), {"engine": engine, "chars": len(body.text)})
    await db.commit()
    return Response(label_synthetic(r.wav), media_type="audio/wav", headers={
        "X-Engine": engine, "X-Gen-Ms": f"{r.gen_ms:.0f}", "X-RTF": f"{r.rtf:.3f}",
        "X-Audio-S": f"{r.audio_s:.3f}", "X-Synthetic": "true", "Cache-Control": "no-store",
        "X-Reference-Sample": str(ref.id), **({"X-Prepare-Ms": f"{r.prepared_ms:.0f}"}
                                              if r.prepared_ms is not None else {})})
