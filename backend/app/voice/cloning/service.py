"""Builds the synth callable for a user's voice profile (used by the live agent)."""
import uuid

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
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


async def reference_for(db: AsyncSession, user: User,
                        p: VoiceProfile) -> tuple[str, Reference, VoiceSample]:
    """(voice key, reference clip, the sample it came from) for a profile's cloned voice."""
    samples = (await db.scalars(select(VoiceSample).where(VoiceSample.profile_id == p.id))).all()
    ref = references.pick(list(samples))
    if ref is None:
        raise HTTPException(409, "Profile has no accepted reference sample yet")
    wav = store.get(unwrap_data_key(user.wrapped_data_key), ref.processed_key)
    reference = await run_in_threadpool(references.build, wav)
    if not reference.text:
        raise HTTPException(409, "No clear words in the best recording; record another take")
    return references.voice_key(p.id, p.version, ref), reference, ref


async def synth_for_profile(db: AsyncSession, user: User, profile_id: uuid.UUID,
                            engine: str | None = None, language: str = "en"):
    p = await load_profile(db, user, profile_id)
    key, reference, _ = await reference_for(db, user, p)
    provider = get_provider(engine or get_settings().default_tts_engine)

    async def synth(text: str) -> bytes:
        return (await provider.synthesize(key, text, language, reference)).wav
    return synth, p
