from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import PRIORITY_RANK, Issue
from app.repositories.base import BaseRepository


class IssueRepository(BaseRepository[Issue]):
    model = Issue

    def __init__(self, session: AsyncSession):
        super().__init__(session)

    async def get_by_key(self, issue_key: str) -> Issue | None:
        result = await self.session.execute(select(Issue).where(Issue.issue_key == issue_key))
        return result.scalar_one_or_none()

    async def list_for_project(
        self,
        project_id: uuid.UUID,
        *,
        status_id: uuid.UUID | None = None,
        assignee_id: uuid.UUID | None = None,
        priority: str | None = None,
        sprint_id: uuid.UUID | None = None,
        type_: str | None = None,
        in_backlog: bool | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Issue]:
        stmt = select(Issue).where(Issue.project_id == project_id)
        if status_id:
            stmt = stmt.where(Issue.status_id == status_id)
        if assignee_id:
            stmt = stmt.where(Issue.assignee_id == assignee_id)
        if priority:
            stmt = stmt.where(Issue.priority == priority)
        if sprint_id:
            stmt = stmt.where(Issue.sprint_id == sprint_id)
        if type_:
            stmt = stmt.where(Issue.type == type_)
        if in_backlog is True:
            stmt = stmt.where(Issue.sprint_id.is_(None))
        stmt = stmt.order_by(Issue.created_at.asc(), Issue.id.asc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_sprint(self, sprint_id: uuid.UUID) -> list[Issue]:
        result = await self.session.execute(select(Issue).where(Issue.sprint_id == sprint_id))
        return list(result.scalars().all())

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
        cursor_created_at: datetime | None = None,
        cursor_id: uuid.UUID | None = None,
        limit: int = 20,
    ) -> list[Issue]:
        """Full-text + structured search with cursor pagination.

        Full-text search matches issue title/description and the FTS of any of its
        comments via the issues.search_vector column (kept in sync by a DB trigger).
        """
        conditions: list[Any] = []
        if project_id:
            conditions.append(Issue.project_id == project_id)
        if status_id:
            conditions.append(Issue.status_id == status_id)
        if assignee_id:
            conditions.append(Issue.assignee_id == assignee_id)
        if priority:
            conditions.append(Issue.priority == priority)
        if priority_gte and priority_gte in PRIORITY_RANK:
            allowed = [p for p, r in PRIORITY_RANK.items() if r >= PRIORITY_RANK[priority_gte]]
            conditions.append(Issue.priority.in_(allowed))
        if label:
            conditions.append(Issue.labels.any(label))
        if sprint_id:
            conditions.append(Issue.sprint_id == sprint_id)
        if type_:
            conditions.append(Issue.type == type_)

        stmt = select(Issue)
        if q:
            # websearch_to_tsquery is forgiving of arbitrary user input
            from sqlalchemy import func

            tsq = func.websearch_to_tsquery("english", q)
            stmt = stmt.where(Issue.search_vector.op("@@")(tsq))

        if conditions:
            stmt = stmt.where(and_(*conditions))

        # Cursor pagination on (created_at, id) descending
        if cursor_created_at is not None and cursor_id is not None:
            stmt = stmt.where(
                or_(
                    Issue.created_at < cursor_created_at,
                    and_(Issue.created_at == cursor_created_at, Issue.id < cursor_id),
                )
            )

        stmt = stmt.order_by(Issue.created_at.desc(), Issue.id.desc()).limit(limit + 1)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
