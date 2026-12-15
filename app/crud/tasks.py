from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import ActivityLog, Comment, Task, TaskPriority, TaskStatus, User, task_assignees

# Public sort keys -> columns. Postgres enums sort in declaration order, so
# priority sorts low < medium < high < urgent without a CASE expression.
SORT_FIELDS = {
    "created_at": Task.created_at,
    "updated_at": Task.updated_at,
    "due_date": Task.due_date,
    "priority": Task.priority,
    "status": Task.status,
    "title": Task.title,
}

SEARCH_VECTOR = func.to_tsvector("english", Task.title + " " + func.coalesce(Task.description, ""))


@dataclass
class TaskFilters:
    statuses: list[TaskStatus] = field(default_factory=list)
    priority: TaskPriority | None = None
    assignee_id: UUID | None = None
    due_before: date | None = None
    q: str | None = None
    sort: str = "-created_at"


async def get(db: AsyncSession, task_id: UUID) -> Task | None:
    return await db.scalar(
        select(Task)
        .where(Task.id == task_id, Task.deleted_at.is_(None))
        .options(selectinload(Task.assignees))
        .execution_options(populate_existing=True)
    )


async def list_for_project(
    db: AsyncSession, project_id: UUID, f: TaskFilters, *, offset: int, limit: int
) -> tuple[list[Task], int]:
    conditions = [Task.project_id == project_id, Task.deleted_at.is_(None)]
    if f.statuses:
        conditions.append(Task.status.in_(f.statuses))
    if f.priority:
        conditions.append(Task.priority == f.priority)
    if f.due_before:
        conditions.append(Task.due_date < f.due_before)
    if f.assignee_id:
        conditions.append(
            Task.id.in_(
                select(task_assignees.c.task_id).where(task_assignees.c.user_id == f.assignee_id)
            )
        )
    if f.q:
        # Full-text match uses the GIN index; ILIKE on title catches partial words ("log" -> "login").
        conditions.append(
            or_(
                SEARCH_VECTOR.op("@@")(func.plainto_tsquery("english", f.q)),
                Task.title.ilike(f"%{f.q}%"),
            )
        )

    total = await db.scalar(select(func.count()).select_from(Task).where(*conditions))

    desc = f.sort.startswith("-")
    col = SORT_FIELDS[f.sort.lstrip("-")]
    order = col.desc().nulls_last() if desc else col.asc().nulls_last()

    rows = await db.scalars(
        select(Task)
        .where(*conditions)
        .order_by(order, Task.id)  # Task.id makes the order deterministic for pagination
        .offset(offset)
        .limit(limit)
        # One extra query loads assignees for the whole page: no N+1.
        .options(selectinload(Task.assignees))
    )
    return list(rows), total or 0


async def create(db: AsyncSession, **values) -> Task:
    task = Task(**values)
    db.add(task)
    await db.flush()
    return task


async def is_assigned(db: AsyncSession, task_id: UUID, user_id: UUID) -> bool:
    return (
        await db.scalar(
            select(task_assignees.c.task_id).where(
                task_assignees.c.task_id == task_id, task_assignees.c.user_id == user_id
            )
        )
    ) is not None


async def add_assignee(db: AsyncSession, task_id: UUID, user_id: UUID) -> None:
    await db.execute(insert(task_assignees).values(task_id=task_id, user_id=user_id))


async def remove_assignee(db: AsyncSession, task_id: UUID, user_id: UUID) -> int:
    result = await db.execute(
        delete(task_assignees).where(
            task_assignees.c.task_id == task_id, task_assignees.c.user_id == user_id
        )
    )
    return result.rowcount


# ---- comments -----------------------------------------------------------------------------


async def get_comment(db: AsyncSession, comment_id: UUID) -> Comment | None:
    return await db.scalar(
        select(Comment)
        .where(Comment.id == comment_id, Comment.deleted_at.is_(None))
        .options(selectinload(Comment.author))
    )


async def create_comment(db: AsyncSession, *, task_id: UUID, author: User, body: str) -> Comment:
    # Timestamp from the app clock so comments created in one transaction still order correctly.
    comment = Comment(task_id=task_id, author_id=author.id, body=body, created_at=datetime.now(UTC))
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    comment.author = author
    return comment


async def list_comments(
    db: AsyncSession, task_id: UUID, *, offset: int, limit: int
) -> tuple[list[Comment], int]:
    cond = [Comment.task_id == task_id, Comment.deleted_at.is_(None)]
    total = await db.scalar(select(func.count()).select_from(Comment).where(*cond))
    rows = await db.scalars(
        select(Comment)
        .where(*cond)
        .order_by(Comment.created_at, Comment.id)
        .offset(offset)
        .limit(limit)
        .options(selectinload(Comment.author))
    )
    return list(rows), total or 0


# ---- activity -----------------------------------------------------------------------------


async def list_activity(
    db: AsyncSession, org_id: UUID, *, offset: int, limit: int
) -> tuple[list[ActivityLog], int]:
    total = await db.scalar(
        select(func.count()).select_from(ActivityLog).where(ActivityLog.organization_id == org_id)
    )
    rows = await db.scalars(
        select(ActivityLog)
        .where(ActivityLog.organization_id == org_id)
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id)
        .offset(offset)
        .limit(limit)
    )
    return list(rows), total or 0
