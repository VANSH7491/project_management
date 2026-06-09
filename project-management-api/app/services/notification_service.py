from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification
from app.models.watcher import Watcher


class NotificationService:
    """Generates in-app notifications for assignments, mentions, status changes."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        type_: str,
        title: str,
        body: str | None = None,
        entity_id: uuid.UUID | None = None,
        entity_type: str | None = None,
    ) -> Notification:
        notif = Notification(
            user_id=user_id,
            type=type_,
            title=title,
            body=body,
            entity_id=entity_id,
            entity_type=entity_type,
        )
        self.session.add(notif)
        await self.session.flush()
        return notif

    async def notify_many(self, user_ids: set[uuid.UUID], **kwargs) -> None:
        for uid in user_ids:
            if uid is None:
                continue
            await self.create(user_id=uid, **kwargs)

    async def watcher_ids(self, issue_id: uuid.UUID) -> set[uuid.UUID]:
        rows = await self.session.execute(
            select(Watcher.user_id).where(Watcher.issue_id == issue_id)
        )
        return {r[0] for r in rows.all()}

    async def notify_assignment(
        self, *, assignee_id: uuid.UUID, issue_id: uuid.UUID, issue_key: str, actor_id: uuid.UUID
    ) -> None:
        if assignee_id == actor_id:
            return
        await self.create(
            user_id=assignee_id,
            type_="assignment",
            title=f"You were assigned to {issue_key}",
            entity_id=issue_id,
            entity_type="issue",
        )

    async def notify_mentions(
        self, *, mention_ids: list[uuid.UUID], issue_id: uuid.UUID, issue_key: str, actor_id: uuid.UUID
    ) -> None:
        await self.notify_many(
            {m for m in mention_ids if m != actor_id},
            type_="mention",
            title=f"You were mentioned on {issue_key}",
            entity_id=issue_id,
            entity_type="issue",
        )

    async def notify_status_change(
        self,
        *,
        issue_id: uuid.UUID,
        issue_key: str,
        from_status: str,
        to_status: str,
        actor_id: uuid.UUID,
    ) -> None:
        recipients = await self.watcher_ids(issue_id)
        await self.notify_many(
            {r for r in recipients if r != actor_id},
            type_="status_change",
            title=f"{issue_key} moved: {from_status} → {to_status}",
            entity_id=issue_id,
            entity_type="issue",
        )

    async def list_for_user(
        self, user_id: uuid.UUID, *, unread_only: bool = False, limit: int = 50, offset: int = 0
    ) -> tuple[list[Notification], int]:
        from sqlalchemy import desc, func

        stmt = select(Notification).where(Notification.user_id == user_id)
        count_stmt = select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id
        )
        if unread_only:
            stmt = stmt.where(Notification.read.is_(False))
            count_stmt = count_stmt.where(Notification.read.is_(False))
        stmt = stmt.order_by(desc(Notification.created_at)).limit(limit).offset(offset)
        rows = (await self.session.execute(stmt)).scalars().all()
        total = int((await self.session.execute(count_stmt)).scalar_one())
        return list(rows), total
