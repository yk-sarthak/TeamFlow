# TeamFlow

**Multi-tenant task and team collaboration API** (Trello/Jira-style backend) built with FastAPI, async SQLAlchemy 2.0 and PostgreSQL.

Organizations have members with roles, projects, and tasks. A user can belong to many organizations with a different role in each, and can never see another organization's data.

![CI](https://github.com/yk-sarthak/teamflow/actions/workflows/ci.yml/badge.svg)

| | |
|---|---|
| **Stack** | Python 3.12, FastAPI, PostgreSQL 16, SQLAlchemy 2.0 (async, asyncpg), Alembic, Pydantic v2, PyJWT, Argon2 |
| **Tooling** | Docker / Docker Compose, pytest + httpx, GitHub Actions, Ruff |
| **Size** | 9 tables · 5 staged migrations · 32 REST endpoints + health check · 146 tests · 99% coverage |
| **Live docs** | `https://<your-app>.up.railway.app/docs` *(add after deploying)* |

---

## Features

- **Auth:** register/login with Argon2id password hashing; 15-minute JWT access tokens; 7-day refresh tokens that are **rotated on every use**, stored only as SHA-256 hashes, and **revoked as a family if a used token is replayed** (theft detection). Changing your password signs out every other session.
- **Multi-tenancy + RBAC:** owner / admin / member / viewer roles per organization, enforced by a single `authorize()` dependency. Outsiders get `404`, not `403`, so they can't even confirm an ID exists.
- **Projects & tasks:** archive, soft delete, assignees (must belong to the same org), comments with author-or-admin delete rules.
- **Querying:** filter by status (multi), priority, assignee, due date; full-text search (GIN index) plus partial title match; sort by any whitelisted field with `-` for descending; pagination capped at 100.
- **Per-project stats:** tasks by status, overdue count and completion rate in **one aggregate query**.
- **Audit log:** every write records an `activity_logs` row with a JSONB before/after diff, **in the same transaction** as the change, so the log can never disagree with the data.
- **Production habits:** consistent error envelope, request-ID middleware, structured JSON logs, CORS allow-list, non-root multi-stage Docker image, CI with lint + migration drift check + tests.

## Architecture

```
app/
  api/v1/      HTTP only: parse request, call a service, return a response model
  schemas/     Pydantic request/response models
  services/    Business rules: permissions, activity logging, state changes, transactions
  crud/        Database queries only, no business logic
  models/      SQLAlchemy 2.0 ORM tables
  core/        config, security (hashing, JWT), dependencies, exceptions, logging
  db/          async engine, session dependency, declarative base
alembic/       5 versioned migrations, async env.py
tests/         146 tests incl. a 95-case role x endpoint permission matrix
```

Request flow: **router → service → crud → Postgres**. Routers never touch the database and crud never checks permissions, so business rules can be tested without HTTP.

## Data model

```mermaid
erDiagram
    users ||--o{ memberships : has
    organizations ||--o{ memberships : has
    organizations ||--o{ projects : owns
    projects ||--o{ tasks : contains
    tasks ||--o{ comments : has
    tasks }o--o{ users : "task_assignees"
    organizations ||--o{ activity_logs : records
    users ||--o{ refresh_tokens : holds

    users { uuid id PK
        varchar email UK
        varchar hashed_password
        varchar full_name
        bool is_active }
    organizations { uuid id PK
        varchar name
        varchar slug UK }
    memberships { uuid id PK
        uuid user_id FK
        uuid organization_id FK
        enum role "owner|admin|member|viewer" }
    projects { uuid id PK
        uuid organization_id FK
        varchar name "unique per org among live rows"
        bool is_archived
        timestamptz deleted_at }
    tasks { uuid id PK
        uuid project_id FK
        varchar title
        enum status "todo|in_progress|in_review|done"
        enum priority "low|medium|high|urgent"
        date due_date
        timestamptz deleted_at }
    comments { uuid id PK
        uuid task_id FK
        uuid author_id FK
        text body
        timestamptz deleted_at }
    activity_logs { uuid id PK
        uuid organization_id FK
        uuid actor_id FK
        varchar entity_type
        varchar action
        jsonb changes }
    refresh_tokens { uuid id PK
        uuid user_id FK
        varchar token_hash UK
        timestamptz expires_at
        timestamptz revoked_at }
```

**Indexes:** `tasks(project_id, status)` for board views (also serves plain `project_id` lookups), `tasks(due_date)` for overdue queries, a GIN full-text index on title + description, `memberships(user_id)`, `activity_logs(organization_id, created_at DESC)` for the feed, and a **partial unique index** `projects(organization_id, name) WHERE deleted_at IS NULL` so a soft-deleted project's name can be reused.

## Quick start

```bash
cp .env.example .env            # set SECRET_KEY
docker compose up --build       # Postgres + API with migrations applied
docker compose exec api python -m app.seed   # optional demo data
open http://localhost:8000/docs
```

Without Docker:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

Demo logins after seeding: `owner@teamflow.dev`, `admin@teamflow.dev`, `member@teamflow.dev`, `viewer@teamflow.dev`; password `demo-password`.

## API

All routes are under `/api/v1`. Everything except register, login and refresh needs `Authorization: Bearer <access_token>`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/refresh` · `POST /auth/logout` |
| Me | `GET /users/me` · `PATCH /users/me` |
| Orgs | `POST /orgs` · `GET /orgs` · `GET/PATCH/DELETE /orgs/{org_id}` |
| Members | `GET/POST /orgs/{org_id}/members` · `PATCH/DELETE /orgs/{org_id}/members/{user_id}` |
| Projects | `POST/GET /orgs/{org_id}/projects` · `GET/PATCH/DELETE /projects/{id}` · `GET /projects/{id}/stats` |
| Tasks | `POST/GET /projects/{id}/tasks` · `GET/PATCH/DELETE /tasks/{id}` · `PUT/DELETE /tasks/{id}/assignees/{user_id}` |
| Comments | `POST/GET /tasks/{id}/comments` · `DELETE /comments/{id}` |
| Activity | `GET /orgs/{org_id}/activity` |
| Ops | `GET /health` |

### Try it with curl

```bash
BASE=http://localhost:8000/api/v1
curl -s -X POST $BASE/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"s3cure-pass","full_name":"Me"}'
TOKEN=$(curl -s -X POST $BASE/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"s3cure-pass"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
ORG=$(curl -s -X POST $BASE/orgs -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"Acme"}' | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')
PROJ=$(curl -s -X POST $BASE/orgs/$ORG/projects -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"Website"}' | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -X POST $BASE/projects/$PROJ/tasks -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"title":"Fix login bug","priority":"urgent","due_date":"2026-12-31"}'
curl -s "$BASE/projects/$PROJ/tasks?status=todo,in_progress&sort=-priority&q=login&page_size=20" \
  -H "Authorization: Bearer $TOKEN"
