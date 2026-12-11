import hashlib
import uuid

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audio import io as audio_io
from app.audio.analysis.acoustic import aggregate
from app.audio.preprocessing import pipeline
from app.auth.deps import current_user
from app.database.session import get_db
from app.models.entities import (
    ConsentKind,
    ConsentRecord,
    SpeakerEmbedding,
    User,
    VoiceProfile,
    VoiceSample,
)
from app.schemas.voice import ConsentIn, ConsentOut, ProfileIn, ProfileOut, SampleOut
from app.security.audit import audit
from app.security.crypto import decrypt, encrypt, unwrap_data_key
from app.storage import encrypted as store
from app.voice import analysis_service as va
from app.voice.embeddings import ecapa
from app.voice.enrollment.scripts import (
    CONSENT_STATEMENT_V1,
    LEVELS,
    REPRESENTATIVE_STATEMENT_V1,
    SCRIPTS,
)

router = APIRouter(prefix="/voice", tags=["voice"])
MAX_UPLOAD = 50 * 1024 * 1024
STATEMENTS = {("voice_enrollment", "v1"): CONSENT_STATEMENT_V1,
              ("representative_mode", "v1"): REPRESENTATIVE_STATEMENT_V1}


@router.get("/scripts")
async def scripts(language: str | None = None) -> dict:
    items = [s for s in SCRIPTS if language is None or s["language"] == language]
    return {"scripts": items, "levels": LEVELS}


@router.get("/consent/statement")
async def consent_statement(kind: str = "voice_enrollment") -> dict:
    text = STATEMENTS.get((kind, "v1"))
    if text is None:
        raise HTTPException(404, "Unknown consent kind")
    return {"kind": kind, "version": "v1", "text": text}


@router.get("/consent", response_model=list[ConsentOut])
async def list_consents(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(ConsentRecord).where(ConsentRecord.user_id == user.id)
                             .order_by(ConsentRecord.granted_at))).all()
    return [ConsentOut.model_validate(r, from_attributes=True) for r in rows]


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
    if script_id and script_id not in {s["id"] for s in SCRIPTS}:
        raise HTTPException(400, "Unknown script_id")
    script = next((s for s in SCRIPTS if s["id"] == script_id), None)
    dk = unwrap_data_key(user.wrapped_data_key)
    text_ = transcript or (script["text"] if script else None)
    ev = await _evaluate(db, p, dk, audio, text_)
    proc, reasons = ev["proc"], ev["reasons"]
    orig_key = store.put(user.id, dk, "original", data)
    proc_key = store.put(user.id, dk, "processed", audio_io.encode_wav(proc.audio, pipeline.SR))
    s = VoiceSample(user_id=user.id, profile_id=p.id, original_key=orig_key,
                    processed_key=proc_key, content_sha256=sha, script_id=script_id,
                    transcript=text_,
                    language=language or (script["language"] if script else None),
                    duration_s=proc.report.duration_s, sample_rate=pipeline.SR, quality=ev["quality"],
                    quality_score=proc.report.score, held_out=held_out,
                    status="rejected" if reasons else "accepted",
                    rejection_reason="; ".join(reasons) or None)
    db.add(s)
    await db.flush()
    db.add(SpeakerEmbedding(user_id=user.id, profile_id=p.id, sample_id=s.id, model=ecapa.MODEL_ID,
                            encrypted_vector=encrypt(dk, ecapa.to_bytes(ev["emb"]), b"spk-emb")))
    await _refresh_profile_analysis(db, p)
    audit(db, "voice_sample.uploaded", user.id, str(s.id), {"status": s.status})
    await db.commit()
    await db.refresh(s)
    return _sample_out(s)


