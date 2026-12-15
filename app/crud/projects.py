from datetime import date
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project, Task, TaskStatus


async def get(db: AsyncSession, project_id: UUID) -> Project | None:
    return await db.scalar(
        select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
    )


async def name_taken(
    db: AsyncSession, org_id: UUID, name: str, exclude_id: UUID | None = None
) -> bool:
    stmt = select(Project.id).where(
        Project.organization_id == org_id,
        func.lower(Project.name) == name.lower(),
        Project.deleted_at.is_(None),
    )
    if exclude_id:
        stmt = stmt.where(Project.id != exclude_id)
    return (await db.scalar(stmt)) is not None


async def create(db: AsyncSession, *, org_id: UUID, name: str, description: str | None) -> Project:
    project = Project(organization_id=org_id, name=name, description=description)
    db.add(project)
    await db.flush()
    await db.refresh(project)
    return project


async def list_for_org(
    db: AsyncSession, org_id: UUID, *, include_archived: bool, offset: int, limit: int
) -> tuple[list[Project], int]:
    filters = [Project.organization_id == org_id, Project.deleted_at.is_(None)]
    if not include_archived:
        filters.append(Project.is_archived.is_(False))
    total = await db.scalar(select(func.count()).select_from(Project).where(*filters))
    rows = await db.scalars(
        select(Project).where(*filters).order_by(Project.created_at).offset(offset).limit(limit)
    )
    return list(rows), total or 0


async def stats(db: AsyncSession, project_id: UUID, today: date) -> dict:
    """Single aggregate query: counts per status, overdue count and total, using FILTER-style CASE."""
    cols = [func.count(case((Task.status == s, 1))).label(s.value) for s in TaskStatus]
    overdue = func.count(
        case(((Task.due_date < today) & (Task.status != TaskStatus.done), 1))
    ).label("overdue")
    row = (
        await db.execute(
            select(func.count(Task.id).label("total"), overdue, *cols).where(
                Task.project_id == project_id, Task.deleted_at.is_(None)
            )
        )
    ).one()
    data = row._mapping
    by_status = {s: data[s.value] for s in TaskStatus}
    total = data["total"]
    return {
        "total": total,
        "by_status": by_status,
        "overdue": data["overdue"],
        "completion_rate": round(by_status[TaskStatus.done] / total, 4) if total else 0.0,
    }
