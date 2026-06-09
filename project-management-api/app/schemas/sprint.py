from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.issue import IssueOut


class SprintCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    goal: str | None = None
    start_date: date | None = None
    end_date: date | None = None


class SprintUpdate(BaseModel):
    name: str | None = None
    goal: str | None = None
    start_date: date | None = None
    end_date: date | None = None


class SprintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    goal: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: str
    velocity: int
    created_at: datetime


class SprintIssuesUpdate(BaseModel):
    """Move issues into (sprint_id set) or out of (null) the sprint."""

    add_issue_ids: list[uuid.UUID] = Field(default_factory=list)
    remove_issue_ids: list[uuid.UUID] = Field(default_factory=list)


class SprintCompleteRequest(BaseModel):
    # Issues to carry over to a target sprint; the rest go to backlog
    carry_over_issue_ids: list[uuid.UUID] = Field(default_factory=list)
    # Optional destination sprint for carried-over issues; if null they go to backlog
    target_sprint_id: uuid.UUID | None = None


class SprintCompleteResult(BaseModel):
    sprint: SprintOut
    velocity: int
    completed_issue_count: int
    carried_over_issue_ids: list[uuid.UUID]
    sent_to_backlog_issue_ids: list[uuid.UUID]


class IncompleteIssuesOut(BaseModel):
    sprint_id: uuid.UUID
    incomplete_issues: list[IssueOut]
    total_incomplete_points: int
