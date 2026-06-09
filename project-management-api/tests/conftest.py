from __future__ import annotations

import asyncio
import uuid

import pytest
import pytest_asyncio
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient

import app.models  # noqa: F401  (populate metadata)
from app.core.database import Base, engine
from app.core.fts import CREATE_STATEMENTS, DROP_STATEMENTS
from app.main import app
from app.websockets import manager as manager_mod


@pytest.fixture(scope="session")
def event_loop():
    """Session-scoped loop so the shared async engine isn't rebound per test."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    """Create the schema + FTS triggers once per test session.

    The whole suite is skipped if PostgreSQL is not reachable.
    """
    try:
        conn = await engine.connect()
        await conn.close()
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"PostgreSQL not available for tests: {exc}", allow_module_level=True)

    # Clean slate: drop any leftovers from a previous (possibly aborted) run.
    async with engine.begin() as conn:
        for stmt in DROP_STATEMENTS:
            await conn.execute(sa.text(stmt))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        for stmt in CREATE_STATEMENTS:
            await conn.execute(sa.text(stmt))
    yield
    async with engine.begin() as conn:
        for stmt in DROP_STATEMENTS:
            await conn.execute(sa.text(stmt))
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture(autouse=True)
def events(monkeypatch):
    """Capture broadcast events without requiring a live Redis instance.

    Autouse so every test runs without a real Redis; tests that want to assert
    on emitted events simply declare the ``events`` parameter to get the list.
    """
    captured: list[dict] = []

    async def fake_publish(project_id, event, *, persist=True):
        captured.append({**event})
        return event

    monkeypatch.setattr(manager_mod.manager, "publish", fake_publish)
    return captured


@pytest_asyncio.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture()
async def auth(client):
    async def _make(display_name: str = "Test User"):
        email = f"user_{uuid.uuid4().hex[:10]}@example.com"
        resp = await client.post(
            "/api/auth/register",
            json={"email": email, "display_name": display_name, "password": "password123"},
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        return {
            "headers": {"Authorization": f"Bearer {data['access_token']}"},
            "user_id": data["user"]["id"],
            "token": data["access_token"],
            "email": email,
        }

    return _make


@pytest_asyncio.fixture()
async def project(client, auth):
    """Create a project with the default workflow; return ids + status map."""
    owner = await auth("Owner")
    key = "P" + uuid.uuid4().hex[:6].upper()
    resp = await client.post(
        "/api/projects",
        json={"key": key, "name": "Test Project"},
        headers=owner["headers"],
    )
    assert resp.status_code == 201, resp.text
    project_id = resp.json()["id"]

    wf = await client.get(f"/api/projects/{project_id}/workflow", headers=owner["headers"])
    statuses = {s["name"]: s["id"] for s in wf.json()["statuses"]}
    return {
        "id": project_id,
        "owner": owner,
        "statuses": statuses,
        "headers": owner["headers"],
    }
