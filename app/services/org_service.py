import re
import secrets
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.models import Membership, Organization, Role, User
from app.schemas.org import MemberAdd, OrgCreate, OrgUpdate
from app.services import activity_service as activity


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (slug or "org")[:50]


async def create_org(db: AsyncSession, user: User, data: OrgCreate) -> Organization:
    if data.slug:
        if await crud.orgs.slug_exists(db, data.slug):
            raise Conflict("Slug is already taken")
        slug = data.slug
    else:
        slug = slugify(data.name)
        while await crud.orgs.slug_exists(db, slug):
            slug = f"{slugify(data.name)}-{secrets.token_hex(3)}"

    # Organization and owner membership are created in one transaction: both or neither.
    org = await crud.orgs.create(db, name=data.name, slug=slug, created_by=user.id)
    await crud.orgs.add_membership(db, user_id=user.id, org_id=org.id, role=Role.owner)
    await activity.record(
        db,
        org_id=org.id,
        actor_id=user.id,
        entity_type="organization",
        entity_id=org.id,
        action="created",
        changes={"name": {"from": None, "to": org.name}},
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise Conflict("Slug is already taken") from exc
    await db.refresh(org)
    return org


async def rename_org(db: AsyncSession, org_id: UUID, actor: User, data: OrgUpdate) -> Organization:
    org = await crud.orgs.get(db, org_id)
    if org is None:  # pragma: no cover - membership check already guarantees existence
        raise NotFound()
    diff = activity.build_diff({"name": org.name}, {"name": data.name})
    org.name = data.name
    if diff:
        await activity.record(
            db,
            org_id=org.id,
            actor_id=actor.id,
            entity_type="organization",
            entity_id=org.id,
            action="updated",
            changes=diff,
        )
    await db.commit()
    await db.refresh(org)
    return org


async def delete_org(db: AsyncSession, org_id: UUID) -> None:
    org = await crud.orgs.get(db, org_id)
    if org is not None:
        await db.delete(org)  # FK cascades remove memberships, projects, tasks, comments, logs
        await db.commit()


async def add_member(
    db: AsyncSession, org_id: UUID, actor: Membership, data: MemberAdd
) -> tuple[Membership, User]:
    if data.role == Role.owner and actor.role != Role.owner:
        raise Forbidden("Only owners can add another owner")
    user = await crud.users.get_by_email(db, data.email)
    if user is None:
        raise NotFound("No user with this email")
    if await crud.orgs.get_membership(db, user.id, org_id):
        raise Conflict("User is already a member")
    m = await crud.orgs.add_membership(db, user_id=user.id, org_id=org_id, role=data.role)
    await activity.record(
        db,
        org_id=org_id,
        actor_id=actor.user_id,
        entity_type="membership",
        entity_id=user.id,
        action="created",
        changes={"role": {"from": None, "to": data.role.value}},
    )
    await db.commit()
    await db.refresh(m)
    return m, user


async def _target_membership(db: AsyncSession, org_id: UUID, user_id: UUID) -> Membership:
    target = await crud.orgs.get_membership(db, user_id, org_id)
    if target is None:
        raise NotFound("Member not found")
    return target


async def change_role(
    db: AsyncSession, org_id: UUID, actor: Membership, user_id: UUID, new_role: Role
) -> tuple[Membership, User]:
    target = await _target_membership(db, org_id, user_id)
    touches_owner = Role.owner in (target.role, new_role)
    if touches_owner and actor.role != Role.owner:
        raise Forbidden("Only owners can grant or remove the owner role")
    if (
        target.role == Role.owner
        and new_role != Role.owner
        and await crud.orgs.count_owners(db, org_id) <= 1
    ):
        raise BadRequest("An organization must keep at least one owner")
    old = target.role
    target.role = new_role
    if old != new_role:
        await activity.record(
            db,
            org_id=org_id,
            actor_id=actor.user_id,
            entity_type="membership",
            entity_id=user_id,
            action="updated",
            changes={"role": {"from": old.value, "to": new_role.value}},
        )
    await db.commit()
    await db.refresh(target)
    user = await crud.users.get(db, user_id)
    return target, user


async def remove_member(db: AsyncSession, org_id: UUID, actor: Membership, user_id: UUID) -> None:
    target = await _target_membership(db, org_id, user_id)
    is_self = target.user_id == actor.user_id
    if not is_self:
        if actor.role not in (Role.admin, Role.owner):
            raise Forbidden()
        if target.role == Role.owner and actor.role != Role.owner:
            raise Forbidden("Only owners can remove an owner")
    if target.role == Role.owner and await crud.orgs.count_owners(db, org_id) <= 1:
        raise BadRequest("Cannot remove the last owner; transfer ownership first")
    await db.delete(target)
    await activity.record(
        db,
        org_id=org_id,
        actor_id=actor.user_id,
        entity_type="membership",
        entity_id=user_id,
        action="deleted",
        changes={"role": {"from": target.role.value, "to": None}},
    )
    await db.commit()
