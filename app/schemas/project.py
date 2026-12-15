from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import TaskStatus
from app.schemas.common import ORMModel


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(None, max_length=5000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=5000)
    is_archived: bool | None = None


class ProjectOut(ORMModel):
    id: UUID
    organization_id: UUID
    name: str
    description: str | None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class ProjectStats(BaseModel):
    project_id: UUID
    total: int
    by_status: dict[TaskStatus, int]
    overdue: int
    completion_rate: float
