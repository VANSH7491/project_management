from __future__ import annotations

import uuid

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog
from app.services._util import jsonable


class ActivityService:
    """Records and reads the audit trail / activity feed."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def log(
        self,
        *,
        project_id: uuid.UUID,
        event_type: str,
        user_id: uuid.UUID | None = None,
        issue_id: uuid.UUID | None = None,
        old_value: dict | None = None,
        new_value: dict | None = None,
    ) -> ActivityLog:
        entry = ActivityLog(
            project_id=project_id,
            issue_id=issue_id,
            user_id=user_id,
            event_type=event_type,
            old_value=jsonable(old_value) if old_value is not None else None,
            new_value=jsonable(new_value) if new_value is not None else None,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def feed(
        self,
        project_id: uuid.UUID,
        *,
        issue_id: uuid.UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ActivityLog], int]:
        from sqlalchemy import func

        base = select(ActivityLog).where(ActivityLog.project_id == project_id)
        count_stmt = select(func.count()).select_from(ActivityLog).where(
            ActivityLog.project_id == project_id
        )
        if issue_id:
            base = base.where(ActivityLog.issue_id == issue_id)
            count_stmt = count_stmt.where(ActivityLog.issue_id == issue_id)
        if event_type:
            base = base.where(ActivityLog.event_type == event_type)
            count_stmt = count_stmt.where(ActivityLog.event_type == event_type)

        base = base.order_by(desc(ActivityLog.created_at)).limit(limit).offset(offset)
        rows = (await self.session.execute(base)).scalars().all()
        total = int((await self.session.execute(count_stmt)).scalar_one())
        return list(rows), total
