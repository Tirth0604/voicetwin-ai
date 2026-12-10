import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AuditLog


def audit(db: AsyncSession, action: str, user_id: uuid.UUID | None, target: str | None = None,
          detail: dict | None = None, ip: str | None = None) -> None:
    """Adds an audit row to the caller's transaction (committed with the action it records)."""
    db.add(AuditLog(user_id=user_id, action=action, target=target, detail=detail, ip_address=ip))
