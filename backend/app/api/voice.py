import hashlib
import uuid

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audio import io as audio_io
from app.audio.preprocessing import pipeline
from app.auth.deps import current_user
from app.database.session import get_db
from app.models.entities import ConsentKind, ConsentRecord, User, VoiceProfile, VoiceSample
from app.schemas.voice import ConsentIn, ConsentOut, ProfileIn, ProfileOut, SampleOut
from app.security.audit import audit
from app.security.crypto import unwrap_data_key
from app.storage import encrypted as store
from app.voice.enrollment.scripts import CONSENT_STATEMENT_V1, LEVELS, SCRIPTS

router = APIRouter(prefix="/voice", tags=["voice"])
MAX_UPLOAD = 50 * 1024 * 1024
STATEMENTS = {("voice_enrollment", "v1"): CONSENT_STATEMENT_V1}


@router.get("/scripts")
async def scripts(language: str | None = None) -> dict:
    items = [s for s in SCRIPTS if language is None or s["language"] == language]
    return {"scripts": items, "levels": LEVELS}


@router.get("/consent/statement")
async def consent_statement() -> dict:
    return {"kind": "voice_enrollment", "version": "v1", "text": CONSENT_STATEMENT_V1}


@router.post("/consent", response_model=ConsentOut, status_code=201)
async def give_consent(body: ConsentIn, req: Request, user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)) -> ConsentOut:
    text = STATEMENTS.get((body.kind.value, body.statement_version))
    if text is None:
        raise HTTPException(400, "Unknown consent statement")
    if not body.accepted:
        raise HTTPException(400, "Consent must be explicitly accepted")
    rec = ConsentRecord(user_id=user.id, kind=body.kind, statement_version=body.statement_version,
                        statement_text=text, subject_name=body.subject_name,
                        ip_address=req.client.host if req.client else None)
    db.add(rec)
    await db.flush()
    audit(db, "consent.granted", user.id, str(rec.id), {"kind": body.kind.value})
    await db.commit()
    await db.refresh(rec)
    return ConsentOut.model_validate(rec, from_attributes=True)


@router.post("/consent/{consent_id}/revoke", status_code=204)
async def revoke_consent(consent_id: uuid.UUID, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)) -> None:
    from sqlalchemy import func, update
    rec = await _owned(db, ConsentRecord, consent_id, user)
    rec.revoked_at = func.now()
    # revoking consent deactivates every profile built on it
    await db.execute(update(VoiceProfile).where(VoiceProfile.consent_id == rec.id)
                     .values(is_active=False))
    audit(db, "consent.revoked", user.id, str(rec.id))
    await db.commit()


async def _owned(db: AsyncSession, model, obj_id: uuid.UUID, user: User):
    obj = await db.get(model, obj_id)
    if obj is None or obj.user_id != user.id:  # same 404 for missing and foreign: no enumeration
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return obj


async def _profile_out(db: AsyncSession, p: VoiceProfile) -> ProfileOut:
    durs = (await db.scalars(select(VoiceSample.quality).where(
        VoiceSample.profile_id == p.id, VoiceSample.status == "accepted"))).all()
    speech = sum((q or {}).get("speech_s", 0) for q in durs)
    level = None
    for name, lv in LEVELS.items():
        if speech >= lv["min_s"]:
            level = name
    out = ProfileOut.model_validate(p, from_attributes=True)
    out.accepted_speech_s, out.enrollment_level = round(speech, 1), level
    return out


@router.post("/profiles", response_model=ProfileOut, status_code=201)
async def create_profile(body: ProfileIn, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)) -> ProfileOut:
    consent = await db.get(ConsentRecord, body.consent_id)
    if (consent is None or consent.user_id != user.id or consent.revoked_at is not None
            or consent.kind not in (ConsentKind.voice_enrollment, ConsentKind.third_party_voice)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "A valid voice consent record is required")
    version = 1 + len((await db.scalars(select(VoiceProfile.id).where(
        VoiceProfile.user_id == user.id, VoiceProfile.name == body.name))).all())
    p = VoiceProfile(user_id=user.id, consent_id=consent.id, name=body.name, version=version)
    db.add(p)
    await db.flush()
    audit(db, "voice_profile.created", user.id, str(p.id))
    await db.commit()
    await db.refresh(p)
    return await _profile_out(db, p)


@router.get("/profiles", response_model=list[ProfileOut])
async def list_profiles(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ps = (await db.scalars(select(VoiceProfile).where(VoiceProfile.user_id == user.id)
                           .order_by(VoiceProfile.created_at))).all()
    return [await _profile_out(db, p) for p in ps]


@router.get("/profiles/{profile_id}", response_model=ProfileOut)
async def get_profile(profile_id: uuid.UUID, user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)) -> ProfileOut:
    return await _profile_out(db, await _owned(db, VoiceProfile, profile_id, user))


