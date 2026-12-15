from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

from app.schemas.common import ORMModel


class UserOut(ORMModel):
    id: UUID
    email: EmailStr
    full_name: str
    is_active: bool
    created_at: datetime


class UserBrief(ORMModel):
    id: UUID
    email: EmailStr
    full_name: str


class UserUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=120)
    current_password: str | None = None
    new_password: str | None = Field(None, min_length=8, max_length=128)

    @model_validator(mode="after")
    def password_change_needs_current(self):
        if self.new_password and not self.current_password:
            raise ValueError("current_password is required to set a new password")
        return self