```

Response shapes:

```json
{ "items": [ ... ], "total": 124, "page": 1, "page_size": 20 }
{ "error": { "code": "forbidden", "message": "You do not have permission to perform this action" } }
```

Status codes: `201` create, `204` delete, `400` business-rule violation, `401` unauthenticated, `403` wrong role, `404` not found or other tenant, `409` conflict, `422` validation.

## Testing

```bash
createdb teamflow_test        # or use the compose Postgres
pytest --cov
```

- Tests run against **real Postgres**; the schema is built by running the Alembic migrations (downgrade to base, then upgrade to head), not `create_all`.
- Each test runs inside a transaction that is rolled back; services' `commit()` calls only release a SAVEPOINT (`join_transaction_mode="create_savepoint"`), so tests are isolated and fast.
- `tests/test_permissions.py` is a parametrized **role x endpoint matrix**: 19 endpoints x 5 roles (owner, admin, member, viewer, outsider) = 95 cases.
- CI also runs `alembic check` to fail the build if models and migrations drift apart.

## Performance notes

Measured locally on 50,008 seeded tasks (`python -m app.seed --bulk 50000`):

- **Board query** (`project_id + status`, newest first, limit 20): `EXPLAIN ANALYZE` goes from a **Seq Scan (~7.2 ms)** to a **Bitmap Index Scan on `ix_tasks_project_status` (~4.5 ms)**. The gap widens as the table grows, since a seq scan is O(table) and the index scan is O(matching rows).
- **No N+1:** listing tasks issues **6 SQL statements whether the page has 10 or 100 tasks**. Assignees for the whole page are loaded with one `selectinload` query. Relationships are declared `lazy="raise"`, so an accidental lazy load fails loudly in development instead of silently adding queries.

## Deployment (Railway)

1. Create a Railway project, add the PostgreSQL plugin, connect this repo (it builds the Dockerfile).
2. Set `DATABASE_URL` (a plain `postgres://` URL is fine; it's converted to `postgresql+asyncpg://`), `SECRET_KEY` (32+ chars), `ENVIRONMENT=production`, `CORS_ORIGINS`.
3. The container runs `alembic upgrade head` and then `uvicorn` on `$PORT`.
4. Check `/health` and `/docs`, then put the URL at the top of this README.

## Design decisions

- **Async end to end:** `create_async_engine` + asyncpg, one `AsyncSession` per request via a dependency. Argon2 runs in a thread pool so it doesn't block the event loop.
- **404 for other tenants:** the membership lookup is the tenant boundary; non-members can't tell "doesn't exist" from "not yours".
- **Refresh tokens stored hashed and rotated:** a leaked database can't be replayed, and reuse of an old token revokes every session for that user.
- **Soft deletes** on projects, tasks and comments; queries filter `deleted_at IS NULL`. The trade-off is uniqueness, solved with a partial unique index.
- **UUID primary keys** so IDs can't be guessed or enumerated.
- **Audit log in the same transaction** as the change it describes.
- **Last-owner protection:** an organization always keeps at least one owner; ownership is transferred by promoting someone else first.

## Roadmap

- Redis: cache project stats for 60 s, rate-limit login attempts
- Celery: daily due-soon reminder emails
- WebSockets: live task updates per project
- S3 file attachments with presigned URLs