async def _evaluate(db: AsyncSession, p: VoiceProfile, dk: bytes, audio: np.ndarray,
                    text_: str | None, exclude: uuid.UUID | None = None) -> dict:
    """Quality, duplicate and speaker checks for one take against the profile's other samples."""
    proc = await run_in_threadpool(pipeline.process, audio)
    fp = await run_in_threadpool(pipeline.fingerprint, audio)
    not_self = VoiceSample.id != exclude if exclude else True
    rows = (await db.execute(select(VoiceSample.quality).where(
        VoiceSample.profile_id == p.id, not_self))).scalars().all()
    reasons, tips = list(proc.report.reasons), list(proc.report.tips)
    for q in rows:
        if q and "fingerprint" in q and pipeline.is_near_duplicate(
                fp, proc.report.duration_s, np.array(q["fingerprint"]), q["duration_s"]):
            reasons.append("Same recording as an earlier sample; record a new take")
            break
    analysis, emb, multi = await run_in_threadpool(va.analyze_sample, proc.audio, text_)
    if multi < va.MULTI_SPEAKER_HARD:
        reasons.append("More than one voice detected; record alone")
    elif multi < va.MULTI_SPEAKER_MIN:
        tips.append("Possible second voice or echo in the background")
    others = [ecapa.from_bytes(decrypt(dk, e, b"spk-emb")) for e in (await db.scalars(
        select(SpeakerEmbedding.encrypted_vector).join(VoiceSample,
                                                      SpeakerEmbedding.sample_id == VoiceSample.id)
        .where(SpeakerEmbedding.profile_id == p.id, VoiceSample.status == "accepted",
               not_self))).all()]
    sim = va.speaker_check(emb, others)
    if sim is not None and sim < va.SAME_SPEAKER_HARD:
        reasons.append("Voice does not match the other samples in this profile")
    elif sim is not None and sim < va.SAME_SPEAKER_MIN:
        tips.append("Sounds a bit different from your other takes; keep the same mic and distance")
    quality = proc.report.dict() | {"tips": tips, "segments_s": proc.segments_s,
                                    "fingerprint": fp.tolist(),
                                    "multi_speaker_score": round(multi, 4),
                                    "profile_similarity": None if sim is None else round(sim, 4),
                                    "analysis": analysis}
    return {"proc": proc, "reasons": reasons, "emb": emb, "quality": quality}


@router.post("/profiles/{profile_id}/samples/recheck", response_model=list[SampleOut])
async def recheck_samples(profile_id: uuid.UUID, user: User = Depends(current_user),
                          db: AsyncSession = Depends(get_db)) -> list[SampleOut]:
    """Re-run the current checks on rejected takes, oldest first, so takes turned away by
    stricter earlier rules are accepted without recording them again."""
    p = await _owned(db, VoiceProfile, profile_id, user)
    if not p.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Profile is inactive (consent revoked)")
    dk = unwrap_data_key(user.wrapped_data_key)
    rejected = (await db.scalars(select(VoiceSample).where(
        VoiceSample.profile_id == p.id, VoiceSample.status == "rejected")
        .order_by(VoiceSample.created_at))).all()
    for s in rejected:
        audio = await run_in_threadpool(audio_io.decode, store.get(dk, s.original_key), pipeline.SR)
        ev = await _evaluate(db, p, dk, audio, s.transcript, exclude=s.id)
        s.quality, s.quality_score = ev["quality"], ev["proc"].report.score
        s.status = "rejected" if ev["reasons"] else "accepted"
        s.rejection_reason = "; ".join(ev["reasons"]) or None
        await db.flush()
    await _refresh_profile_analysis(db, p)
    audit(db, "voice_sample.rechecked", user.id, str(p.id), {"count": len(rejected)})
    await db.commit()
    for s in rejected:
        await db.refresh(s)
    return [_sample_out(s) for s in rejected]


async def _refresh_profile_analysis(db: AsyncSession, p: VoiceProfile) -> None:
    qs = (await db.scalars(select(VoiceSample.quality).where(
        VoiceSample.profile_id == p.id, VoiceSample.status == "accepted"))).all()
    per = [q["analysis"] for q in qs if q and "analysis" in q]
    p.analysis = {"summary": aggregate(per), "samples": len(per)}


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


