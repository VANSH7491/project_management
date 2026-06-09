from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user import UserRef


class IssueCreate(BaseModel):
    type: str = Field(default="task", pattern="^(epic|story|task|bug|subtask)$")
    title: str = Field(min_length=1, max_length=512)
    description: str | None = None
    status_id: uuid.UUID | None = None  # defaults to first todo status
    priority: str = Field(default="medium", pattern="^(lowest|low|medium|high|highest)$")
    assignee_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    story_points: int | None = Field(default=None, ge=0)
    labels: list[str] = Field(default_factory=list)
    custom_fields: dict = Field(default_factory=dict)


class IssueUpdate(BaseModel):
    """PATCH payload. version is REQUIRED for optimistic locking."""

    version: int = Field(description="Current version held by the client")
    title: str | None = Field(default=None, max_length=512)
    description: str | None = None
    priority: str | None = Field(default=None, pattern="^(lowest|low|medium|high|highest)$")
    assignee_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    story_points: int | None = Field(default=None, ge=0)
    labels: list[str] | None = None
    custom_fields: dict | None = None
    # Sentinel-free: fields explicitly provided are detected via model_fields_set


class TransitionRequest(BaseModel):
    to_status_id: uuid.UUID
    # Optional comment to attach to the transition activity
    comment: str | None = None


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    issue_key: str
    project_id: uuid.UUID
    type: str
    title: str
    description: str | None = None
    status_id: uuid.UUID
    priority: str
    assignee_id: uuid.UUID | None = None
    reporter_id: uuid.UUID
    sprint_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    story_points: int | None = None
    labels: list[str] = Field(default_factory=list)
    custom_fields: dict = Field(default_factory=dict)
    version: int
    created_at: datetime
    updated_at: datetime


class IssueDetail(IssueOut):
    assignee: UserRef | None = None
    reporter: UserRef | None = None
    watcher_ids: list[uuid.UUID] = Field(default_factory=list)
