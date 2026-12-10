import json
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_user
from app.database.session import get_db
from app.llm import gateway
from app.models.entities import ApiUsageRecord, User

router = APIRouter(tags=["llm"])


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    mode: str = "standard"


@router.post("/llm/chat")
async def chat(body: ChatIn, user: User = Depends(current_user)):
    """Server-sent events: {"delta": "..."} chunks, then {"done": {...}}."""
    msgs = [{"role": "system", "content": "Answer concisely and conversationally."},
            {"role": "user", "content": body.question}]
    try:
        await gateway.check_budget(user)
    except gateway.BudgetExceeded as e:
        raise HTTPException(402, str(e)) from None

    async def events():
        try:
            async for ev in gateway.generate(user, msgs, body.question, body.mode):
                payload = {"done": asdict(ev)} if isinstance(ev, gateway.Done) else {"delta": ev}
                yield f"data: {json.dumps(payload)}\n\n"
        except (gateway.BudgetExceeded, gateway.RateLimited, gateway.LLMError) as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/analytics/usage")
async def usage(days: int = 30, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)) -> dict:
    since = gateway.since_days(days)
    rows = (await db.execute(
        select(ApiUsageRecord.kind, ApiUsageRecord.provider, ApiUsageRecord.model_id,
               func.count(), func.sum(ApiUsageRecord.input_tokens),
               func.sum(ApiUsageRecord.output_tokens), func.sum(ApiUsageRecord.audio_seconds),
               func.sum(ApiUsageRecord.characters), func.sum(ApiUsageRecord.cost_usd))
        .where(ApiUsageRecord.user_id == user.id, ApiUsageRecord.created_at >= since)
        .group_by(ApiUsageRecord.kind, ApiUsageRecord.provider, ApiUsageRecord.model_id))).all()
    items = [{"kind": k, "provider": p, "model": m, "requests": n, "input_tokens": int(i or 0),
              "output_tokens": int(o or 0), "audio_seconds": float(a or 0),
              "characters": int(c or 0), "cost_usd": float(cost or 0)}
             for k, p, m, n, i, o, a, c, cost in rows]
    try:
        budget = await gateway.check_budget(user)
    except gateway.BudgetExceeded as e:
        budget = {"exceeded": True, "detail": str(e)}
    return {"days": days, "items": items, "total_usd": sum(x["cost_usd"] for x in items),
            "budget": budget}


class BudgetIn(BaseModel):
    daily_budget_usd: float = Field(ge=0, le=1000)
    monthly_budget_usd: float = Field(ge=0, le=10000)


@router.put("/analytics/budget")
async def set_budget(body: BudgetIn, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)) -> dict:
    user.daily_budget_usd, user.monthly_budget_usd = body.daily_budget_usd, body.monthly_budget_usd
    db.add(user)
    await db.commit()
    return body.model_dump()
