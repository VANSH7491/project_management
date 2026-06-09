from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.issue import Issue
from app.models.project import Project
from app.models.user import User
from app.models.watcher import Watcher
from app.models.workflow import CATEGORY_TODO, WorkflowStatus
from app.repositories.issue import IssueRepository
from app.schemas.issue import (
    IssueCreate,
    IssueDetail,
    IssueOut,
    IssueUpdate,
    TransitionRequest,
)
from app.schemas.user import UserRef
from app.services.activity_service import ActivityService
from app.services.exceptions import ConflictError, NotFoundError, ValidationError
from app.services.notification_service import NotificationService
from app.services.workflow_engine import WorkflowEngine
from app.websockets.events import ISSUE_CREATED, ISSUE_UPDATED, build_event
from app.websockets.manager import manager

router = APIRouter(tags=["issues"])


async def _get_issue_or_404(db: AsyncSession, issue_id: uuid.UUID) -> Issue:
    issue = await db.get(Issue, issue_id)
    if issue is None:
        raise NotFoundError("Issue not found")
    return issue


async def _default_status(db: AsyncSession, project_id: uuid.UUID) -> WorkflowStatus:
    result = await db.execute(
        select(WorkflowStatus)
        .where(WorkflowStatus.project_id == project_id, WorkflowStatus.category == CATEGORY_TODO)
        .order_by(WorkflowStatus.position)
        .limit(1)
    )
    status_obj = result.scalar_one_or_none()
    if status_obj is None:
        # Fall back to lowest-position status of any category
        result = await db.execute(
            select(WorkflowStatus)
            .where(WorkflowStatus.project_id == project_id)
            .order_by(WorkflowStatus.position)
            .limit(1)
        )
        status_obj = result.scalar_one_or_none()
    if status_obj is None:
        raise ValidationError("Project has no workflow statuses configured")
    return status_obj


async def _detail(db: AsyncSession, issue: Issue) -> IssueDetail:
    assignee = await db.get(User, issue.assignee_id) if issue.assignee_id else None
    reporter = await db.get(User, issue.reporter_id) if issue.reporter_id else None
    watcher_rows = await db.execute(select(Watcher.user_id).where(Watcher.issue_id == issue.id))
    watcher_ids = [r[0] for r in watcher_rows.all()]
    detail = IssueDetail.model_validate(issue)
    detail.assignee = UserRef.model_validate(assignee) if assignee else None
    detail.reporter = UserRef.model_validate(reporter) if reporter else None
    detail.watcher_ids = watcher_ids
    return detail


# ---- create / list ----------------------------------------------------------


