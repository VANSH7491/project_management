from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.activity import ActivityOut
from app.schemas.common import OffsetPage
from app.services.activity_service import ActivityService
from app.services.exceptions import NotFoundError
from app.models.issue import Issue

router = APIRouter(tags=["activity"])


@router.get("/issues/{issue_id}/activity", response_model=OffsetPage[ActivityOut])
async def issue_activity(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = Query(50, le=200),
    offset: int = 0,
):
    issue = await db.get(Issue, issue_id)
    if issue is None:
        raise NotFoundError("Issue not found")
    rows, total = await ActivityService(db).feed(
        issue.project_id, issue_id=issue_id, limit=limit, offset=offset
    )
    return OffsetPage[ActivityOut](
        items=[ActivityOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
