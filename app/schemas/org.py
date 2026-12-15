from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.models.enums import Role
from app.schemas.common import ORMModel
from app.schemas.user import UserBrief


class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(None, min_length=2, max_length=60, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")


class OrgUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class OrgOut(ORMModel):
    id: UUID
    name: str
    slug: str
    created_at: datetime


class OrgWithRole(OrgOut):
    role: Role


class MemberAdd(BaseModel):
    email: EmailStr
    role: Role = Role.member


class MemberRoleUpdate(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user: UserBrief
    role: Role
    joined_at: datetime
