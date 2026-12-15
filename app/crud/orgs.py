from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Membership, Organization, Role, User


async def get(db: AsyncSession, org_id: UUID) -> Organization | None:
    return await db.get(Organization, org_id)


async def slug_exists(db: AsyncSession, slug: str) -> bool:
    return (await db.scalar(select(Organization.id).where(Organization.slug == slug))) is not None


async def create(db: AsyncSession, *, name: str, slug: str, created_by: UUID) -> Organization:
    org = Organization(name=name, slug=slug, created_by=created_by)
    db.add(org)
    await db.flush()
    return org


async def list_for_user(
    db: AsyncSession, user_id: UUID, *, offset: int, limit: int
) -> tuple[list[tuple[Organization, Role]], int]:
    base = (
        select(Organization, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user_id)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery()))
    rows = await db.execute(base.order_by(Organization.created_at).offset(offset).limit(limit))
    return [(org, role) for org, role in rows.all()], total or 0


# ---- memberships -------------------------------------------------------------------------


async def get_membership(db: AsyncSession, user_id: UUID, org_id: UUID) -> Membership | None:
    return await db.scalar(
        select(Membership).where(
            Membership.user_id == user_id, Membership.organization_id == org_id
        )
    )


async def add_membership(
    db: AsyncSession, *, user_id: UUID, org_id: UUID, role: Role
) -> Membership:
    m = Membership(user_id=user_id, organization_id=org_id, role=role)
    db.add(m)
    await db.flush()
    return m


async def list_members(
    db: AsyncSession, org_id: UUID, *, offset: int, limit: int
) -> tuple[list[tuple[Membership, User]], int]:
    base = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == org_id)
    )
    total = await db.scalar(
        select(func.count()).select_from(Membership).where(Membership.organization_id == org_id)
    )
    rows = await db.execute(base.order_by(Membership.created_at).offset(offset).limit(limit))
    return list(rows.tuples().all()), total or 0


async def count_owners(db: AsyncSession, org_id: UUID) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == org_id, Membership.role == Role.owner)
        )
        or 0
    )
