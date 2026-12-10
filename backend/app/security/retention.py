"""Retention job: delete voice samples, conversations and messages older than each user's
retention_days. Run daily (scripts/run_retention.py or a cron in compose)."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.database.session import SessionLocal
from app.models import entities as E
from app.storage import encrypted as store


async def run() -> dict:
    removed = {"samples": 0, "conversations": 0}
    async with SessionLocal() as db:
        users = (await db.scalars(select(E.User).where(E.User.retention_days.is_not(None)))).all()
        for u in users:
            cutoff = datetime.now(UTC) - timedelta(days=u.retention_days)
            old = (await db.scalars(select(E.VoiceSample).where(
                E.VoiceSample.user_id == u.id, E.VoiceSample.created_at < cutoff))).all()
            keys = [k for s in old for k in (s.original_key, s.processed_key) if k]
            for s in old:
                await db.delete(s)
            r = await db.execute(delete(E.Conversation).where(
                E.Conversation.user_id == u.id, E.Conversation.created_at < cutoff))
            removed["samples"] += len(old)
            removed["conversations"] += r.rowcount or 0
            await db.commit()
            for k in keys:
                store.delete(k)
    return removed
