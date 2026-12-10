import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.entities import ConsentKind


class ConsentIn(BaseModel):
    kind: ConsentKind = ConsentKind.voice_enrollment
    statement_version: str
    subject_name: str = Field(min_length=1, max_length=200)
    accepted: bool


class ConsentOut(BaseModel):
    id: uuid.UUID
    kind: ConsentKind
    statement_version: str
    subject_name: str
    granted_at: datetime
    revoked_at: datetime | None


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    consent_id: uuid.UUID


class SampleOut(BaseModel):
    id: uuid.UUID
    script_id: str | None
    language: str | None
    duration_s: float
    quality: dict | None
    quality_score: float | None
    status: str
    rejection_reason: str | None
    held_out: bool
    created_at: datetime


class ProfileOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    owner_verified: bool
    is_active: bool
    created_at: datetime
    accepted_speech_s: float = 0
    enrollment_level: str | None = None
