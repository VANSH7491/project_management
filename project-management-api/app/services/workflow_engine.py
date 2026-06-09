from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.models.user import User
from app.models.workflow import WorkflowAction, WorkflowStatus, WorkflowTransition
from app.services.activity_service import ActivityService
from app.services.exceptions import NotFoundError, WorkflowViolationError
from app.services.notification_service import NotificationService
from app.websockets.events import ISSUE_MOVED, build_event
from app.websockets.manager import manager


class WorkflowEngine:
    """Configurable workflow engine: validates transitions, runs automatic
    actions, enforces validation hooks, logs activity and emits WS events."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.activity = ActivityService(session)
        self.notifications = NotificationService(session)

    # ---- lookups -------------------------------------------------------------

    async def get_status(self, status_id: uuid.UUID) -> WorkflowStatus | None:
        return await self.session.get(WorkflowStatus, status_id)

    async def statuses(self, project_id: uuid.UUID) -> list[WorkflowStatus]:
        rows = await self.session.execute(
            select(WorkflowStatus)
            .where(WorkflowStatus.project_id == project_id)
            .order_by(WorkflowStatus.position)
        )
        return list(rows.scalars().all())

    async def transitions(self, project_id: uuid.UUID) -> list[WorkflowTransition]:
        rows = await self.session.execute(
            select(WorkflowTransition)
            .where(WorkflowTransition.project_id == project_id)
            .order_by(WorkflowTransition.from_status_id)
        )
        return list(rows.scalars().all())

    async def actions_for(self, transition_id: uuid.UUID) -> list[WorkflowAction]:
        return await self._actions_for(transition_id)

    async def _allowed_transitions(self, project_id: uuid.UUID, from_status_id: uuid.UUID):
        rows = await self.session.execute(
            select(WorkflowTransition).where(
                WorkflowTransition.project_id == project_id,
                WorkflowTransition.from_status_id == from_status_id,
            )
        )
        return list(rows.scalars().all())

    async def _actions_for(self, transition_id: uuid.UUID) -> list[WorkflowAction]:
        rows = await self.session.execute(
            select(WorkflowAction).where(WorkflowAction.transition_id == transition_id)
        )
        return list(rows.scalars().all())

    # ---- validation ----------------------------------------------------------

    async def validate_transition(
        self, issue: Issue, target_status_id: uuid.UUID
    ) -> WorkflowTransition:
        """Return the matching transition or raise 422 with allowed transitions."""
        if issue.status_id == target_status_id:
            raise WorkflowViolationError(
                "Issue is already in the target status",
                detail={"allowed_transitions": await self._allowed_transition_view(issue)},
            )

        allowed = await self._allowed_transitions(issue.project_id, issue.status_id)
        match = next((t for t in allowed if t.to_status_id == target_status_id), None)
        if match is None:
            raise WorkflowViolationError(
                "Transition not allowed",
                detail={"allowed_transitions": await self._allowed_transition_view(issue, allowed)},
            )

        # Validation hooks: required fields must be present
        missing = self._missing_required_fields(issue, match.required_fields or [])
        if missing:
            raise WorkflowViolationError(
                "Transition blocked: required fields are missing",
                detail={"missing_fields": missing},
            )
        return match

    def _missing_required_fields(self, issue: Issue, required: list[str]) -> list[str]:
        missing = []
        for field in required:
            if field in {"assignee_id", "story_points", "description", "priority", "sprint_id"}:
                value = getattr(issue, field, None)
                if value in (None, "", []):
                    missing.append(field)
            else:
                # custom field
                cf = issue.custom_fields or {}
                if not cf.get(field):
                    missing.append(field)
        return missing

    async def _allowed_transition_view(
        self, issue: Issue, allowed: list[WorkflowTransition] | None = None
    ) -> list[dict]:
        if allowed is None:
            allowed = await self._allowed_transitions(issue.project_id, issue.status_id)
        statuses = {s.id: s for s in await self.statuses(issue.project_id)}
        view = []
        for t in allowed:
            target = statuses.get(t.to_status_id)
            if target:
                view.append({"to_status_id": str(target.id), "name": target.name})
        return view

    # ---- execution -----------------------------------------------------------

    async def execute_transition(
        self, issue: Issue, target_status_id: uuid.UUID, user: User
    ) -> Issue:
        transition = await self.validate_transition(issue, target_status_id)

        from_status = await self.get_status(issue.status_id)
        to_status = await self.get_status(target_status_id)
        if to_status is None:
            raise NotFoundError("Target status not found")

        old_status_name = from_status.name if from_status else None
        issue.status_id = target_status_id
        issue.version += 1

        # Run automatic actions
        actions = await self._actions_for(transition.id)
        for action in actions:
            await self._run_action(action, issue, user)

        await self.session.flush()

        # Audit trail
        await self.activity.log(
            project_id=issue.project_id,
            issue_id=issue.id,
            user_id=user.id,
            event_type="issue_transitioned",
            old_value={"status": old_status_name},
            new_value={"status": to_status.name},
        )

        # Notify watchers of status change
        await self.notifications.notify_status_change(
            issue_id=issue.id,
            issue_key=issue.issue_key,
            from_status=old_status_name or "",
            to_status=to_status.name,
            actor_id=user.id,
        )

        # Broadcast board change
        await manager.publish(
            str(issue.project_id),
            build_event(
                ISSUE_MOVED,
                str(issue.project_id),
                {
                    "issue_id": str(issue.id),
                    "issue_key": issue.issue_key,
                    "from_status": old_status_name,
                    "to_status": to_status.name,
                    "to_status_id": str(to_status.id),
                    "version": issue.version,
                },
            ),
        )
        return issue

    async def _run_action(self, action: WorkflowAction, issue: Issue, user: User) -> None:
        cfg = action.config or {}
        if action.action_type == "assign_reviewer":
            reviewer_id = cfg.get("reviewer_id")
            if reviewer_id:
                issue.assignee_id = uuid.UUID(str(reviewer_id))
                await self.notifications.notify_assignment(
                    assignee_id=issue.assignee_id,
                    issue_id=issue.id,
                    issue_key=issue.issue_key,
                    actor_id=user.id,
                )
        elif action.action_type == "set_field":
            field = cfg.get("field")
            value = cfg.get("value")
            if field and hasattr(issue, field):
                setattr(issue, field, value)
            elif field:
                issue.custom_fields = {**(issue.custom_fields or {}), field: value}
        elif action.action_type == "send_notification":
            recipients = await self.notifications.watcher_ids(issue.id)
            if issue.assignee_id:
                recipients.add(issue.assignee_id)
            await self.notifications.notify_many(
                {r for r in recipients if r != user.id},
                type_="workflow",
                title=cfg.get("title", f"{issue.issue_key} updated"),
                body=cfg.get("message"),
                entity_id=issue.id,
                entity_type="issue",
            )
