from datetime import UTC, date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActivityLog


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def build_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {field: {"from": old, "to": new}} for every field whose value changed."""
    diff: dict[str, dict[str, Any]] = {}
    for key in after:
        old, new = _jsonable(before.get(key)), _jsonable(after[key])
        if old != new:
            diff[key] = {"from": old, "to": new}
    return diff


def snapshot(obj: Any, fields: list[str]) -> dict[str, Any]:
    return {f: _jsonable(getattr(obj, f)) for f in fields}


async def record(
    db: AsyncSession,
    *,
    org_id: UUID,
    actor_id: UUID | None,
    entity_type: str,
    entity_id: UUID,
    action: str,
    changes: dict | None = None,
) -> ActivityLog:
    """Adds the log row to the caller's session, so it commits (or rolls back) with the change."""
    log = ActivityLog(
        organization_id=org_id,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        changes=changes or {},
        created_at=datetime.now(UTC),
    )
    db.add(log)
    return log
