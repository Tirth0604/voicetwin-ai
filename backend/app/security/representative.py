"""Mode 4 (disclosed AI representative) gate: verified owner voice + explicit consent."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ConsentKind, ConsentRecord, User, VoiceProfile


async def assert_representative_allowed(db: AsyncSession, user: User, p: VoiceProfile) -> None:
    if not p.owner_verified:
        raise HTTPException(403, "Representative mode needs a verified owner voice profile")
    ok = await db.scalar(select(ConsentRecord.id).where(
        ConsentRecord.user_id == user.id, ConsentRecord.kind == ConsentKind.representative_mode,
        ConsentRecord.revoked_at.is_(None)))
    if not ok:
        raise HTTPException(403, "Representative mode needs its own explicit authorization")
