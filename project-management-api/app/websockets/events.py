from __future__ import annotations

# Canonical WebSocket / Redis event type names
ISSUE_CREATED = "issue_created"
ISSUE_UPDATED = "issue_updated"
ISSUE_MOVED = "issue_moved"
COMMENT_ADDED = "comment_added"
SPRINT_UPDATED = "sprint_updated"
PRESENCE_UPDATE = "presence_update"

ALL_EVENT_TYPES = {
    ISSUE_CREATED,
    ISSUE_UPDATED,
    ISSUE_MOVED,
    COMMENT_ADDED,
    SPRINT_UPDATED,
    PRESENCE_UPDATE,
}


def build_event(event_type: str, project_id: str, payload: dict) -> dict:
    """Build a normalized event envelope (id is added by the manager on publish)."""
    return {
        "type": event_type,
        "project_id": str(project_id),
        "payload": payload,
    }
