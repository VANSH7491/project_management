from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.project import Project
from app.models.user import User
from app.models.workflow import WorkflowAction, WorkflowStatus, WorkflowTransition
from app.schemas.workflow import (
    ActionOut,
    StatusCreate,
    StatusOut,
    TransitionCreate,
    TransitionOut,
    WorkflowOut,
)
from app.services.exceptions import ConflictError, NotFoundError, ValidationError
from app.services.workflow_engine import WorkflowEngine

router = APIRouter(prefix="/projects", tags=["workflow"])


async def _project_or_404(db: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise NotFoundError("Project not found")
    return project


@router.get("/{project_id}/workflow", response_model=WorkflowOut)
async def get_workflow(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _project_or_404(db, project_id)
    engine = WorkflowEngine(db)
    statuses = await engine.statuses(project_id)
    transitions = await engine.transitions(project_id)

    transition_views: list[TransitionOut] = []
    for t in transitions:
        actions = await engine.actions_for(t.id)
        transition_views.append(
            TransitionOut(
                id=t.id,
                from_status_id=t.from_status_id,
                to_status_id=t.to_status_id,
                required_fields=t.required_fields,
                actions=[ActionOut.model_validate(a) for a in actions],
            )
        )
    return WorkflowOut(
        statuses=[StatusOut.model_validate(s) for s in statuses],
        transitions=transition_views,
    )


@router.post(
    "/{project_id}/workflow/statuses",
    response_model=StatusOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_status(
    project_id: uuid.UUID,
    payload: StatusCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _project_or_404(db, project_id)
    obj = WorkflowStatus(
        project_id=project_id,
        name=payload.name,
        category=payload.category,
        position=payload.position,
        color=payload.color,
    )
    db.add(obj)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise ConflictError("A status with this name already exists in the project")
    await db.refresh(obj)
    return StatusOut.model_validate(obj)


@router.post(
    "/{project_id}/workflow/transitions",
    response_model=TransitionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_transition(
    project_id: uuid.UUID,
    payload: TransitionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _project_or_404(db, project_id)

    # Validate both statuses belong to the project
    for sid in (payload.from_status_id, payload.to_status_id):
        st = await db.get(WorkflowStatus, sid)
        if st is None or st.project_id != project_id:
            raise ValidationError("Status does not belong to this project")
    if payload.from_status_id == payload.to_status_id:
        raise ValidationError("from_status_id and to_status_id must differ")

    transition = WorkflowTransition(
        project_id=project_id,
        from_status_id=payload.from_status_id,
        to_status_id=payload.to_status_id,
        required_fields=payload.required_fields,
    )
    db.add(transition)
    try:
        await db.flush()
    except Exception:
        await db.rollback()
        raise ConflictError("This transition already exists")

    actions: list[WorkflowAction] = []
    for action in payload.actions:
        a = WorkflowAction(
            transition_id=transition.id,
            action_type=action.action_type,
            config=action.config,
        )
        db.add(a)
        actions.append(a)
    await db.commit()
    await db.refresh(transition)

    return TransitionOut(
        id=transition.id,
        from_status_id=transition.from_status_id,
        to_status_id=transition.to_status_id,
        required_fields=transition.required_fields,
        actions=[ActionOut.model_validate(a) for a in actions],
    )
