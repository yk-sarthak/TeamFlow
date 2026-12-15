from uuid import UUID

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.exceptions import Forbidden, NotFound, Unauthorized
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import ROLE_RANK, Membership, Role, User
from app.schemas.common import PageParams

bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if creds is None:
        raise Unauthorized()
    user_id = decode_access_token(creds.credentials)
    if user_id is None:
        raise Unauthorized("Invalid or expired access token")
    user = await crud.users.get(db, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Invalid or expired access token")
    return user


async def authorize(db: AsyncSession, user: User, org_id: UUID, min_role: Role) -> Membership:
    """Tenant boundary. Non-members get 404 (not 403) so outsiders can't probe which IDs exist."""
    membership = await crud.orgs.get_membership(db, user.id, org_id)
    if membership is None:
        raise NotFound()
    if ROLE_RANK[membership.role] < ROLE_RANK[min_role]:
        raise Forbidden()
    return membership


def require_role(min_role: Role):
    """Dependency for routes with an {org_id} path parameter."""

    async def checker(
        org_id: UUID,
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> Membership:
        return await authorize(db, user, org_id, min_role)

    return checker


def pagination(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> PageParams:
    return PageParams(page=page, page_size=page_size)
