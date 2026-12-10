"""Builds the synth callable for a user's voice profile (used by the live agent)."""
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.entities import ConsentRecord, User, VoiceProfile, VoiceSample
from app.security.crypto import unwrap_data_key
from app.storage import encrypted as store
from app.tts.providers.base import Reference
from app.tts.providers.worker import get_provider
from app.voice.cloning import references


async def load_profile(db: AsyncSession, user: User, profile_id: uuid.UUID) -> VoiceProfile:
    p = await db.get(VoiceProfile, profile_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Not found")
    consent = await db.get(ConsentRecord, p.consent_id)
    if not p.is_active or consent is None or consent.revoked_at is not None:
        raise HTTPException(403, "Voice profile inactive or consent revoked")
    return p


async def synth_for_profile(db: AsyncSession, user: User, profile_id: uuid.UUID,
                            engine: str | None = None, language: str = "en"):
    p = await load_profile(db, user, profile_id)
    samples = (await db.scalars(select(VoiceSample).where(VoiceSample.profile_id == p.id))).all()
    ref = references.pick(list(samples))
    if ref is None:
        raise HTTPException(409, "Profile has no accepted reference sample yet")
    provider = get_provider(engine or get_settings().default_tts_engine)
    reference = Reference(store.get(unwrap_data_key(user.wrapped_data_key), ref.processed_key),
                          ref.transcript)
    key = references.voice_key(p.id, p.version, ref)

    async def synth(text: str) -> bytes:
        return (await provider.synthesize(key, text, language, reference)).wav
    return synth, p
