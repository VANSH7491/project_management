from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.comment import Comment
from app.models.issue import Issue
from app.models.user import User
from app.schemas.comment import CommentCreate, CommentOut, CommentUpdate
from app.schemas.user import UserRef
from app.services.activity_service import ActivityService
from app.services.exceptions import NotFoundError, PermissionError_
from app.services.notification_service import NotificationService
from app.websockets.events import COMMENT_ADDED, build_event
from app.websockets.manager import manager

router = APIRouter(tags=["comments"])

# Matches @<uuid> mentions inside the comment body
_MENTION_RE = re.compile(r"@([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def _parse_mentions(content: str) -> set[uuid.UUID]:
    found = set()
    for m in _MENTION_RE.findall(content):
        try:
            found.add(uuid.UUID(m))
        except ValueError:
            continue
    return found


async def _issue_or_404(db: AsyncSession, issue_id: uuid.UUID) -> Issue:
    issue = await db.get(Issue, issue_id)
    if issue is None:
        raise NotFoundError("Issue not found")
    return issue


async def _attach_author(db: AsyncSession, comment: Comment) -> CommentOut:
    author = await db.get(User, comment.author_id)
    out = CommentOut.model_validate(comment)
    out.author = UserRef.model_validate(author) if author else None
    return out


@router.get("/issues/{issue_id}/comments", response_model=list[CommentOut])
async def list_comments(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _issue_or_404(db, issue_id)
    rows = (
        await db.execute(
            select(Comment).where(Comment.issue_id == issue_id).order_by(Comment.created_at.asc())
        )
    ).scalars().all()
    return [await _attach_author(db, c) for c in rows]


@router.post(
    "/issues/{issue_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED
)
async def add_comment(
    issue_id: uuid.UUID,
    payload: CommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    issue = await _issue_or_404(db, issue_id)

    if payload.parent_id is not None:
        parent = await db.get(Comment, payload.parent_id)
        if parent is None or parent.issue_id != issue_id:
            raise NotFoundError("Parent comment not found on this issue")

    mentions = set(payload.mentions) | _parse_mentions(payload.content)
    comment = Comment(
        issue_id=issue_id,
        author_id=current_user.id,
        content=payload.content,
        parent_id=payload.parent_id,
        mentions=list(mentions),
    )
    db.add(comment)
    await db.flush()

    await ActivityService(db).log(
        project_id=issue.project_id,
        issue_id=issue_id,
        user_id=current_user.id,
        event_type="comment_added",
        new_value={"comment_id": str(comment.id)},
    )
    if mentions:
        await NotificationService(db).notify_mentions(
            mention_ids=list(mentions),
            issue_id=issue_id,
            issue_key=issue.issue_key,
            actor_id=current_user.id,
        )
    await db.commit()
    await db.refresh(comment)

    await manager.publish(
        str(issue.project_id),
        build_event(
            COMMENT_ADDED,
            str(issue.project_id),
            {
                "issue_id": str(issue_id),
                "issue_key": issue.issue_key,
                "comment_id": str(comment.id),
                "author_id": str(current_user.id),
            },
        ),
    )
    return await _attach_author(db, comment)


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def update_comment(
    comment_id: uuid.UUID,
    payload: CommentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    comment = await db.get(Comment, comment_id)
    if comment is None:
        raise NotFoundError("Comment not found")
    if comment.author_id != current_user.id:
        raise PermissionError_("You can only edit your own comments")
    comment.content = payload.content
    comment.mentions = list(set(comment.mentions) | _parse_mentions(payload.content))
    await db.commit()
    await db.refresh(comment)
    return await _attach_author(db, comment)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    comment = await db.get(Comment, comment_id)
    if comment is None:
        raise NotFoundError("Comment not found")
    if comment.author_id != current_user.id:
        raise PermissionError_("You can only delete your own comments")
    await db.delete(comment)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
