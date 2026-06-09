from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.issue import IssueOut
from app.schemas.workflow import StatusOut


class ProjectCreate(BaseModel):
    key: str = Field(min_length=2, max_length=16, pattern="^[A-Z][A-Z0-9]+$")
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    name: str
    description: str | None = None
    owner_id: uuid.UUID
    created_at: datetime


class BoardColumn(BaseModel):
    status: StatusOut
    issues: list[IssueOut]


class BoardOut(BaseModel):
    project_id: uuid.UUID
    columns: list[BoardColumn]


class CustomFieldCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    field_type: str = Field(pattern="^(text|number|dropdown|date)$")
    options: dict | None = None


class CustomFieldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    field_type: str
    options: dict | None = None
