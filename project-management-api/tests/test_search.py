from __future__ import annotations


async def _mk(client, project, title, description="", priority="medium", labels=None, status="To Do"):
    resp = await client.post(
        f"/api/projects/{project['id']}/issues",
        json={
            "type": "story",
            "title": title,
            "description": description,
            "priority": priority,
            "labels": labels or [],
            "status_id": project["statuses"][status],
        },
        headers=project["headers"],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_full_text_search_title_and_description(client, project):
    await _mk(client, project, "Implement OAuth login", "Use OAuth 2.0 authorization code flow")
    await _mk(client, project, "Fix pagination bug", "Cursor pagination off by one")

    resp = await client.get(
        "/api/search", params={"q": "oauth", "project_id": project["id"]}, headers=project["headers"]
    )
    assert resp.status_code == 200, resp.text
    titles = [i["title"] for i in resp.json()["items"]]
    assert "Implement OAuth login" in titles
    assert "Fix pagination bug" not in titles


async def test_search_includes_comment_text(client, project):
    issue = await _mk(client, project, "Plain title", "plain body")
    # The search term only appears in a comment
    await client.post(
        f"/api/issues/{issue['id']}/comments",
        json={"content": "this relates to kubernetes deployment"},
        headers=project["headers"],
    )
    resp = await client.get(
        "/api/search", params={"q": "kubernetes", "project_id": project["id"]}, headers=project["headers"]
    )
    assert resp.status_code == 200
    ids = [i["id"] for i in resp.json()["items"]]
    assert issue["id"] in ids


async def test_structured_filters_and_priority_gte(client, project):
    await _mk(client, project, "Low item", priority="low", labels=["frontend"])
    await _mk(client, project, "High item", priority="high", labels=["backend"])
    await _mk(client, project, "Highest item", priority="highest", labels=["backend"])

    # priority >= high should match High + Highest
    resp = await client.get(
        "/api/search",
        params={"project_id": project["id"], "priority_gte": "high"},
        headers=project["headers"],
    )
    assert resp.status_code == 200
    titles = {i["title"] for i in resp.json()["items"]}
    assert {"High item", "Highest item"} <= titles
    assert "Low item" not in titles

    # label filter
    resp = await client.get(
        "/api/search",
        params={"project_id": project["id"], "label": "frontend"},
        headers=project["headers"],
    )
    titles = {i["title"] for i in resp.json()["items"]}
    assert titles == {"Low item"}


async def test_cursor_pagination(client, project):
    for i in range(5):
        await _mk(client, project, f"Paginated {i}")

    first = await client.get(
        "/api/search",
        params={"project_id": project["id"], "limit": 2},
        headers=project["headers"],
    )
    assert first.status_code == 200
    body = first.json()
    assert len(body["items"]) == 2
    assert body["has_more"] is True
    assert body["next_cursor"]

    second = await client.get(
        "/api/search",
        params={"project_id": project["id"], "limit": 2, "cursor": body["next_cursor"]},
        headers=project["headers"],
    )
    assert second.status_code == 200
    # No overlap between pages
    first_ids = {i["id"] for i in body["items"]}
    second_ids = {i["id"] for i in second.json()["items"]}
    assert first_ids.isdisjoint(second_ids)
