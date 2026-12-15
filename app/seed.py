"""Seed demo data: `python -m app.seed` (add `--bulk 50000` for a large dataset to EXPLAIN against).

Creates four users (password: demo-password), one organization with every role, two projects,
and a set of realistic tasks with assignees and comments. Safe to re-run: it exits early if the
demo organization already exists.
"""

import argparse
import asyncio
import random
from datetime import date, timedelta

from sqlalchemy import insert, select

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models import (
    Comment,
    Membership,
    Organization,
    Project,
    Role,
    Task,
    TaskPriority,
    TaskStatus,
    User,
    task_assignees,
)

DEMO_PASSWORD = "demo-password"
USERS = [
    ("owner@teamflow.dev", "Olivia Owner", Role.owner),
    ("admin@teamflow.dev", "Arjun Admin", Role.admin),
    ("member@teamflow.dev", "Meera Member", Role.member),
    ("viewer@teamflow.dev", "Vikram Viewer", Role.viewer),
]
TASKS = [
    ("Set up CI pipeline", "GitHub Actions with lint, tests and Docker build", "done", "high"),
    ("Design login page", "Wireframes for login and signup", "done", "medium"),
    ("Implement JWT refresh", "Rotate refresh tokens and detect reuse", "in_review", "urgent"),
    ("Write API docs", "Document every endpoint with examples", "in_progress", "medium"),
    ("Fix pagination bug", "page_size above 100 should be rejected", "todo", "high"),
    ("Add activity feed", "Audit log with JSONB diffs", "in_progress", "high"),
    ("Load test task list", "Benchmark filters with 50k tasks", "todo", "low"),
    ("Onboarding email copy", None, "todo", "low"),
]


async def seed(bulk: int) -> None:
    async with SessionLocal() as db:
        if await db.scalar(select(Organization).where(Organization.slug == "teamflow-demo")):
            print("Demo data already present; nothing to do.")
            return

        pw = await hash_password(DEMO_PASSWORD)
        users = [User(email=e, full_name=n, hashed_password=pw) for e, n, _ in USERS]
        db.add_all(users)
        await db.flush()

        org = Organization(name="TeamFlow Demo", slug="teamflow-demo", created_by=users[0].id)
        db.add(org)
        await db.flush()
        db.add_all(
            Membership(user_id=u.id, organization_id=org.id, role=r)
            for u, (_, _, r) in zip(users, USERS, strict=True)
        )

        web = Project(organization_id=org.id, name="Website Relaunch", description="Q1 relaunch")
        api = Project(organization_id=org.id, name="Public API", description="v1 of the API")
        db.add_all([web, api])
        await db.flush()

        today = date.today()
        for i, (title, desc, status, prio) in enumerate(TASKS):
            t = Task(
                project_id=api.id if i % 2 else web.id,
                title=title,
                description=desc,
                status=TaskStatus(status),
                priority=TaskPriority(prio),
                due_date=today + timedelta(days=i * 3 - 6),
                created_by=users[i % 3].id,
            )
            db.add(t)
            await db.flush()
            await db.execute(insert(task_assignees).values(task_id=t.id, user_id=users[2].id))
            db.add(Comment(task_id=t.id, author_id=users[1].id, body=f"Tracking: {title}"))

        if bulk:
            rng = random.Random(42)
            statuses, prios = list(TaskStatus), list(TaskPriority)
            rows = [
                {
                    "project_id": rng.choice([web.id, api.id]),
                    "title": f"Generated task {n}",
                    "description": rng.choice(["login flow", "billing", "search", None]),
                    "status": rng.choice(statuses),
                    "priority": rng.choice(prios),
                    "due_date": today + timedelta(days=rng.randint(-60, 120)),
                    "created_by": users[0].id,
                }
                for n in range(bulk)
            ]
            for start in range(0, bulk, 5000):
                await db.execute(insert(Task), rows[start : start + 5000])

        await db.commit()
        print(f"Seeded demo org 'teamflow-demo' with {len(TASKS) + bulk} tasks.")
        print("Log in as any of:", ", ".join(e for e, _, _ in USERS), f"/ {DEMO_PASSWORD}")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bulk", type=int, default=0, help="extra generated tasks")
    asyncio.run(seed(parser.parse_args().bulk))
