from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.repositories.issue import IssueRepository


def encode_cursor(issue: Issue) -> str:
    raw = json.dumps({"created_at": issue.created_at.isoformat(), "id": str(issue.id)})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    raw = base64.urlsafe_b64decode(cursor.encode()).decode()
    data = json.loads(raw)
    return datetime.fromisoformat(data["created_at"]), uuid.UUID(data["id"])


class SearchService:
    """Full-text + structured search with cursor pagination."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.issues = IssueRepository(session)

    async def search(
        self,
        *,
        q: str | None = None,
        project_id: uuid.UUID | None = None,
        status_id: uuid.UUID | None = None,
        assignee_id: uuid.UUID | None = None,
        priority: str | None = None,
        priority_gte: str | None = None,
        label: str | None = None,
        sprint_id: uuid.UUID | None = None,
        type_: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[Issue], str | None, bool]:
        cursor_created_at: datetime | None = None
        cursor_id: uuid.UUID | None = None
        if cursor:
            cursor_created_at, cursor_id = decode_cursor(cursor)

        rows = await self.issues.search(
            q=q,
            project_id=project_id,
            status_id=status_id,
            assignee_id=assignee_id,
            priority=priority,
            priority_gte=priority_gte,
            label=label,
            sprint_id=sprint_id,
            type_=type_,
            cursor_created_at=cursor_created_at,
            cursor_id=cursor_id,
            limit=limit,
        )

        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = encode_cursor(page[-1]) if has_more and page else None
        return page, next_cursor, has_more
