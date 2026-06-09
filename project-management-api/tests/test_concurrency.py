from __future__ import annotations


async def test_concurrent_update_conflict(client, project, auth, events):
    """Scenario 1: two users update the same issue; stale version -> 409."""
    other = await auth("User B")

    issue = (await client.post(
        f"/api/projects/{project['id']}/issues",
        json={"type": "task", "title": "Race issue"},
        headers=project["headers"],
    )).json()
    assert issue["version"] == 1

    # User A changes the assignee (version 1 -> 2)
    resp_a = await client.patch(
        f"/api/issues/{issue['id']}",
        json={"version": 1, "assignee_id": project["owner"]["user_id"]},
        headers=project["headers"],
    )
    assert resp_a.status_code == 200, resp_a.text
    assert resp_a.json()["version"] == 2

    # User B still holds version 1 and changes priority -> 409 conflict
    resp_b = await client.patch(
        f"/api/issues/{issue['id']}",
        json={"version": 1, "priority": "high"},
        headers=other["headers"],
    )
    assert resp_b.status_code == 409, resp_b.text
    body = resp_b.json()
    assert body["error"] == "Issue was modified by another user"
    assert body["detail"]["current_version"] == 2

    # User B refetches and retries with the fresh version -> success
    fresh = await client.get(f"/api/issues/{issue['id']}", headers=other["headers"])
    resp_b2 = await client.patch(
        f"/api/issues/{issue['id']}",
        json={"version": fresh.json()["version"], "priority": "high"},
        headers=other["headers"],
    )
    assert resp_b2.status_code == 200, resp_b2.text
    assert resp_b2.json()["priority"] == "high"
    # Both changes survived (no data loss)
    assert resp_b2.json()["assignee_id"] == project["owner"]["user_id"]

    assert any(e["type"] == "issue_updated" for e in events)
