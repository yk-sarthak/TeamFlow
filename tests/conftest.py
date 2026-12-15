import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://teamflow:teamflow@localhost:5432/teamflow_test"
)
os.environ["DATABASE_URL"] = TEST_DB_URL  # must be set before the app is imported
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("ARGON2_TIME_COST", "1")  # cheap hashing in tests only
os.environ.setdefault("ARGON2_MEMORY_COST", "1024")

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "s3cure-password"


def _alembic(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"db_url={TEST_DB_URL}", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Build the schema from migrations (not create_all), proving they apply from empty."""
    _alembic("downgrade", "base")
    _alembic("upgrade", "head")
    yield


@pytest_asyncio.fixture(scope="session")
async def engine(migrated_database):
    eng = create_async_engine(TEST_DB_URL)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db(engine):
    """Each test runs inside one outer transaction that is rolled back at the end.

    Services call session.commit(); with join_transaction_mode="create_savepoint" those
    commits only release a SAVEPOINT, so nothing ever reaches the real database.
    """
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


@pytest_asyncio.fixture
async def client(db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@dataclass
class TestUser:
    id: str
    email: str
    headers: dict[str, str]
    refresh_token: str


@pytest_asyncio.fixture
async def user_factory(client):
    async def make(name: str | None = None) -> TestUser:
        email = f"{name or 'user'}-{uuid.uuid4().hex[:8]}@example.com"
        r = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": PASSWORD, "full_name": (name or "User").title()},
        )
        assert r.status_code == 201, r.text
        user_id = r.json()["id"]
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        tokens = r.json()
        return TestUser(
            id=user_id,
            email=email,
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            refresh_token=tokens["refresh_token"],
        )

    return make


@dataclass
class OrgSetup:
    org_id: str
    users: dict[str, TestUser]  # owner, admin, member, viewer, outsider
    project_id: str


@pytest_asyncio.fixture
async def org(client, user_factory) -> OrgSetup:
    """An organization with one user per role, a project, and an outsider in another org."""
    users = {role: await user_factory(role) for role in ("owner", "admin", "member", "viewer")}
    users["outsider"] = await user_factory("outsider")

    r = await client.post(
        "/api/v1/orgs", json={"name": "Acme Corp"}, headers=users["owner"].headers
    )
    assert r.status_code == 201, r.text
    org_id = r.json()["id"]
    for role in ("admin", "member", "viewer"):
        r = await client.post(
            f"/api/v1/orgs/{org_id}/members",
            json={"email": users[role].email, "role": role},
            headers=users["owner"].headers,
        )
        assert r.status_code == 201, r.text

    # The outsider owns a different organization.
    r = await client.post(
        "/api/v1/orgs", json={"name": "Other Inc"}, headers=users["outsider"].headers
    )
    assert r.status_code == 201

    r = await client.post(
        f"/api/v1/orgs/{org_id}/projects",
        json={"name": "Website", "description": "Marketing site"},
        headers=users["owner"].headers,
    )
    assert r.status_code == 201, r.text
    return OrgSetup(org_id=org_id, users=users, project_id=r.json()["id"])


@pytest_asyncio.fixture
async def make_task(client, org):
    async def make(as_role: str = "member", **fields) -> dict:
        payload = {"title": "A task", **fields}
        r = await client.post(
            f"/api/v1/projects/{org.project_id}/tasks",
            json=payload,
            headers=org.users[as_role].headers,
        )
        assert r.status_code == 201, r.text
        return r.json()

    return make
