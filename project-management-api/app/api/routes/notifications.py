from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.notification import Notification
from app.models.user import User
from app.schemas.common import OffsetPage
from app.schemas.notification import NotificationOut
from app.services.exceptions import NotFoundError, PermissionError_
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=OffsetPage[NotificationOut])
async def list_notifications(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    unread_only: bool = False,
    limit: int = Query(50, le=200),
    offset: int = 0,
):
    rows, total = await NotificationService(db).list_for_user(
        current_user.id, unread_only=unread_only, limit=limit, offset=offset
    )
    return OffsetPage[NotificationOut](
        items=[NotificationOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise NotFoundError("Notification not found")
    if notif.user_id != current_user.id:
        raise PermissionError_("Not your notification")
    notif.read = True
    await db.commit()
    await db.refresh(notif)
    return NotificationOut.model_validate(notif)


@router.patch("/read-all")
async def mark_all_read(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.read.is_(False))
        .values(read=True)
    )
    await db.commit()
    return {"marked_read": result.rowcount or 0}
