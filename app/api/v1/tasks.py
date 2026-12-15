from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.deps import get_current_user, pagination
from app.db.session import get_db
from app.models import Role, User
from app.schemas.common import Page, PageParams
from app.schemas.task import CommentCreate, CommentOut, TaskOut, TaskUpdate
from app.services import task_service

router = APIRouter(tags=["tasks"])


@router.get("/tasks/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    task, _, _ = await task_service.load_task(db, task_id, user, Role.viewer)
    return task


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: UUID,
    data: TaskUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await task_service.update_task(db, task_id, user, data)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    await task_service.delete_task(db, task_id, user)


@router.put("/tasks/{task_id}/assignees/{user_id}", response_model=TaskOut)
async def assign_user(
    task_id: UUID,
    user_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await task_service.assign(db, task_id, user_id, user)


@router.delete("/tasks/{task_id}/assignees/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unassign_user(
    task_id: UUID,
    user_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await task_service.unassign(db, task_id, user_id, user)


@router.post(
    "/tasks/{task_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED
)
async def add_comment(
    task_id: UUID,
    data: CommentCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await task_service.add_comment(db, task_id, user, data.body)


@router.get("/tasks/{task_id}/comments", response_model=Page[CommentOut])
async def list_comments(
    task_id: UUID,
    p: PageParams = Depends(pagination),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task, _, _ = await task_service.load_task(db, task_id, user, Role.viewer)
    items, total = await crud.tasks.list_comments(db, task.id, offset=p.offset, limit=p.page_size)
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    await task_service.delete_comment(db, comment_id, user)
