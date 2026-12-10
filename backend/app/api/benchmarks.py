"""Benchmark results (objective, from benchmarks/results) and human ratings."""
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.voice import _owned
from app.auth.deps import current_user
from app.database.session import get_db
from app.models.entities import LatencyMeasurement, User, VoiceEvaluation, VoiceProfile

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])
RESULTS = Path(__file__).resolve().parents[3] / "benchmarks/results"


@router.get("/tts")
async def tts_results(_: User = Depends(current_user)) -> dict:
    files = sorted(RESULTS.glob("tts_benchmark_*.json"))
    if not files:
        raise HTTPException(404, "No benchmark has been run yet")
    rep = json.loads(files[-1].read_text())
    return {k: rep[k] for k in ("created", "hardware", "summary", "sentences", "speakers")} | {
        "rows": [{k: v for k, v in r.items() if k != "transcript"} for r in rep["rows"]]}


class RatingIn(BaseModel):
    profile_id: uuid.UUID
    engine: str
    naturalness: int = Field(ge=1, le=5)
    similarity: int = Field(ge=1, le=5)
    text: str | None = None


@router.post("/ratings", status_code=201)
async def rate(body: RatingIn, user: User = Depends(current_user),
               db: AsyncSession = Depends(get_db)) -> dict:
    await _owned(db, VoiceProfile, body.profile_id, user)
    ev = VoiceEvaluation(user_id=user.id, profile_id=body.profile_id, engine=body.engine,
                         engine_version="live", hardware="n/a", metrics={},
                         human_ratings={"naturalness": body.naturalness,
                                        "similarity": body.similarity, "text": body.text})
    db.add(ev)
    await db.commit()
    return {"id": str(ev.id)}


@router.get("/ratings")
async def ratings(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(VoiceEvaluation).where(
        VoiceEvaluation.user_id == user.id, VoiceEvaluation.human_ratings.is_not(None)))).all()
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r.engine, []).append(r.human_ratings)
    return {e: {"n": len(v), "naturalness_mos": sum(x["naturalness"] for x in v) / len(v),
                "similarity_mos": sum(x["similarity"] for x in v) / len(v)}
            for e, v in by.items()}


@router.get("/latency")
async def latency(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    import numpy as np
    rows = (await db.execute(select(LatencyMeasurement.stage, LatencyMeasurement.ms,
                                    LatencyMeasurement.warm).where(
        LatencyMeasurement.user_id == user.id))).all()
    by: dict[str, list[float]] = {}
    for stage, ms, warm in rows:
        by.setdefault(f"{stage}{'' if warm else ':cold'}", []).append(ms)
    return {k: {"n": len(v), "p50_ms": float(np.percentile(v, 50)),
                "p95_ms": float(np.percentile(v, 95))} for k, v in by.items()}
