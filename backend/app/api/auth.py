import uuid

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_user
from app.auth.security import create_token, decode_token, hash_password, verify_password
from app.database.session import get_db
from app.models.entities import User
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenPair, UserOut
from app.security.audit import audit
from app.security.crypto import new_wrapped_data_key
from app.security.ratelimit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


def _pair(user: User) -> TokenPair:
    return TokenPair(access_token=create_token(user.id, "access", user.token_version),
                     refresh_token=create_token(user.id, "refresh", user.token_version))


def _ip(req: Request) -> str | None:
    return req.client.host if req.client else None


@router.post("/register", response_model=UserOut, status_code=201,
             dependencies=[Depends(rate_limit("register", 5, 3600))])
async def register(body: RegisterIn, req: Request, db: AsyncSession = Depends(get_db)) -> UserOut:
    user = User(email=body.email.lower(), password_hash=hash_password(body.password),
                wrapped_data_key=new_wrapped_data_key())
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    audit(db, "auth.register", user.id, ip=_ip(req))
    await db.commit()
    return UserOut(id=user.id, email=user.email, role=user.role.value)


@router.post("/login", response_model=TokenPair,
             dependencies=[Depends(rate_limit("login", 10, 300))])
async def login(body: LoginIn, req: Request, db: AsyncSession = Depends(get_db)) -> TokenPair:
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(user.password_hash, body.password):
        audit(db, "auth.login_failed", user.id if user else None, detail={"email": body.email},
              ip=_ip(req))
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    audit(db, "auth.login", user.id, ip=_ip(req))
    await db.commit()
    return _pair(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshIn, db: AsyncSession = Depends(get_db)) -> TokenPair:
    try:
        payload = decode_token(body.refresh_token, "refresh")
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token") from None
    if user is None or user.token_version != payload["ver"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    return _pair(user)


@router.post("/logout-all", status_code=204)
async def logout_all(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Revokes every issued token by bumping the user's token version."""
    user.token_version += 1
    db.add(user)
    audit(db, "auth.logout_all", user.id)
    await db.commit()


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role.value,
                   daily_budget_usd=float(user.daily_budget_usd),
                   monthly_budget_usd=float(user.monthly_budget_usd),
                   retention_days=user.retention_days)
