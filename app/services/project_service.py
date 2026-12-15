from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.deps import authorize
from app.core.exceptions import Conflict, NotFound
from app.models import Membership, Project, Role, User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services import activity_service as activity

FIELDS = ["name", "description", "is_archived"]


async def load_project(
    db: AsyncSession, project_id: UUID, user: User, min_role: Role
) -> tuple[Project, Membership]:
    """Fetch a live project and check the caller's role in the project's organization."""
    project = await crud.projects.get(db, project_id)
    if project is None:
        raise NotFound("Project not found")
    membership = await authorize(db, user, project.organization_id, min_role)
    return project, membership


async def create_project(
    db: AsyncSession, org_id: UUID, actor: User, data: ProjectCreate
) -> Project:
    if await crud.projects.name_taken(db, org_id, data.name):
        raise Conflict("A project with this name already exists")
    project = await crud.projects.create(
        db, org_id=org_id, name=data.name, description=data.description
    )
    await activity.record(
        db,
        org_id=org_id,
        actor_id=actor.id,
        entity_type="project",
        entity_id=project.id,
        action="created",
        changes=activity.build_diff({}, activity.snapshot(project, FIELDS)),
    )
    await db.commit()
    return project


async def update_project(
    db: AsyncSession, project: Project, actor: User, data: ProjectUpdate
) -> Project:
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        changes.pop("name")
    if "is_archived" in changes and changes["is_archived"] is None:
        changes.pop("is_archived")
    if "name" in changes and await crud.projects.name_taken(
        db, project.organization_id, changes["name"], exclude_id=project.id
    ):
        raise Conflict("A project with this name already exists")

    before = activity.snapshot(project, FIELDS)
    for key, value in changes.items():
        setattr(project, key, value)
    diff = activity.build_diff(before, activity.snapshot(project, FIELDS))
    if diff:
        action = "archived" if diff.keys() == {"is_archived"} and project.is_archived else "updated"
        await activity.record(
            db,
            org_id=project.organization_id,
            actor_id=actor.id,
            entity_type="project",
            entity_id=project.id,
            action=action,
            changes=diff,
        )
    await db.commit()
    await db.refresh(project)
    return project


async def delete_project(db: AsyncSession, project: Project, actor: User) -> None:
    project.deleted_at = datetime.now(UTC)
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=actor.id,
        entity_type="project",
        entity_id=project.id,
        action="deleted",
    )
    await db.commit()


async def project_stats(db: AsyncSession, project: Project) -> dict:
    data = await crud.projects.stats(db, project.id, date.today())
    return {"project_id": project.id, **data}
