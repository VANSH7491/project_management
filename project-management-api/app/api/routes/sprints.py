from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.project import Project
from app.models.sprint import Sprint
from app.models.user import User
from app.schemas.issue import IssueOut
from app.schemas.sprint import (
    IncompleteIssuesOut,
    SprintCompleteRequest,
    SprintCompleteResult,
    SprintCreate,
    SprintIssuesUpdate,
    SprintOut,
)
from app.services.activity_service import ActivityService
from app.services.exceptions import NotFoundError
from app.services.sprint_service import SprintService

router = APIRouter(tags=["sprints"])


async def _sprint_or_404(db: AsyncSession, sprint_id: uuid.UUID) -> Sprint:
    sprint = await db.get(Sprint, sprint_id)
    if sprint is None:
        raise NotFoundError("Sprint not found")
    return sprint


@router.post(
    "/projects/{project_id}/sprints", response_model=SprintOut, status_code=status.HTTP_201_CREATED
)
async def create_sprint(
    project_id: uuid.UUID,
    payload: SprintCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if await db.get(Project, project_id) is None:
        raise NotFoundError("Project not found")
    sprint = Sprint(
        project_id=project_id,
        name=payload.name,
        goal=payload.goal,
        start_date=payload.start_date,
        end_date=payload.end_date,
        status="planning",
    )
    db.add(sprint)
    await db.flush()
    await ActivityService(db).log(
        project_id=project_id,
        user_id=current_user.id,
        event_type="sprint_created",
        new_value={"sprint_id": str(sprint.id), "name": sprint.name},
    )
    await db.commit()
    await db.refresh(sprint)
    return SprintOut.model_validate(sprint)


@router.get("/projects/{project_id}/sprints", response_model=list[SprintOut])
async def list_sprints(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    status_filter: str | None = None,
):
    if await db.get(Project, project_id) is None:
        raise NotFoundError("Project not found")
    stmt = select(Sprint).where(Sprint.project_id == project_id)
    if status_filter:
        stmt = stmt.where(Sprint.status == status_filter)
    stmt = stmt.order_by(Sprint.created_at.asc())
    rows = (await db.execute(stmt)).scalars().all()
    return [SprintOut.model_validate(s) for s in rows]


@router.get("/sprints/{sprint_id}", response_model=SprintOut)
async def get_sprint(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await _sprint_or_404(db, sprint_id)
    return SprintOut.model_validate(sprint)


@router.get("/sprints/{sprint_id}/incomplete", response_model=IncompleteIssuesOut)
async def incomplete_issues(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _sprint_or_404(db, sprint_id)
    issues, points = await SprintService(db).get_incomplete_issues(sprint_id)
    return IncompleteIssuesOut(
        sprint_id=sprint_id,
        incomplete_issues=[IssueOut.model_validate(i) for i in issues],
        total_incomplete_points=points,
    )


@router.post("/sprints/{sprint_id}/start", response_model=SprintOut)
async def start_sprint(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await SprintService(db).start_sprint(sprint_id, user_id=current_user.id)
    await db.commit()
    await db.refresh(sprint)
    return SprintOut.model_validate(sprint)


@router.post("/sprints/{sprint_id}/complete", response_model=SprintCompleteResult)
async def complete_sprint(
    sprint_id: uuid.UUID,
    payload: SprintCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await SprintService(db).complete_sprint(
        sprint_id,
        carry_over_issue_ids=payload.carry_over_issue_ids,
        target_sprint_id=payload.target_sprint_id,
        user_id=current_user.id,
    )
    await db.commit()
    await db.refresh(result["sprint"])
    return SprintCompleteResult(
        sprint=SprintOut.model_validate(result["sprint"]),
        velocity=result["velocity"],
        completed_issue_count=result["completed_issue_count"],
        carried_over_issue_ids=result["carried_over_issue_ids"],
        sent_to_backlog_issue_ids=result["sent_to_backlog_issue_ids"],
    )


@router.patch("/sprints/{sprint_id}/issues", response_model=SprintOut)
async def update_sprint_issues(
    sprint_id: uuid.UUID,
    payload: SprintIssuesUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await SprintService(db).move_issues(
        sprint_id,
        add_issue_ids=payload.add_issue_ids,
        remove_issue_ids=payload.remove_issue_ids,
        user_id=current_user.id,
    )
    await db.commit()
    await db.refresh(sprint)
    return SprintOut.model_validate(sprint)
