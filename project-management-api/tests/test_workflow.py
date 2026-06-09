from __future__ import annotations


async def _create_issue(client, project, **overrides):
    payload = {"type": "task", "title": "Workflow issue", "priority": "medium"}
    payload.update(overrides)
    resp = await client.post(
        f"/api/projects/{project['id']}/issues", json=payload, headers=project["headers"]
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_valid_transition(client, project, events):
    issue = await _create_issue(client, project)
    # To Do -> In Progress is allowed
    resp = await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["In Progress"]},
        headers=project["headers"],
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status_id"] == project["statuses"]["In Progress"]
    assert any(e["type"] == "issue_moved" for e in events)


async def test_invalid_transition_returns_422_with_allowed(client, project):
    issue = await _create_issue(client, project)
    # To Do -> Done directly is NOT allowed
    resp = await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["Done"]},
        headers=project["headers"],
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["error"] == "Transition not allowed"
    allowed = body["detail"]["allowed_transitions"]
    names = {a["name"] for a in allowed}
    assert "In Progress" in names
    assert "Done" not in names


async def test_validation_hook_required_field(client, project):
    """In Progress -> In Review requires an assignee (validation hook)."""
    issue = await _create_issue(client, project)
    # move to In Progress first
    await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["In Progress"]},
        headers=project["headers"],
    )
    # No assignee yet -> blocked
    resp = await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["In Review"]},
        headers=project["headers"],
    )
    assert resp.status_code == 422
    assert "missing_fields" in resp.json()["detail"]
    assert "assignee_id" in resp.json()["detail"]["missing_fields"]

    # Assign someone then retry -> allowed
    fresh = await client.get(f"/api/issues/{issue['id']}", headers=project["headers"])
    version = fresh.json()["version"]
    await client.patch(
        f"/api/issues/{issue['id']}",
        json={"version": version, "assignee_id": project["owner"]["user_id"]},
        headers=project["headers"],
    )
    resp = await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": project["statuses"]["In Review"]},
        headers=project["headers"],
    )
    assert resp.status_code == 200, resp.text


async def test_automatic_action_assign_reviewer(client, project, auth):
    """A transition with an assign_reviewer action sets the assignee."""
    reviewer = await auth("Reviewer")

    # Define a brand-new status + transition with an assign_reviewer action
    new_status = await client.post(
        f"/api/projects/{project['id']}/workflow/statuses",
        json={"name": "QA", "category": "in_progress", "position": 5},
        headers=project["headers"],
    )
    qa_id = new_status.json()["id"]
    await client.post(
        f"/api/projects/{project['id']}/workflow/transitions",
        json={
            "from_status_id": project["statuses"]["To Do"],
            "to_status_id": qa_id,
            "actions": [
                {"action_type": "assign_reviewer", "config": {"reviewer_id": reviewer["user_id"]}}
            ],
        },
        headers=project["headers"],
    )

    issue = await _create_issue(client, project)
    resp = await client.post(
        f"/api/issues/{issue['id']}/transitions",
        json={"to_status_id": qa_id},
        headers=project["headers"],
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["assignee_id"] == reviewer["user_id"]
