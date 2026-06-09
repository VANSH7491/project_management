from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.database import AsyncSessionLocal
from app.core.security import decode_access_token
from app.models.user import User
from app.websockets.manager import manager

router = APIRouter()


@router.websocket("/ws/board/{project_id}")
async def board_ws(
    websocket: WebSocket,
    project_id: uuid.UUID,
    token: str = Query(..., description="JWT access token"),
    last_event_id: int | None = Query(default=None),
):
    """Real-time board channel.

    Connect with: ws://host/ws/board/{project_id}?token=JWT[&last_event_id=N]

    On connect the client joins the project room, presence is tracked and any
    events missed since last_event_id are replayed. Clients then receive
    issue_created / issue_updated / issue_moved / comment_added / sprint_updated
    / presence_update events as JSON text frames.
    """
    subject = decode_access_token(token)
    if subject is None:
        await websocket.close(code=4401)
        return

    async with AsyncSessionLocal() as db:
        user = await db.get(User, uuid.UUID(subject))
    if user is None:
        await websocket.close(code=4401)
        return

    connection_id = uuid.uuid4().hex
    user_info = {
        "connection_id": connection_id,
        "user_id": str(user.id),
        "display_name": user.display_name,
    }
    project_key = str(project_id)

    await manager.connect(
        websocket, project_key, connection_id, user_info, last_event_id=last_event_id
    )
    try:
        while True:
            # We don't require client messages, but draining keeps the socket
            # healthy and lets clients send presence heartbeats / pings.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(project_key, connection_id)
