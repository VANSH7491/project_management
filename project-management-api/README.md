# Project Management API (Jira-like)

A production-style backend for a project management platform: projects, a
configurable workflow engine, issues with optimistic locking, sprints with
carry-over, threaded comments with @mentions, an activity feed, in-app
notifications, full-text + structured search, and real-time board updates over
WebSockets.

Built with **FastAPI + async SQLAlchemy 2.0 + PostgreSQL + Redis**.

---

## Table of Contents
1. [Quick Start](#quick-start)
2. [Architecture Overview](#architecture-overview)
3. [Architecture Decisions](#architecture-decisions)
4. [Data Model (ERD)](#data-model-erd)
5. [API Reference](#api-reference)
6. [WebSocket Guide](#websocket-guide)
7. [Key Scenarios](#key-scenarios)
8. [Testing](#testing)
9. [Trade-offs & What's Next](#trade-offs--whats-next)

---

## Quick Start

### Prerequisites
- Docker + Docker Compose

### Run with Docker
```bash
cp .env.example .env          # adjust SECRET_KEY for anything non-local
docker compose up --build
```
This starts four pieces of infrastructure:
- **app** – FastAPI on `http://localhost:8000`
- **db** – PostgreSQL 15 (healthcheck gated)
- **redis** – Redis 7 (healthcheck gated)

On startup the app container runs `alembic upgrade head` automatically (see
`scripts/entrypoint.sh`), so the schema and full-text-search triggers are
created before the server accepts traffic.

### Seed demo data
```bash
docker compose exec app python -m scripts.seed
```
Or set `SEED_ON_START=true` in `.env` to seed automatically on first boot.

The seed creates 3 users (password `password123`), a `DEMO` project with the
default `To Do → In Progress → In Review → Done` workflow, two sprints (one
completed, one active), 10 issues across epics/stories/tasks/bugs, plus sample
comments and activity.

### Explore the API
- **Swagger UI:** http://localhost:8000/docs
- **ReDoc:** http://localhost:8000/redoc
- **Health:** http://localhost:8000/health

### Auth flow
```bash
# Register (returns a JWT)
curl -X POST localhost:8000/api/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","display_name":"Me","password":"password123"}'

# Use the token
curl localhost:8000/api/projects -H "Authorization: Bearer <token>"
```

---

## Architecture Overview

```
            ┌──────────────┐     WebSocket (board room)     ┌──────────────┐
 Clients ──▶│   FastAPI    │◀──────────────────────────────│   FastAPI    │  (N instances)
            │   app pod    │                                │   app pod    │
            └──────┬───────┘                                └──────┬───────┘
                   │  async SQLAlchemy                             │
                   ▼                                               ▼
            ┌──────────────┐                                ┌──────────────┐
            │ PostgreSQL   │   tsvector FTS, JSONB, arrays  │    Redis     │  pub/sub + presence
            └──────────────┘                                │  + replay    │  + event buffer
                                                            └──────────────┘
```

**Layering (routes stay thin):**
- `api/routes/*` – HTTP endpoints: validation, auth, calling services/repos, mapping errors to HTTP.
- `services/*` – business logic: workflow engine, sprint lifecycle, notifications, activity, search.
- `repositories/*` – data access (generic `BaseRepository` + a specialised `IssueRepository`).
- `models/*` – SQLAlchemy ORM tables.
- `schemas/*` – Pydantic v2 request/response models.
- `websockets/*` – Redis-backed connection manager + event definitions.

All database access is **async** end-to-end (asyncpg driver, async sessions).

---

## Architecture Decisions

**Why FastAPI?** Native async (critical for a websocket + DB-heavy workload),
first-class Pydantic v2 validation, and auto-generated OpenAPI/Swagger docs that
satisfy the "API docs" deliverable for free.

**Why PostgreSQL full-text search instead of Elasticsearch?** For a single
workspace at ~500 concurrent users, Postgres `tsvector`/`tsquery` with a GIN
index comfortably handles title/description/comment search without operating a
second datastore, keeping the system consistent (no sync lag between the
primary DB and a search index) and the ops surface small. A DB trigger keeps
`issues.search_vector` current — including aggregated comment text — so search
results never go stale. Elasticsearch becomes worth it at much larger scale or
for advanced relevance/aggregation needs; that's called out in *What's Next*.

**Why Redis pub/sub for WebSockets?** WebSocket connections are sticky to one
app instance, but board updates can originate on any instance. Publishing every
board mutation to a Redis channel (`board:{project_id}`) and having each
instance subscribe lets the system **scale horizontally** — any client receives
events regardless of which pod handles its socket or which pod made the change.
Redis also stores presence (a per-project hash) and a bounded **replay buffer**
(last 100 events per project) for missed-event recovery on reconnect.

**Why optimistic locking (version column)?** Issue edits are low-contention but
must not silently lose data. A `version` integer + a conditional
`UPDATE ... WHERE id = ? AND version = ?` detects concurrent writes atomically
and returns `409`, avoiding the lock-holding cost of pessimistic locking.

**Why a JSONB `custom_fields` column + a definitions table?** Per-project custom
fields are schema-less by nature; JSONB stores values flexibly while
`custom_field_definitions` records the typed schema (text/number/dropdown/date)
for validation and UI rendering.

---

## Data Model (ERD)

```mermaid
erDiagram
    users ||--o{ projects : owns
    users ||--o{ notifications : receives
    projects ||--o{ workflow_statuses : has
    projects ||--o{ workflow_transitions : has
    projects ||--o{ sprints : has
    projects ||--o{ issues : has
    projects ||--o{ custom_field_definitions : defines
    projects ||--o{ activity_log : logs

    workflow_statuses ||--o{ workflow_transitions : "from/to"
    workflow_transitions ||--o{ workflow_actions : triggers
    workflow_statuses ||--o{ issues : "current status"

    sprints ||--o{ issues : contains
    issues ||--o{ issues : "parent (Epic→Story→Sub-task)"
    issues ||--o{ comments : has
    comments ||--o{ comments : "threaded reply"
    issues ||--o{ watchers : watched_by
    users ||--o{ watchers : watches
    issues ||--o{ activity_log : audited_by
    users ||--o{ issues : "assignee / reporter"
    users ||--o{ comments : authors

    users {
        uuid id PK
        string email UK
        string display_name
        string hashed_password
        timestamptz created_at
    }
    projects {
        uuid id PK
        string key UK
        string name
        uuid owner_id FK
        int issue_counter
    }
    workflow_statuses {
        uuid id PK
        uuid project_id FK
        string name
        string category "todo|in_progress|done"
        int position
        string color
    }
    workflow_transitions {
        uuid id PK
        uuid project_id FK
        uuid from_status_id FK
        uuid to_status_id FK
        jsonb required_fields
    }
    workflow_actions {
        uuid id PK
        uuid transition_id FK
        string action_type
        jsonb config
    }
    issues {
        uuid id PK
        string issue_key UK
        uuid project_id FK
        string type "epic|story|task|bug|subtask"
        string title
        text description
        uuid status_id FK
        string priority
        uuid assignee_id FK
        uuid reporter_id FK
        uuid sprint_id FK
        uuid parent_id FK
        int story_points
        string_array labels
        jsonb custom_fields
        int version "optimistic lock"
        tsvector search_vector "GIN"
        timestamptz created_at
        timestamptz updated_at
    }
    sprints {
        uuid id PK
        uuid project_id FK
        string name
        date start_date
        date end_date
        string status "planning|active|completed"
        int velocity
    }
    comments {
        uuid id PK
        uuid issue_id FK
        uuid author_id FK
        text content
        uuid parent_id FK
        uuid_array mentions
    }
    activity_log {
        uuid id PK
        uuid project_id FK
        uuid issue_id FK
        uuid user_id FK
        string event_type
        jsonb old_value
        jsonb new_value
        timestamptz created_at
    }
    notifications {
        uuid id PK
        uuid user_id FK
        string type
        string title
        uuid entity_id
        bool read
    }
    watchers {
        uuid issue_id PK
        uuid user_id PK
    }
    custom_field_definitions {
        uuid id PK
        uuid project_id FK
        string name
        string field_type "text|number|dropdown|date"
        jsonb options
    }
```

| Table | Purpose | Key columns / indexes |
|-------|---------|-----------------------|
| `users` | Accounts | unique `email` |
| `projects` | Workspaces | unique `key`, `issue_counter` (mints `PROJ-123`) |
| `workflow_statuses` | Board columns | `category` (todo/in_progress/done), `position` |
| `workflow_transitions` | Allowed status moves | unique `(from_status_id,to_status_id)`, `required_fields` JSONB |
| `workflow_actions` | Automatic actions | `action_type`, `config` JSONB |
| `issues` | Work items | `issue_key`, `version` (locking), `search_vector` (GIN), `labels` (GIN), `custom_fields` JSONB; indexes on status/priority/assignee/sprint/created_at |
| `sprints` | Iterations | `status` (planning/active/completed), `velocity` |
| `comments` | Threaded discussion | `parent_id`, `mentions` (uuid[]) |
| `activity_log` | Audit trail | `event_type`, `old_value`/`new_value` JSONB, `(project_id,created_at)` index |
| `notifications` | In-app inbox | `(user_id, read)` index |
| `watchers` | Subscriptions | composite PK `(issue_id, user_id)` |
| `custom_field_definitions` | Per-project field schema | `field_type`, `options` JSONB |

Every issue mutation (create/update/transition/delete) and sprint/comment event
writes an `activity_log` row, giving a full audit trail.

---

## API Reference

All endpoints are under `/api` and require `Authorization: Bearer <token>`
except `auth/register` and `auth/login`. Errors use a structured shape:
```json
{ "error": "human message", "detail": { "...": "context" } }
```

### Auth
| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/register` | Create account, returns JWT + user |
| POST | `/api/auth/login` | Login, returns JWT + user |
| GET | `/api/auth/me` | Current user |

### Projects
| Method | Path | Description |
|---|---|---|
| POST | `/api/projects` | Create project (auto-creates default workflow) |
| GET | `/api/projects` | List projects |
| GET | `/api/projects/{id}` | Get project |
| GET | `/api/projects/{id}/board` | Board state grouped by status column |
| GET | `/api/projects/{id}/activity` | Paginated, filterable activity feed |
| POST/GET | `/api/projects/{id}/custom-fields` | Manage per-project custom fields |

### Workflow
| Method | Path | Description |
|---|---|---|
| GET | `/api/projects/{id}/workflow` | Statuses + transitions (+actions) |
| POST | `/api/projects/{id}/workflow/statuses` | Create a status column |
| POST | `/api/projects/{id}/workflow/transitions` | Define an allowed transition (+ actions / required fields) |

### Issues
| Method | Path | Description |
|---|---|---|
| POST | `/api/projects/{id}/issues` | Create issue |
| GET | `/api/projects/{id}/issues` | List with filters: `status_id, assignee_id, priority, sprint_id, type, backlog` |
| GET | `/api/issues/{id}` | Issue detail (assignee/reporter/watchers) |
| PATCH | `/api/issues/{id}` | Update fields (**requires `version`**, optimistic locking) |
| DELETE | `/api/issues/{id}` | Delete issue |
| POST | `/api/issues/{id}/transitions` | Workflow transition (validated) |
| POST/DELETE | `/api/issues/{id}/watchers` | Watch / unwatch |
| GET | `/api/issues/{id}/comments` | List comments |
| POST | `/api/issues/{id}/comments` | Add comment (@mentions parsed) |
| GET | `/api/issues/{id}/activity` | Per-issue activity |

**Create issue** request:
```json
{ "type": "story", "title": "Add OAuth login", "priority": "high",
  "assignee_id": "<uuid>", "story_points": 5, "labels": ["auth"] }
```

**Update issue (optimistic locking)** — `version` is required:
```json
{ "version": 3, "priority": "high", "assignee_id": "<uuid>" }
```
Stale `version` → `409`:
```json
{ "error": "Issue was modified by another user",
  "detail": { "expected_version": 3, "current_version": 4 } }
```

**Transition** request `POST /api/issues/{id}/transitions`:
```json
{ "to_status_id": "<uuid>" }
```
Disallowed → `422`:
```json
{ "error": "Transition not allowed",
  "detail": { "allowed_transitions": [ { "to_status_id": "<uuid>", "name": "In Progress" } ] } }
```

### Sprints
| Method | Path | Description |
|---|---|---|
| POST | `/api/projects/{id}/sprints` | Create sprint |
| GET | `/api/projects/{id}/sprints` | List sprints |
| GET | `/api/sprints/{id}` | Get sprint |
| GET | `/api/sprints/{id}/incomplete` | Incomplete (non-done) issues + points |
| POST | `/api/sprints/{id}/start` | Start (only one active per project) |
| POST | `/api/sprints/{id}/complete` | Complete with carry-over + velocity |
| PATCH | `/api/sprints/{id}/issues` | Move issues in/out of sprint |

**Complete sprint** request:
```json
{ "carry_over_issue_ids": ["<uuid>"], "target_sprint_id": "<uuid-or-null>" }
```
Response includes computed `velocity`, completed count, and which issues were
carried over vs. sent to backlog.

### Comments
`PATCH /api/comments/{id}` and `DELETE /api/comments/{id}` (author only).

### Search
`GET /api/search?q=text&status=<status_id>&assignee=<user_id>&priority=&priority_gte=high&label=&sprint_id=&project_id=&type=&cursor=&limit=20`
- `q` → full-text over title + description + comments.
- Structured filters combine with AND; `priority_gte` implements `priority >= High`.
- Cursor pagination: response `next_cursor` is an opaque base64 of `(created_at, id)`.

### Notifications
| Method | Path | Description |
|---|---|---|
| GET | `/api/notifications?unread_only=&limit=&offset=` | Paginated inbox |
| PATCH | `/api/notifications/{id}/read` | Mark one read |
| PATCH | `/api/notifications/read-all` | Mark all read |

---

## WebSocket Guide

Connect to a project board:
```
ws://localhost:8000/ws/board/{project_id}?token=<JWT>[&last_event_id=<N>]
```

On connect the server:
1. Authenticates the JWT (closes with code `4401` if invalid).
2. Joins the `board:{project_id}` room and records presence.
3. Replays any events with `id > last_event_id` from the per-project buffer
   (each replayed frame has `"replay": true`).
4. Broadcasts a `presence_update` to everyone on the board.

**Event frame shape** (JSON text):
```json
{ "type": "issue_moved", "project_id": "<uuid>", "id": 42,
  "payload": { "issue_id": "<uuid>", "from_status": "To Do", "to_status": "In Progress", "version": 2 } }
```

**Event types:** `issue_created`, `issue_updated`, `issue_moved`,
`comment_added`, `sprint_updated`, `presence_update`.

**Reconnection / missed events:** the client remembers the highest `id` it saw
and reconnects with `?last_event_id=<id>`; the server replays the gap (up to the
last 100 events per project). On disconnect, presence is updated and rebroadcast.

Browser example:
```js
const ws = new WebSocket(`ws://localhost:8000/ws/board/${projectId}?token=${jwt}`);
ws.onmessage = (e) => {
  const ev = JSON.parse(e.data);
  if (ev.type === "issue_moved") applyMove(ev.payload);
  // remember ev.id for reconnection
};
```

---

## Key Scenarios

**Scenario 1 — Concurrent updates:** Each issue carries a `version`. Updates use
an atomic `UPDATE ... WHERE version = ?`; the loser gets `409` with the current
version, refetches, and retries — no lost writes. Both clients then receive an
`issue_updated` event. (See `tests/test_concurrency.py`.)

**Scenario 2 — Sprint completion with carry-over:** `complete_sprint` computes
velocity from done-category issues, moves selected incomplete issues to a target
sprint, sends the rest to backlog, and logs the move to the audit trail.
(See `tests/test_sprint.py`.)

**Scenario 3 — Workflow violation:** Moving `To Do → Done` directly returns
`422` with the list of allowed transitions from the current status. Required
fields (e.g. assignee before `In Review`) are enforced as validation hooks.
(See `tests/test_workflow.py`.)

---

## Testing

Tests are integration-style (real Postgres) and use httpx against the ASGI app.
Broadcast events are captured in-process, so **Redis is not required** to run
them.

```bash
# With the compose stack running:
docker compose exec app pytest -q

# Or locally (needs a reachable PostgreSQL via DATABASE_URL):
pip install -r requirements.txt
pytest -q
```
Covered: valid/invalid transitions (422), automatic actions, validation hooks,
sprint completion + carry-over + velocity, concurrent-update conflict (409),
board event broadcasting, and full-text + structured + cursor-paginated search.

---

## Trade-offs & What's Next

**Optimized for:** correctness of the workflow/concurrency/sprint scenarios,
clean layering (thin routes → services → repositories), horizontal scalability
of real-time updates, and a self-contained `docker compose up` experience.

**Conscious trade-offs:**
- **Postgres FTS over Elasticsearch** — simpler ops, strong consistency; less
  advanced relevance ranking and analytics.
- **Optimistic over pessimistic locking** — great for low contention; high
  contention on a single hot issue would see more retries.
- **Project membership is open** — any authenticated user can act on any
  project; a real deployment needs per-project roles/RBAC.

**With more time:**
- Per-project membership + role-based authorization.
- Rate limiting and request idempotency keys.
- Outbox pattern for guaranteed event delivery (today a broadcast failure is
  best-effort and never blocks the DB write).
- Configurable validation hooks/actions beyond the built-in set.
- Elasticsearch/OpenSearch option for advanced search and relevance.
- Observability: structured logging, metrics, tracing.
