from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user import UserRef


class CommentCreate(BaseModel):
    content: str = Field(min_length=1)
    parent_id: uuid.UUID | None = None
    # Optional explicit mentions; @mentions in content are also parsed server-side
    mentions: list[uuid.UUID] = Field(default_factory=list)


class CommentUpdate(BaseModel):
    content: str = Field(min_length=1)


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    issue_id: uuid.UUID
    author_id: uuid.UUID
    content: str
    parent_id: uuid.UUID | None = None
    mentions: list[uuid.UUID] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    author: UserRef | None = None
