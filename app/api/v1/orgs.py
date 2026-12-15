from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.deps import get_current_user, pagination, require_role
from app.db.session import get_db
from app.models import Membership, Role, User
from app.schemas.common import Page, PageParams
from app.schemas.org import (
    MemberAdd,
    MemberOut,
    MemberRoleUpdate,
    OrgCreate,
    OrgOut,
    OrgUpdate,
    OrgWithRole,
)
from app.schemas.project import ProjectCreate, ProjectOut
from app.schemas.task import ActivityOut
from app.schemas.user import UserBrief
from app.services import org_service, project_service

router = APIRouter(prefix="/orgs", tags=["organizations"])


def _member_out(m: Membership, u: User) -> MemberOut:
    return MemberOut(user=UserBrief.model_validate(u), role=m.role, joined_at=m.created_at)


@router.post("", response_model=OrgOut, status_code=status.HTTP_201_CREATED)
async def create_org(
    data: OrgCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await org_service.create_org(db, user, data)


@router.get("", response_model=Page[OrgWithRole])
async def list_my_orgs(
    p: PageParams = Depends(pagination),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows, total = await crud.orgs.list_for_user(db, user.id, offset=p.offset, limit=p.page_size)
    items = [OrgWithRole(**OrgOut.model_validate(o).model_dump(), role=r) for o, r in rows]
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)


@router.get("/{org_id}", response_model=OrgWithRole)
async def get_org(
    org_id: UUID,
    m: Membership = Depends(require_role(Role.viewer)),
    db: AsyncSession = Depends(get_db),
):
    org = await crud.orgs.get(db, org_id)
    return OrgWithRole(**OrgOut.model_validate(org).model_dump(), role=m.role)


@router.patch("/{org_id}", response_model=OrgOut)
async def rename_org(
    org_id: UUID,
    data: OrgUpdate,
    _: Membership = Depends(require_role(Role.admin)),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await org_service.rename_org(db, org_id, user, data)


@router.delete("/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_org(
    org_id: UUID,
    _: Membership = Depends(require_role(Role.owner)),
    db: AsyncSession = Depends(get_db),
):
    await org_service.delete_org(db, org_id)


# ---- members ------------------------------------------------------------------------------


@router.get("/{org_id}/members", response_model=Page[MemberOut])
async def list_members(
    org_id: UUID,
    p: PageParams = Depends(pagination),
    _: Membership = Depends(require_role(Role.viewer)),
    db: AsyncSession = Depends(get_db),
):
    rows, total = await crud.orgs.list_members(db, org_id, offset=p.offset, limit=p.page_size)
    return Page(
        items=[_member_out(m, u) for m, u in rows], total=total, page=p.page, page_size=p.page_size
    )


@router.post("/{org_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    org_id: UUID,
    data: MemberAdd,
    actor: Membership = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    m, u = await org_service.add_member(db, org_id, actor, data)
    return _member_out(m, u)


@router.patch("/{org_id}/members/{user_id}", response_model=MemberOut)
async def change_member_role(
    org_id: UUID,
    user_id: UUID,
    data: MemberRoleUpdate,
    actor: Membership = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    m, u = await org_service.change_role(db, org_id, actor, user_id, data.role)
    return _member_out(m, u)


@router.delete("/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    org_id: UUID,
    user_id: UUID,
    actor: Membership = Depends(require_role(Role.viewer)),  # anyone may leave; rules in service
    db: AsyncSession = Depends(get_db),
):
    await org_service.remove_member(db, org_id, actor, user_id)


# ---- projects & activity under an org -----------------------------------------------------


@router.post("/{org_id}/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    org_id: UUID,
    data: ProjectCreate,
    _: Membership = Depends(require_role(Role.admin)),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.create_project(db, org_id, user, data)


@router.get("/{org_id}/projects", response_model=Page[ProjectOut])
async def list_projects(
    org_id: UUID,
    include_archived: bool = False,
    p: PageParams = Depends(pagination),
    _: Membership = Depends(require_role(Role.viewer)),
    db: AsyncSession = Depends(get_db),
):
    items, total = await crud.projects.list_for_org(
        db, org_id, include_archived=include_archived, offset=p.offset, limit=p.page_size
    )
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)


@router.get("/{org_id}/activity", response_model=Page[ActivityOut])
async def activity_feed(
    org_id: UUID,
    p: PageParams = Depends(pagination),
    _: Membership = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    items, total = await crud.tasks.list_activity(db, org_id, offset=p.offset, limit=p.page_size)
    return Page(items=items, total=total, page=p.page, page_size=p.page_size)