@router.delete("/profiles/{profile_id}", status_code=204)
async def delete_profile(profile_id: uuid.UUID, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)) -> None:
    p = await _owned(db, VoiceProfile, profile_id, user)
    keys = (await db.execute(select(VoiceSample.original_key, VoiceSample.processed_key)
                             .where(VoiceSample.profile_id == p.id))).all()
    await db.delete(p)
    audit(db, "voice_profile.deleted", user.id, str(profile_id))
    await db.commit()
    for k in [k for row in keys for k in row if k]:
        store.delete(k)


@router.post("/profiles/{profile_id}/samples", response_model=SampleOut, status_code=201)
async def upload_sample(profile_id: uuid.UUID, file: UploadFile = File(...),
                        script_id: str | None = Form(None), language: str | None = Form(None),
                        transcript: str | None = Form(None), held_out: bool = Form(False),
                        user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> SampleOut:
    p = await _owned(db, VoiceProfile, profile_id, user)
    if not p.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Profile is inactive (consent revoked)")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File larger than 50 MB")
    sha = hashlib.sha256(data).hexdigest()
    if await db.scalar(select(VoiceSample.id).where(VoiceSample.profile_id == p.id,
                                                    VoiceSample.content_sha256 == sha)):
        raise HTTPException(409, "This exact recording was already uploaded")
    try:
        audio = await run_in_threadpool(audio_io.decode, data, pipeline.SR)
    except audio_io.AudioDecodeError as e:
        raise HTTPException(415, str(e)) from None
    proc = await run_in_threadpool(pipeline.process, audio)
    fp = await run_in_threadpool(pipeline.fingerprint, audio)
    rows = (await db.execute(select(VoiceSample.quality).where(
        VoiceSample.profile_id == p.id))).scalars().all()
    reasons = list(proc.report.reasons)
    for q in rows:
        if q and "fingerprint" in q and pipeline.is_near_duplicate(
                fp, proc.report.duration_s, np.array(q["fingerprint"]), q["duration_s"]):
            reasons.append("Near-duplicate of an existing sample")
            break
    if script_id and script_id not in {s["id"] for s in SCRIPTS}:
        raise HTTPException(400, "Unknown script_id")
    script = next((s for s in SCRIPTS if s["id"] == script_id), None)
    dk = unwrap_data_key(user.wrapped_data_key)
    orig_key = store.put(user.id, dk, "original", data)
    proc_key = store.put(user.id, dk, "processed", audio_io.encode_wav(proc.audio, pipeline.SR))
    quality = proc.report.dict() | {"segments_s": proc.segments_s, "fingerprint": fp.tolist()}
    s = VoiceSample(user_id=user.id, profile_id=p.id, original_key=orig_key,
                    processed_key=proc_key, content_sha256=sha, script_id=script_id,
                    transcript=transcript or (script["text"] if script else None),
                    language=language or (script["language"] if script else None),
                    duration_s=proc.report.duration_s, sample_rate=pipeline.SR, quality=quality,
                    quality_score=proc.report.score, held_out=held_out,
                    status="rejected" if reasons else "accepted",
                    rejection_reason="; ".join(reasons) or None)
    db.add(s)
    await db.flush()
    audit(db, "voice_sample.uploaded", user.id, str(s.id), {"status": s.status})
    await db.commit()
    await db.refresh(s)
    return _sample_out(s)


def _sample_out(s: VoiceSample) -> SampleOut:
    out = SampleOut.model_validate(s, from_attributes=True)
    if out.quality:
        out.quality = {k: v for k, v in out.quality.items() if k != "fingerprint"}
    return out


@router.get("/profiles/{profile_id}/samples", response_model=list[SampleOut])
async def list_samples(profile_id: uuid.UUID, ranked: bool = False,
                       user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await _owned(db, VoiceProfile, profile_id, user)
    q = select(VoiceSample).where(VoiceSample.profile_id == profile_id)
    q = q.order_by(VoiceSample.status.asc(), VoiceSample.quality_score.desc().nulls_last()) \
        if ranked else q.order_by(VoiceSample.created_at)
    return [_sample_out(s) for s in (await db.scalars(q)).all()]


@router.get("/samples/{sample_id}/audio")
async def sample_audio(sample_id: uuid.UUID, variant: str = "processed",
                       user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    s = await _owned(db, VoiceSample, sample_id, user)
    key = s.processed_key if variant == "processed" else s.original_key
    data = store.get(unwrap_data_key(user.wrapped_data_key), key)
    media = "audio/wav" if variant == "processed" else "application/octet-stream"
    return Response(data, media_type=media, headers={"Cache-Control": "no-store"})


@router.delete("/samples/{sample_id}", status_code=204)
async def delete_sample(sample_id: uuid.UUID, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> None:
    s = await _owned(db, VoiceSample, sample_id, user)
    keys = [s.original_key, s.processed_key]
    await db.delete(s)
    audit(db, "voice_sample.deleted", user.id, str(sample_id))
    await db.commit()
    for k in keys:
        if k:
            store.delete(k)
