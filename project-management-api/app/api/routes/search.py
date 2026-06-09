from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.common import CursorPage
from app.schemas.issue import IssueOut
from app.services.search_service import SearchService

router = APIRouter(tags=["search"])


@router.get("/search", response_model=CursorPage[IssueOut])
async def search(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    q: str | None = Query(default=None, description="Full-text query"),
    project_id: uuid.UUID | None = None,
    status: uuid.UUID | None = Query(default=None, description="status_id"),
    assignee: uuid.UUID | None = Query(default=None, description="assignee_id"),
    priority: str | None = None,
    priority_gte: str | None = Query(default=None, description="priority >= this rank"),
    label: str | None = None,
    sprint_id: uuid.UUID | None = None,
    type: str | None = None,
    cursor: str | None = None,
    limit: int = Query(20, le=100),
):
    items, next_cursor, has_more = await SearchService(db).search(
        q=q,
        project_id=project_id,
        status_id=status,
        assignee_id=assignee,
        priority=priority,
        priority_gte=priority_gte,
        label=label,
        sprint_id=sprint_id,
        type_=type,
        cursor=cursor,
        limit=limit,
    )
    return CursorPage[IssueOut](
        items=[IssueOut.model_validate(i) for i in items],
        next_cursor=next_cursor,
        has_more=has_more,
    )
