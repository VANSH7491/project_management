from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.models.sprint import (
    SPRINT_ACTIVE,
    SPRINT_COMPLETED,
    Sprint,
)
from app.models.workflow import CATEGORY_DONE, WorkflowStatus
from app.services.activity_service import ActivityService
from app.services.exceptions import ConflictError, NotFoundError
from app.websockets.events import SPRINT_UPDATED, build_event
from app.websockets.manager import manager


class SprintService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.activity = ActivityService(session)

    async def _get_sprint(self, sprint_id: uuid.UUID) -> Sprint:
        sprint = await self.session.get(Sprint, sprint_id)
        if sprint is None:
            raise NotFoundError("Sprint not found")
        return sprint

    async def _done_status_ids(self, project_id: uuid.UUID) -> set[uuid.UUID]:
        rows = await self.session.execute(
            select(WorkflowStatus.id).where(
                WorkflowStatus.project_id == project_id,
                WorkflowStatus.category == CATEGORY_DONE,
            )
        )
        return {r[0] for r in rows.all()}

    # ---- start ---------------------------------------------------------------

    async def start_sprint(self, sprint_id: uuid.UUID, *, user_id: uuid.UUID) -> Sprint:
        sprint = await self._get_sprint(sprint_id)
        if sprint.status == SPRINT_COMPLETED:
            raise ConflictError("Sprint is already completed")
        if sprint.status == SPRINT_ACTIVE:
            raise ConflictError("Sprint is already active")

        # Only one active sprint per project
        existing = await self.session.execute(
            select(Sprint).where(
                Sprint.project_id == sprint.project_id,
                Sprint.status == SPRINT_ACTIVE,
            )
        )
        if existing.scalars().first() is not None:
            raise ConflictError("Another sprint is already active in this project")

        sprint.status = SPRINT_ACTIVE
        if sprint.start_date is None:
            sprint.start_date = date.today()
        await self.session.flush()

        await self.activity.log(
            project_id=sprint.project_id,
            user_id=user_id,
            event_type="sprint_started",
            new_value={"sprint_id": str(sprint.id), "name": sprint.name},
        )
        await self._broadcast(sprint, "started")
        return sprint

    # ---- incomplete items ----------------------------------------------------

    async def get_incomplete_issues(self, sprint_id: uuid.UUID) -> tuple[list[Issue], int]:
        sprint = await self._get_sprint(sprint_id)
        done_ids = await self._done_status_ids(sprint.project_id)
        rows = await self.session.execute(
            select(Issue).where(Issue.sprint_id == sprint_id)
        )
        issues = list(rows.scalars().all())
        incomplete = [i for i in issues if i.status_id not in done_ids]
        total_points = sum(i.story_points or 0 for i in incomplete)
        return incomplete, total_points

    # ---- complete with carry-over -------------------------------------------

    async def complete_sprint(
        self,
        sprint_id: uuid.UUID,
        *,
        carry_over_issue_ids: list[uuid.UUID],
        target_sprint_id: uuid.UUID | None,
        user_id: uuid.UUID,
    ) -> dict:
        sprint = await self._get_sprint(sprint_id)
        if sprint.status == SPRINT_COMPLETED:
            raise ConflictError("Sprint is already completed")

        done_ids = await self._done_status_ids(sprint.project_id)

        rows = await self.session.execute(select(Issue).where(Issue.sprint_id == sprint_id))
        issues = list(rows.scalars().all())

        completed = [i for i in issues if i.status_id in done_ids]
        incomplete = [i for i in issues if i.status_id not in done_ids]

        # Velocity = sum of completed story points
        velocity = sum(i.story_points or 0 for i in completed)

        # Validate target sprint if provided
        target_sprint: Sprint | None = None
        if target_sprint_id is not None:
            target_sprint = await self.session.get(Sprint, target_sprint_id)
            if target_sprint is None or target_sprint.project_id != sprint.project_id:
                raise NotFoundError("Target sprint not found in this project")
            if target_sprint.id == sprint.id:
                raise ConflictError("Target sprint cannot be the sprint being completed")

        carry_set = set(carry_over_issue_ids)
        carried: list[uuid.UUID] = []
        backlog: list[uuid.UUID] = []
        for issue in incomplete:
            if issue.id in carry_set:
                issue.sprint_id = target_sprint_id  # None -> backlog, else next sprint
                if target_sprint_id is not None:
                    carried.append(issue.id)
                else:
                    backlog.append(issue.id)
            else:
                issue.sprint_id = None  # back to backlog
                backlog.append(issue.id)

        sprint.status = SPRINT_COMPLETED
        sprint.velocity = velocity
        if sprint.end_date is None:
            sprint.end_date = date.today()
        await self.session.flush()

        await self.activity.log(
            project_id=sprint.project_id,
            user_id=user_id,
            event_type="sprint_completed",
            old_value={"sprint_id": str(sprint.id)},
            new_value={
                "velocity": velocity,
                "completed_issue_count": len(completed),
                "carried_over": [str(i) for i in carried],
                "sent_to_backlog": [str(i) for i in backlog],
                "target_sprint_id": str(target_sprint_id) if target_sprint_id else None,
            },
        )
        await self._broadcast(sprint, "completed")

        return {
            "sprint": sprint,
            "velocity": velocity,
            "completed_issue_count": len(completed),
            "carried_over_issue_ids": carried,
            "sent_to_backlog_issue_ids": backlog,
        }

    # ---- move issues in / out ------------------------------------------------

    async def move_issues(
        self,
        sprint_id: uuid.UUID,
        *,
        add_issue_ids: list[uuid.UUID],
        remove_issue_ids: list[uuid.UUID],
        user_id: uuid.UUID,
    ) -> Sprint:
        sprint = await self._get_sprint(sprint_id)
        if add_issue_ids:
            rows = await self.session.execute(
                select(Issue).where(
                    Issue.id.in_(add_issue_ids), Issue.project_id == sprint.project_id
                )
            )
            for issue in rows.scalars().all():
                issue.sprint_id = sprint_id
        if remove_issue_ids:
            rows = await self.session.execute(
                select(Issue).where(
                    Issue.id.in_(remove_issue_ids), Issue.sprint_id == sprint_id
                )
            )
            for issue in rows.scalars().all():
                issue.sprint_id = None
        await self.session.flush()

        await self.activity.log(
            project_id=sprint.project_id,
            user_id=user_id,
            event_type="sprint_issues_updated",
            new_value={
                "added": [str(i) for i in add_issue_ids],
                "removed": [str(i) for i in remove_issue_ids],
            },
        )
        await self._broadcast(sprint, "issues_updated")
        return sprint

    async def _broadcast(self, sprint: Sprint, action: str) -> None:
        await manager.publish(
            str(sprint.project_id),
            build_event(
                SPRINT_UPDATED,
                str(sprint.project_id),
                {
                    "sprint_id": str(sprint.id),
                    "name": sprint.name,
                    "status": sprint.status,
                    "velocity": sprint.velocity,
                    "action": action,
                },
            ),
        )
