from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import TaskPriority, TaskStatus
from app.schemas.common import ORMModel
from app.schemas.user import UserBrief


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    status: TaskStatus = TaskStatus.todo
    priority: TaskPriority = TaskPriority.medium
    due_date: date | None = None
    assignee_ids: list[UUID] = Field(default_factory=list, max_length=20)


class TaskUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_date: date | None = None


class TaskOut(ORMModel):
    id: UUID
    project_id: UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    due_date: date | None
    created_by: UUID | None
    assignees: list[UserBrief]
    created_at: datetime
    updated_at: datetime


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class CommentOut(ORMModel):
    id: UUID
    task_id: UUID
    body: str
    author: UserBrief | None
    created_at: datetime


class ActivityOut(ORMModel):
    id: UUID
    actor_id: UUID | None
    entity_type: str
    entity_id: UUID
    action: str
    changes: dict
    created_at: datetime