@router.post(
    "/projects/{project_id}/issues",
    response_model=IssueDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_issue(
    project_id: uuid.UUID,
    payload: IssueCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = await db.get(Project, project_id)
    if project is None:
        raise NotFoundError("Project not found")

    status_id = payload.status_id
    if status_id is None:
        status_id = (await _default_status(db, project_id)).id
    else:
        st = await db.get(WorkflowStatus, status_id)
        if st is None or st.project_id != project_id:
            raise ValidationError("status_id does not belong to this project")

    # Atomically mint the next issue key
    result = await db.execute(
        update(Project)
        .where(Project.id == project_id)
        .values(issue_counter=Project.issue_counter + 1)
        .returning(Project.issue_counter)
    )
    counter = result.scalar_one()
    issue_key = f"{project.key}-{counter}"

    issue = Issue(
        issue_key=issue_key,
        project_id=project_id,
        type=payload.type,
        title=payload.title,
        description=payload.description,
        status_id=status_id,
        priority=payload.priority,
        assignee_id=payload.assignee_id,
        reporter_id=current_user.id,
        sprint_id=payload.sprint_id,
        parent_id=payload.parent_id,
        story_points=payload.story_points,
        labels=payload.labels,
        custom_fields=payload.custom_fields,
        version=1,
    )
    db.add(issue)
    await db.flush()

    # Reporter auto-watches; assignee watches too
    db.add(Watcher(issue_id=issue.id, user_id=current_user.id))
    if payload.assignee_id and payload.assignee_id != current_user.id:
        db.add(Watcher(issue_id=issue.id, user_id=payload.assignee_id))

    await ActivityService(db).log(
        project_id=project_id,
        issue_id=issue.id,
        user_id=current_user.id,
        event_type="issue_created",
        new_value={"issue_key": issue_key, "title": issue.title, "type": issue.type},
    )
    if payload.assignee_id:
        await NotificationService(db).notify_assignment(
            assignee_id=payload.assignee_id,
            issue_id=issue.id,
            issue_key=issue_key,
            actor_id=current_user.id,
        )
    await db.commit()
    await db.refresh(issue)

    await manager.publish(
        str(project_id),
        build_event(
            ISSUE_CREATED,
            str(project_id),
            {"issue_id": str(issue.id), "issue_key": issue.issue_key, "status_id": str(issue.status_id)},
        ),
    )
    return await _detail(db, issue)


@router.get("/projects/{project_id}/issues", response_model=list[IssueOut])
async def list_issues(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    status_id: uuid.UUID | None = None,
    assignee_id: uuid.UUID | None = None,
    priority: str | None = None,
    sprint_id: uuid.UUID | None = None,
    type: str | None = None,
    backlog: bool | None = Query(default=None, description="If true, only issues not in a sprint"),
    limit: int = Query(100, le=500),
    offset: int = 0,
):
    if await db.get(Project, project_id) is None:
        raise NotFoundError("Project not found")
    repo = IssueRepository(db)
    issues = await repo.list_for_project(
        project_id,
        status_id=status_id,
        assignee_id=assignee_id,
        priority=priority,
        sprint_id=sprint_id,
        type_=type,
        in_backlog=backlog,
        limit=limit,
        offset=offset,
    )
    return [IssueOut.model_validate(i) for i in issues]


@router.get("/issues/{issue_id}", response_model=IssueDetail)
async def get_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)
    return await _detail(db, issue)


# ---- update (optimistic locking) --------------------------------------------

_UPDATABLE = {
    "title",
    "description",
    "priority",
    "assignee_id",
    "sprint_id",
    "parent_id",
    "story_points",
    "labels",
    "custom_fields",
}


@router.patch("/issues/{issue_id}", response_model=IssueDetail)
async def update_issue(
    issue_id: uuid.UUID,
    payload: IssueUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)

    # Fast-path conflict detection
    if issue.version != payload.version:
        raise ConflictError(
            "Issue was modified by another user",
            detail={"expected_version": payload.version, "current_version": issue.version},
        )

    provided = payload.model_fields_set & _UPDATABLE
    if not provided:
        # Nothing to update; return current state
        return await _detail(db, issue)

    old_values: dict = {}
    new_values: dict = {}
    new_assignee: uuid.UUID | None = None
    values: dict = {}
    for field in provided:
        new_val = getattr(payload, field)
        old_val = getattr(issue, field)
        if new_val == old_val:
            continue
        old_values[field] = old_val
        new_values[field] = new_val
        values[field] = new_val
        if field == "assignee_id":
            new_assignee = new_val

    if not values:
        return await _detail(db, issue)

    # Atomic optimistic-locked update: only succeeds if version still matches
    values["version"] = issue.version + 1
    result = await db.execute(
        update(Issue)
        .where(Issue.id == issue_id, Issue.version == payload.version)
        .values(**values)
        .returning(Issue.version)
    )
    row = result.first()
    if row is None:
        await db.rollback()
        # Re-read current version for a helpful message
        fresh = await db.get(Issue, issue_id)
        raise ConflictError(
            "Issue was modified by another user",
            detail={
                "expected_version": payload.version,
                "current_version": fresh.version if fresh else None,
            },
        )

    await ActivityService(db).log(
        project_id=issue.project_id,
        issue_id=issue.id,
        user_id=current_user.id,
        event_type="issue_updated",
        old_value=old_values,
        new_value=new_values,
    )

    if new_assignee:
        # ensure assignee watches and is notified
        exists = await db.execute(
            select(Watcher).where(Watcher.issue_id == issue.id, Watcher.user_id == new_assignee)
        )
        if exists.scalar_one_or_none() is None:
            db.add(Watcher(issue_id=issue.id, user_id=new_assignee))
        await NotificationService(db).notify_assignment(
            assignee_id=new_assignee,
            issue_id=issue.id,
            issue_key=issue.issue_key,
            actor_id=current_user.id,
        )

    await db.commit()
    refreshed = await _get_issue_or_404(db, issue_id)
    await db.refresh(refreshed)

    await manager.publish(
        str(issue.project_id),
        build_event(
            ISSUE_UPDATED,
            str(issue.project_id),
            {
                "issue_id": str(issue.id),
                "issue_key": issue.issue_key,
                "changed_fields": list(new_values.keys()),
                "version": refreshed.version,
            },
        ),
    )
    return await _detail(db, refreshed)


@router.delete("/issues/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)
    project_id = issue.project_id
    issue_key = issue.issue_key
    await ActivityService(db).log(
        project_id=project_id,
        issue_id=None,
        user_id=current_user.id,
        event_type="issue_deleted",
        old_value={"issue_key": issue_key},
    )
    await db.delete(issue)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- transitions ------------------------------------------------------------


@router.post("/issues/{issue_id}/transitions", response_model=IssueDetail)
async def transition_issue(
    issue_id: uuid.UUID,
    payload: TransitionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)
    engine = WorkflowEngine(db)
    await engine.execute_transition(issue, payload.to_status_id, current_user)
    await db.commit()
    refreshed = await _get_issue_or_404(db, issue_id)
    await db.refresh(refreshed)
    return await _detail(db, refreshed)


# ---- watchers ---------------------------------------------------------------


@router.post("/issues/{issue_id}/watchers", status_code=status.HTTP_201_CREATED)
async def add_watcher(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)
    exists = await db.execute(
        select(Watcher).where(Watcher.issue_id == issue.id, Watcher.user_id == current_user.id)
    )
    if exists.scalar_one_or_none() is None:
        db.add(Watcher(issue_id=issue.id, user_id=current_user.id))
        await db.commit()
    return {"issue_id": str(issue_id), "user_id": str(current_user.id), "watching": True}


@router.delete("/issues/{issue_id}/watchers", status_code=status.HTTP_200_OK)
async def remove_watcher(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _get_issue_or_404(db, issue_id)
    result = await db.execute(
        select(Watcher).where(Watcher.issue_id == issue.id, Watcher.user_id == current_user.id)
    )
    watcher = result.scalar_one_or_none()
    if watcher is not None:
        await db.delete(watcher)
        await db.commit()
    return {"issue_id": str(issue_id), "user_id": str(current_user.id), "watching": False}
