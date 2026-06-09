from __future__ import annotations


async def _create_issue(client, project, points, status_name="To Do"):
    resp = await client.post(
        f"/api/projects/{project['id']}/issues",
        json={
            "type": "story",
            "title": f"Story {points}",
            "story_points": points,
            "status_id": project["statuses"][status_name],
        },
        headers=project["headers"],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_sprint_completion_with_carry_over(client, project, events):
    headers = project["headers"]

    # Create a sprint and a follow-up sprint
    s1 = (await client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint A"},
        headers=headers,
    )).json()
    s2 = (await client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint B"},
        headers=headers,
    )).json()

    # Two completed (Done) stories = 5 pts; two incomplete = 8 pts
    done_a = await _create_issue(client, project, 3, "Done")
    done_b = await _create_issue(client, project, 2, "Done")
    incomplete_a = await _create_issue(client, project, 5, "To Do")
    incomplete_b = await _create_issue(client, project, 3, "In Progress")

    issue_ids = [done_a["id"], done_b["id"], incomplete_a["id"], incomplete_b["id"]]
    resp = await client.patch(
        f"/api/sprints/{s1['id']}/issues",
        json={"add_issue_ids": issue_ids},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    await client.post(f"/api/sprints/{s1['id']}/start", headers=headers)

    # Surface incomplete items
    inc = await client.get(f"/api/sprints/{s1['id']}/incomplete", headers=headers)
    assert inc.json()["total_incomplete_points"] == 8

    # Complete: carry incomplete_a to Sprint B, send incomplete_b to backlog
    resp = await client.post(
        f"/api/sprints/{s1['id']}/complete",
        json={
            "carry_over_issue_ids": [incomplete_a["id"]],
            "target_sprint_id": s2["id"],
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()

    assert result["velocity"] == 5  # only Done points count
    assert result["completed_issue_count"] == 2
    assert incomplete_a["id"] in result["carried_over_issue_ids"]
    assert incomplete_b["id"] in result["sent_to_backlog_issue_ids"]
    assert result["sprint"]["status"] == "completed"

    # Carried-over issue now belongs to Sprint B
    carried = await client.get(f"/api/issues/{incomplete_a['id']}", headers=headers)
    assert carried.json()["sprint_id"] == s2["id"]
    # Backlog issue has no sprint
    backlog = await client.get(f"/api/issues/{incomplete_b['id']}", headers=headers)
    assert backlog.json()["sprint_id"] is None

    assert any(e["type"] == "sprint_updated" for e in events)


async def test_only_one_active_sprint(client, project):
    headers = project["headers"]
    s1 = (await client.post(
        f"/api/projects/{project['id']}/sprints", json={"name": "S1"}, headers=headers
    )).json()
    s2 = (await client.post(
        f"/api/projects/{project['id']}/sprints", json={"name": "S2"}, headers=headers
    )).json()
    assert (await client.post(f"/api/sprints/{s1['id']}/start", headers=headers)).status_code == 200
    # Second start should conflict
    resp = await client.post(f"/api/sprints/{s2['id']}/start", headers=headers)
    assert resp.status_code == 409
