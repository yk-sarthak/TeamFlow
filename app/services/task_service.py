from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.deps import authorize
from app.core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from app.models import ROLE_RANK, Comment, Membership, Project, Role, Task, User
from app.schemas.task import TaskCreate, TaskUpdate
from app.services import activity_service as activity
from app.services.project_service import load_project

FIELDS = ["title", "description", "status", "priority", "due_date"]


def _is_admin(m: Membership) -> bool:
    return ROLE_RANK[m.role] >= ROLE_RANK[Role.admin]


async def load_task(
    db: AsyncSession, task_id: UUID, user: User, min_role: Role
) -> tuple[Task, Project, Membership]:
    task = await crud.tasks.get(db, task_id)
    if task is None:
        raise NotFound("Task not found")
    project = await crud.projects.get(db, task.project_id)
    if project is None:  # task belongs to a soft-deleted project
        raise NotFound("Task not found")
    membership = await authorize(db, user, project.organization_id, min_role)
    return task, project, membership


async def _ensure_org_member(db: AsyncSession, org_id: UUID, user_id: UUID) -> None:
    # An assignee must belong to the same organization as the task's project.
    if await crud.orgs.get_membership(db, user_id, org_id) is None:
        raise BadRequest("Assignee must be a member of this organization")


async def create_task(db: AsyncSession, project_id: UUID, user: User, data: TaskCreate) -> Task:
    project, _ = await load_project(db, project_id, user, Role.member)
    if project.is_archived:
        raise Conflict("Cannot add tasks to an archived project")
    assignee_ids = list(dict.fromkeys(data.assignee_ids))  # de-duplicate, keep order
    for uid in assignee_ids:
        await _ensure_org_member(db, project.organization_id, uid)

    task = await crud.tasks.create(
        db,
        project_id=project.id,
        created_by=user.id,
        **data.model_dump(exclude={"assignee_ids"}),
    )
    for uid in assignee_ids:
        await crud.tasks.add_assignee(db, task.id, uid)
    changes = activity.build_diff({}, activity.snapshot(task, FIELDS))
    if assignee_ids:
        changes["assignees"] = {"from": None, "to": [str(u) for u in assignee_ids]}
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=user.id,
        entity_type="task",
        entity_id=task.id,
        action="created",
        changes=changes,
    )
    await db.commit()
    return await crud.tasks.get(db, task.id)


async def _can_edit(db: AsyncSession, task: Task, user: User, m: Membership) -> bool:
    if _is_admin(m):
        return True
    return task.created_by == user.id or await crud.tasks.is_assigned(db, task.id, user.id)


async def update_task(db: AsyncSession, task_id: UUID, user: User, data: TaskUpdate) -> Task:
    task, project, m = await load_task(db, task_id, user, Role.member)
    if not await _can_edit(db, task, user, m):
        raise Forbidden("Members can only edit tasks they created or are assigned to")

    changes = data.model_dump(exclude_unset=True)
    for required in ("title", "status", "priority"):
        if required in changes and changes[required] is None:
            raise BadRequest(f"{required} cannot be null")

    before = activity.snapshot(task, FIELDS)
    for key, value in changes.items():
        setattr(task, key, value)
    diff = activity.build_diff(before, activity.snapshot(task, FIELDS))
    if diff:
        action = "status_changed" if diff.keys() == {"status"} else "updated"
        await activity.record(
            db,
            org_id=project.organization_id,
            actor_id=user.id,
            entity_type="task",
            entity_id=task.id,
            action=action,
            changes=diff,
        )
    await db.commit()
    return await crud.tasks.get(db, task.id)


async def delete_task(db: AsyncSession, task_id: UUID, user: User) -> None:
    task, project, _ = await load_task(db, task_id, user, Role.admin)
    task.deleted_at = datetime.now(UTC)
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=user.id,
        entity_type="task",
        entity_id=task.id,
        action="deleted",
    )
    await db.commit()


async def assign(db: AsyncSession, task_id: UUID, assignee_id: UUID, user: User) -> Task:
    task, project, _ = await load_task(db, task_id, user, Role.member)
    await _ensure_org_member(db, project.organization_id, assignee_id)
    if not await crud.tasks.is_assigned(db, task.id, assignee_id):  # PUT is idempotent
        await crud.tasks.add_assignee(db, task.id, assignee_id)
        await activity.record(
            db,
            org_id=project.organization_id,
            actor_id=user.id,
            entity_type="task",
            entity_id=task.id,
            action="assigned",
            changes={"assignee": {"from": None, "to": str(assignee_id)}},
        )
        await db.commit()
    return await crud.tasks.get(db, task.id)


async def unassign(db: AsyncSession, task_id: UUID, assignee_id: UUID, user: User) -> None:
    task, project, _ = await load_task(db, task_id, user, Role.member)
    if await crud.tasks.remove_assignee(db, task.id, assignee_id) == 0:
        raise NotFound("User is not assigned to this task")
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=user.id,
        entity_type="task",
        entity_id=task.id,
        action="unassigned",
        changes={"assignee": {"from": str(assignee_id), "to": None}},
    )
    await db.commit()


# ---- comments -----------------------------------------------------------------------------


async def add_comment(db: AsyncSession, task_id: UUID, user: User, body: str) -> Comment:
    task, project, _ = await load_task(db, task_id, user, Role.member)
    comment = await crud.tasks.create_comment(db, task_id=task.id, author=user, body=body)
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=user.id,
        entity_type="comment",
        entity_id=comment.id,
        action="created",
        changes={"task_id": {"from": None, "to": str(task.id)}},
    )
    await db.commit()
    return comment


async def delete_comment(db: AsyncSession, comment_id: UUID, user: User) -> None:
    comment = await crud.tasks.get_comment(db, comment_id)
    if comment is None:
        raise NotFound("Comment not found")
    _, project, m = await load_task(db, comment.task_id, user, Role.member)
    if comment.author_id != user.id and not _is_admin(m):
        raise Forbidden("Only the author or an admin can delete this comment")
    comment.deleted_at = datetime.now(UTC)
    await activity.record(
        db,
        org_id=project.organization_id,
        actor_id=user.id,
        entity_type="comment",
        entity_id=comment.id,
        action="deleted",
    )
    await db.commit()
