from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    avatar_url: str | None = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    display_name: str
    avatar_url: str | None = None
    created_at: datetime


class UserRef(BaseModel):
    """Lightweight embedded user reference."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
