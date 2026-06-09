from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import (
    CATEGORY_DONE,
    CATEGORY_IN_PROGRESS,
    CATEGORY_TODO,
    WorkflowStatus,
    WorkflowTransition,
)

# Default board: To Do -> In Progress -> In Review -> Done
DEFAULT_STATUSES = [
    ("To Do", CATEGORY_TODO, "#6B7280"),
    ("In Progress", CATEGORY_IN_PROGRESS, "#3B82F6"),
    ("In Review", CATEGORY_IN_PROGRESS, "#F59E0B"),
    ("Done", CATEGORY_DONE, "#10B981"),
]


async def create_default_workflow(
    session: AsyncSession, project_id: uuid.UUID
) -> list[WorkflowStatus]:
    """Create the default linear workflow and its allowed transitions.

    Allowed (forward + backward neighbour) transitions, but NOT To Do -> Done
    directly, so a workflow violation can be demonstrated.
    """
    statuses: list[WorkflowStatus] = []
    for position, (name, category, color) in enumerate(DEFAULT_STATUSES):
        status = WorkflowStatus(
            project_id=project_id,
            name=name,
            category=category,
            position=position,
            color=color,
        )
        session.add(status)
        statuses.append(status)
    await session.flush()

    # Allowed transitions: each status <-> its immediate neighbours
    pairs: list[tuple[int, int, list[str] | None]] = []
    for i in range(len(statuses) - 1):
        # forward
        required = ["assignee_id"] if statuses[i + 1].name == "In Review" else None
        pairs.append((i, i + 1, required))
        # backward (re-open)
        pairs.append((i + 1, i, None))

    for from_i, to_i, required in pairs:
        session.add(
            WorkflowTransition(
                project_id=project_id,
                from_status_id=statuses[from_i].id,
                to_status_id=statuses[to_i].id,
                required_fields=required,
            )
        )
    await session.flush()
    return statuses
