from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

from app.core.config import settings
from app.core.redis import get_redis
from app.websockets.events import PRESENCE_UPDATE

logger = logging.getLogger("websockets.manager")


def _channel(project_id: str) -> str:
    return f"board:{project_id}"


def _events_key(project_id: str) -> str:
    return f"events:{project_id}"


def _events_seq_key(project_id: str) -> str:
    return f"events_seq:{project_id}"


def _presence_key(project_id: str) -> str:
    return f"presence:{project_id}"


class ConnectionManager:
    """Manages WebSocket connections per project board.

    Broadcasting is fanned out through Redis pub/sub so that multiple API
    instances (horizontal scaling) all deliver events to their local clients.
    Each process runs exactly one subscriber task per active project room.
    """

    def __init__(self) -> None:
        # project_id -> {connection_id -> WebSocket}
        self._rooms: dict[str, dict[str, WebSocket]] = defaultdict(dict)
        # project_id -> subscriber task
        self._subscribers: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    # ---- connection lifecycle ------------------------------------------------

    async def connect(
        self,
        websocket: WebSocket,
        project_id: str,
        connection_id: str,
        user: dict,
        last_event_id: int | None = None,
    ) -> None:
        await websocket.accept()
        async with self._lock:
            self._rooms[project_id][connection_id] = websocket
            await self._ensure_subscriber(project_id)

        # Register presence and announce (best-effort if Redis is degraded)
        try:
            redis = get_redis()
            await redis.hset(_presence_key(project_id), connection_id, json.dumps(user))
            await self._replay(websocket, project_id, last_event_id)
        except Exception:  # pragma: no cover - degraded Redis path
            logger.warning("Presence/replay unavailable (Redis degraded)")
        await self.broadcast_presence(project_id)

    async def disconnect(self, project_id: str, connection_id: str) -> None:
        async with self._lock:
            room = self._rooms.get(project_id)
            if room and connection_id in room:
                del room[connection_id]
            if room is not None and not room:
                # No more local connections: stop the subscriber task
                task = self._subscribers.pop(project_id, None)
                if task:
                    task.cancel()
                self._rooms.pop(project_id, None)

        try:
            redis = get_redis()
            await redis.hdel(_presence_key(project_id), connection_id)
        except Exception:  # pragma: no cover - degraded Redis path
            pass
        await self.broadcast_presence(project_id)

    # ---- presence ------------------------------------------------------------

    async def get_presence(self, project_id: str) -> list[dict]:
        try:
            redis = get_redis()
            raw = await redis.hgetall(_presence_key(project_id))
            return [json.loads(v) for v in raw.values()]
        except Exception:  # pragma: no cover - degraded Redis path
            return []

    async def broadcast_presence(self, project_id: str) -> None:
        viewers = await self.get_presence(project_id)
        await self.publish(
            project_id,
            {"type": PRESENCE_UPDATE, "project_id": project_id, "payload": {"viewers": viewers}},
            persist=False,
        )

    # ---- publishing ----------------------------------------------------------

    async def publish(self, project_id: str, event: dict, *, persist: bool = True) -> dict:
        """Publish an event to the project's Redis channel.

        When persist is True the event is appended to the bounded replay buffer
        and assigned a monotonic event id for missed-event replay.

        Broadcasting is best-effort: a Redis outage is logged but never fails the
        caller's request (the DB write has already been committed).
        """
        try:
            redis = get_redis()
            if persist:
                event_id = await redis.incr(_events_seq_key(project_id))
                event = {**event, "id": event_id}
                await redis.lpush(_events_key(project_id), json.dumps(event))
                await redis.ltrim(_events_key(project_id), 0, settings.EVENT_REPLAY_BUFFER - 1)
            await redis.publish(_channel(project_id), json.dumps(event))
        except Exception as exc:  # pragma: no cover - degraded Redis path
            logger.warning("Failed to broadcast event %s: %s", event.get("type"), exc)
        return event

    async def _replay(self, websocket: WebSocket, project_id: str, last_event_id: int | None) -> None:
        if last_event_id is None:
            return
        redis = get_redis()
        raw = await redis.lrange(_events_key(project_id), 0, settings.EVENT_REPLAY_BUFFER - 1)
        # Stored newest-first; replay oldest-first for events after last_event_id
        events = [json.loads(r) for r in raw]
        missed = [e for e in events if e.get("id", 0) > last_event_id]
        for event in sorted(missed, key=lambda e: e.get("id", 0)):
            await websocket.send_text(json.dumps({**event, "replay": True}))

    # ---- redis subscription --------------------------------------------------

    async def _ensure_subscriber(self, project_id: str) -> None:
        if project_id in self._subscribers:
            return
        task = asyncio.create_task(self._subscribe_loop(project_id))
        self._subscribers[project_id] = task

    async def _subscribe_loop(self, project_id: str) -> None:
        redis = get_redis()
        pubsub = redis.pubsub()
        await pubsub.subscribe(_channel(project_id))
        try:
            async for message in pubsub.listen():
                if message is None or message.get("type") != "message":
                    continue
                data = message["data"]
                await self._fanout_local(project_id, data)
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.unsubscribe(_channel(project_id))
            await pubsub.aclose()

    async def _fanout_local(self, project_id: str, data: str) -> None:
        room = dict(self._rooms.get(project_id, {}))
        dead: list[str] = []
        for connection_id, ws in room.items():
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(connection_id)
        for connection_id in dead:
            await self.disconnect(project_id, connection_id)


# Singleton manager shared across the app
manager = ConnectionManager()
