"""Session history: past live sessions and their stored conversation turns."""
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.voice import _owned
from app.auth.deps import current_user
from app.database.session import get_db
from app.models.entities import Conversation, Message, Session, User

router = APIRouter(prefix="/sessions", tags=["history"])


@router.get("")
async def list_sessions(limit: int = 50, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.scalars(select(Session).where(Session.user_id == user.id)
                             .order_by(Session.started_at.desc()).limit(min(limit, 200)))).all()
    return [{"id": str(s.id), "mode": s.mode, "started_at": s.started_at.isoformat(),
             "ai_disclosed": s.ai_disclosed, "cost_usd": float(s.cost_usd),
             "config": s.config} for s in rows]


@router.get("/{session_id}/messages")
async def session_messages(session_id: uuid.UUID, user: User = Depends(current_user),
                           db: AsyncSession = Depends(get_db)) -> list[dict]:
    await _owned(db, Session, session_id, user)
    rows = (await db.scalars(select(Message).join(Conversation,
                                                  Message.conversation_id == Conversation.id)
                             .where(Conversation.session_id == session_id,
                                    Message.user_id == user.id)
                             .order_by(Message.created_at))).all()
    return [{"role": m.role, "speaker": m.speaker_label, "text": m.display_text,
             "is_question": m.is_question, "sources": m.sources,
             "created_at": m.created_at.isoformat()} for m in rows]
