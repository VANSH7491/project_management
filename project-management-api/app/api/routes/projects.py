from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.custom_field import CustomFieldDefinition
from app.models.issue import Issue
from app.models.project import Project
from app.models.user import User
from app.models.workflow import WorkflowStatus
from app.schemas.activity import ActivityOut
from app.schemas.common import OffsetPage
from app.schemas.issue import IssueOut
from app.schemas.project import (
    BoardColumn,
    BoardOut,
    CustomFieldCreate,
    CustomFieldOut,
    ProjectCreate,
    ProjectOut,
)
from app.schemas.workflow import StatusOut
from app.services.activity_service import ActivityService
from app.services.exceptions import ConflictError, NotFoundError
from app.services.workflow_setup import create_default_workflow

router = APIRouter(prefix="/projects", tags=["projects"])


async def _get_project_or_404(db: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise NotFoundError("Project not found")
    return project


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing = await db.execute(select(Project).where(Project.key == payload.key))
    if existing.scalar_one_or_none() is not None:
        raise ConflictError("A project with this key already exists")
    project = Project(
        key=payload.key,
        name=payload.name,
        description=payload.description,
        owner_id=current_user.id,
    )
    db.add(project)
    await db.flush()
    await create_default_workflow(db, project.id)
    await ActivityService(db).log(
        project_id=project.id,
        user_id=current_user.id,
        event_type="project_created",
        new_value={"key": project.key, "name": project.name},
    )
    await db.commit()
    await db.refresh(project)
    return ProjectOut.model_validate(project)


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = Query(50, le=200),
    offset: int = 0,
):
    result = await db.execute(
        select(Project).order_by(Project.created_at.desc()).limit(limit).offset(offset)
    )
    return [ProjectOut.model_validate(p) for p in result.scalars().all()]


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = await _get_project_or_404(db, project_id)
    return ProjectOut.model_validate(project)


@router.get("/{project_id}/board", response_model=BoardOut)
async def get_board(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_project_or_404(db, project_id)
    statuses = (
        await db.execute(
            select(WorkflowStatus)
            .where(WorkflowStatus.project_id == project_id)
            .order_by(WorkflowStatus.position)
        )
    ).scalars().all()
    issues = (
        await db.execute(
            select(Issue)
            .where(Issue.project_id == project_id)
            .order_by(Issue.created_at.asc())
        )
    ).scalars().all()

    grouped: dict[uuid.UUID, list[Issue]] = {s.id: [] for s in statuses}
    for issue in issues:
        grouped.setdefault(issue.status_id, []).append(issue)

    columns = [
        BoardColumn(
            status=StatusOut.model_validate(s),
            issues=[IssueOut.model_validate(i) for i in grouped.get(s.id, [])],
        )
        for s in statuses
    ]
    return BoardOut(project_id=project_id, columns=columns)


@router.get("/{project_id}/activity", response_model=OffsetPage[ActivityOut])
async def project_activity(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    event_type: str | None = None,
    issue_id: uuid.UUID | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
):
    await _get_project_or_404(db, project_id)
    rows, total = await ActivityService(db).feed(
        project_id, issue_id=issue_id, event_type=event_type, limit=limit, offset=offset
    )
    return OffsetPage[ActivityOut](
        items=[ActivityOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


# ---- custom fields ----------------------------------------------------------


@router.post(
    "/{project_id}/custom-fields",
    response_model=CustomFieldOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_custom_field(
    project_id: uuid.UUID,
    payload: CustomFieldCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_project_or_404(db, project_id)
    field = CustomFieldDefinition(
        project_id=project_id,
        name=payload.name,
        field_type=payload.field_type,
        options=payload.options,
    )
    db.add(field)
    await db.commit()
    await db.refresh(field)
    return CustomFieldOut.model_validate(field)


@router.get("/{project_id}/custom-fields", response_model=list[CustomFieldOut])
async def list_custom_fields(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_project_or_404(db, project_id)
    rows = (
        await db.execute(
            select(CustomFieldDefinition).where(CustomFieldDefinition.project_id == project_id)
        )
    ).scalars().all()
    return [CustomFieldOut.model_validate(r) for r in rows]