@router.get("/profiles/{profile_id}/analysis")
async def profile_analysis(profile_id: uuid.UUID, user: User = Depends(current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    p = await _owned(db, VoiceProfile, profile_id, user)
    samples = (await db.scalars(select(VoiceSample).where(
        VoiceSample.profile_id == p.id, VoiceSample.status == "accepted")
        .order_by(VoiceSample.created_at))).all()
    return {"profile_id": str(p.id), "version": p.version, "summary": (p.analysis or {}).get(
        "summary", {}), "samples": [{"id": str(x.id), "script_id": x.script_id,
                                     "analysis": (x.quality or {}).get("analysis")}
                                    for x in samples]}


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
    profile = await db.get(VoiceProfile, s.profile_id)
    await db.delete(s)
    await db.flush()
    await _refresh_profile_analysis(db, profile)
    audit(db, "voice_sample.deleted", user.id, str(sample_id))
    await db.commit()
    for k in keys:
        if k:
            store.delete(k)


# ---- owner verification: live phrase + voice match -------------------------------------
VERIFY_WORDS = ["amber", "river", "seven", "planet", "violet", "copper", "garden", "falcon",
                "silver", "orange", "winter", "harbor", "mango", "thunder", "pencil", "rocket"]


@router.post("/profiles/{profile_id}/verify/challenge")
async def verify_challenge(profile_id: uuid.UUID, user: User = Depends(current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    import secrets

    from app.core.redis import get_redis
    await _owned(db, VoiceProfile, profile_id, user)
    words = [secrets.choice(VERIFY_WORDS) for _ in range(4)]
    phrase = f"My voice, my consent: {' '.join(words)}."
    await get_redis().set(f"verify:{profile_id}", phrase, ex=300)
    return {"phrase": phrase, "expires_s": 300}


@router.post("/profiles/{profile_id}/verify")
async def verify_owner(profile_id: uuid.UUID, file: UploadFile = File(...),
                       user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Passes only if the fresh recording says the random phrase (liveness: a replayed old
    recording can't) AND matches the enrolled voice (ECAPA)."""
    import difflib
    import re

    from app.core.redis import get_redis
    from app.stt import router as stt
    p = await _owned(db, VoiceProfile, profile_id, user)
    phrase = await get_redis().getdel(f"verify:{profile_id}")
    if not phrase:
        raise HTTPException(409, "Request a new challenge phrase first")
    try:
        audio = await run_in_threadpool(audio_io.decode, await file.read(MAX_UPLOAD), 16000)
    except audio_io.AudioDecodeError as e:
        raise HTTPException(415, str(e)) from None
    tr = await stt.transcribe(audio, "en")
    norm = lambda t: re.sub(r"[^a-z ]", "", t.lower()).split()  # noqa: E731
    text_score = difflib.SequenceMatcher(None, norm(phrase), norm(tr.text)).ratio()
    dk = unwrap_data_key(user.wrapped_data_key)
    others = [ecapa.from_bytes(decrypt(dk, e, b"spk-emb")) for e in (await db.scalars(
        select(SpeakerEmbedding.encrypted_vector).join(VoiceSample,
                                                      SpeakerEmbedding.sample_id == VoiceSample.id)
        .where(SpeakerEmbedding.profile_id == p.id, VoiceSample.status == "accepted"))).all()]
    if not others:
        raise HTTPException(409, "Enroll accepted samples before verifying")
    emb = await run_in_threadpool(ecapa.embed, audio)
    voice_score = va.speaker_check(emb, others)
    ok = text_score >= 0.75 and voice_score >= va.SAME_SPEAKER_MIN
    if ok:
        p.owner_verified = True
    audit(db, "voice_profile.verify", user.id, str(p.id),
          {"ok": ok, "text_score": round(text_score, 3), "voice_score": round(voice_score, 3)})
    await db.commit()
    return {"verified": ok, "text_score": round(text_score, 3),
            "voice_score": round(voice_score, 3), "heard": tr.text}
