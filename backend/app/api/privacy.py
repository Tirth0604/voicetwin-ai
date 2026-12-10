"""Privacy controls: global emergency stop, full data export, full account deletion,
retention settings."""
import io
import json
import zipfile

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_user
from app.database.session import get_db
from app.models import entities as E
from app.security.audit import audit
from app.security.crypto import unwrap_data_key
from app.sessions import registry
from app.storage import encrypted as store

router = APIRouter(tags=["privacy"])


@router.post("/emergency-stop")
async def emergency_stop(user: E.User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)) -> dict:
    """Stops recording, inference and playback in every live session of this user."""
    handles = registry.of(user.id)
    for h in handles:
        try:
            await h.emergency_stop()
        except Exception:  # noqa: BLE001 - keep stopping the others
            pass
    audit(db, "emergency_stop", user.id, detail={"sessions": len(handles)})
    await db.commit()
    return {"stopped_sessions": len(handles)}


def _row(o) -> dict:
    out = {}
    for c in o.__table__.columns:
        v = getattr(o, c.key if hasattr(o, c.key) else c.name, None)
        if isinstance(v, bytes):
            continue  # encrypted blobs/keys are not useful outside this system
        out[c.name] = v if isinstance(v, (int, float, str, bool, list, dict, type(None))) \
            else str(v)
    return out


@router.get("/privacy/export")
async def export(user: E.User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    dk = unwrap_data_key(user.wrapped_data_key)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for model in (E.ConsentRecord, E.VoiceProfile, E.VoiceSample, E.Session,
                      E.Conversation, E.Message, E.KnowledgeDocument, E.ApiUsageRecord,
                      E.VoiceEvaluation, E.AuditLog):
            rows = (await db.scalars(select(model).where(model.user_id == user.id))).all()
            z.writestr(f"{model.__tablename__}.json", json.dumps([_row(r) for r in rows],
                                                                 indent=1, default=str))
        for s in (await db.scalars(select(E.VoiceSample).where(
                E.VoiceSample.user_id == user.id))).all():
            z.writestr(f"audio/{s.id}_original.bin", store.get(dk, s.original_key))
            if s.processed_key:
                z.writestr(f"audio/{s.id}_processed.wav", store.get(dk, s.processed_key))
        z.writestr("account.json", json.dumps({"id": str(user.id), "email": user.email,
                                                "created_at": str(user.created_at)}))
    audit(db, "privacy.export", user.id)
    await db.commit()
    return Response(buf.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": "attachment; filename=voicetwin-export.zip",
        "Cache-Control": "no-store"})


@router.delete("/privacy/account", status_code=204)
async def delete_account(user: E.User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)) -> None:
    """Erases the user, every row that references them (FK cascade) and all stored files.
    The audit trail keeps only an anonymous 'account deleted' entry."""
    for h in registry.of(user.id):
        await h.emergency_stop()
    uid = user.id
    await db.execute(delete(E.User).where(E.User.id == uid))
    db.add(E.AuditLog(user_id=None, action="privacy.account_deleted"))
    await db.commit()
    store.delete_user(uid)


class RetentionIn(BaseModel):
    retention_days: int | None = Field(None, ge=1, le=3650)


@router.put("/privacy/retention")
async def set_retention(body: RetentionIn, user: E.User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> dict:
    user.retention_days = body.retention_days
    db.add(user)
    audit(db, "privacy.retention", user.id, detail=body.model_dump())
    await db.commit()
    return body.model_dump()
