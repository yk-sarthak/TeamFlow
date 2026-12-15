from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.deps import get_current_user, pagination
from app.core.exceptions import BadRequest
from app.crud.tasks import SORT_FIELDS, TaskFilters
from app.db.session import get_db
from app.models import Role, TaskPriority, TaskStatus, User
from app.schemas.common import Page, PageParams
from app.schemas.project import ProjectOut, ProjectStats, ProjectUpdate
from app.schemas.task import TaskCreate, TaskOut
from app.services import project_service, task_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    project, _ = await project_service.load_project(db, project_id, user, Role.viewer)
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: UUID,
    data: ProjectUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project, _ = await project_service.load_project(db, project_id, user, Role.admin)
    return await project_service.update_project(db, project, user, data)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    project, _ = await project_service.load_project(db, project_id, user, Role.admin)
    await project_service.delete_project(db, project, user)


@router.get("/{project_id}/stats", response_model=ProjectStats)
async def project_stats(
    project_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    project, _ = await project_service.load_project(db, project_id, user, Role.viewer)
    return await project_service.project_stats(db, project)


@router.post("/{project_id}/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(
    project_id: UUID,
    data: TaskCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await task_service.create_task(db, project_id, user, data)


def _parse_statuses(raw: str | None) -> list[TaskStatus]:
    if not raw:
        return []
    try:
        return [TaskStatus(s.strip()) for s in raw.split(",") if s.strip()]
    except ValueError as exc:
        allowed = ", ".join(s.value for s in TaskStatus)
        raise BadRequest(f"Invalid status filter; allowed: {allowed}") from exc


@router.get("/{project_id}/tasks", response_model=Page[TaskOut])
async def list_tasks(
    project_id: UUID,
    status_: str | None = Query(
        None, alias="status", description="Comma-separated, e.g. todo,done"
    ),
    priority: TaskPriority | None = None,
    assignee_id: UUID | None = None,
    due_before: date | None = None,
    q: str | None = Query(None, min_length=1, max_length=100),
    sort: str = Query("-created_at", description="Field to sort by; prefix with - for descending"),
    p: PageParams = Depends(pagination),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if sort.lstrip("-") not in SORT_FIELDS:
        raise BadRequest(f"Invalid sort field; allowed: {', '.join(SORT_FIELDS)}")
    project, _ = await project_service.load_project(db, project_id, user, Role.viewer)
    filters = TaskFilters(
        statuses=_parse_statuses(status_),
        priority=priority,
        assignee_id=assignee_id,
        due_before=due_before,
        q=q,
        sort=sort,
    )
    items, total = await crud.tasks.list_for_project(
        db, project.id, filters, offset=p.offset, limit=p.page_size
    )
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)
