from __future__ import annotations

from app.websockets.events import (
    COMMENT_ADDED,
    ISSUE_CREATED,
    ISSUE_MOVED,
    build_event,
)


def test_build_event_envelope():
    ev = build_event(ISSUE_CREATED, "proj-1", {"issue_id": "abc"})
    assert ev["type"] == ISSUE_CREATED
    assert ev["project_id"] == "proj-1"
    assert ev["payload"] == {"issue_id": "abc"}


async def test_board_changes_are_broadcast(client, project, events):
    """Every board mutation publishes an event to the project channel."""
    headers = project["headers"]

    issue = (await client.post(
        f"/api/projects/{project['id']}/issues",
        json={"type": "task", "title": "Realtime issue"},
        headers=headers,
    )).json()
    assert any(e["type"] == ISSUE_CREATED for e in events)

    # Add a comment -> comment_added
    await client.post(
        f"/api/issues/{issue['id']}/comments",
        json={"content": "first!"},
        headers=headers,
    )
    assert any(e["type"] == COMMENT_ADDED for e in events)

    # Move it -> issue_moved
    await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["In Progress"]},
        headers=headers,
    )
    moved = [e for e in events if e["type"] == ISSUE_MOVED]
    assert moved, "expected an issue_moved event"
    assert moved[-1]["project_id"] == project["id"]
    assert moved[-1]["payload"]["to_status"] == "In Progress"


async def test_event_carries_project_scope(client, project, events):
    headers = project["headers"]
    await client.post(
        f"/api/projects/{project['id']}/issues",
        json={"type": "bug", "title": "Scoped event"},
        headers=headers,
    )
    created = [e for e in events if e["type"] == ISSUE_CREATED]
    assert created
    assert all(e["project_id"] == project["id"] for e in created)
