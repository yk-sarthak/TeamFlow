"""task query indexes (board view, overdue, full-text search)

Kept separate from table creation so the performance work is reviewable on its own.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Composite index also serves plain project_id lookups (leftmost prefix).
    op.create_index("ix_tasks_project_status", "tasks", ["project_id", "status"])
    op.create_index("ix_tasks_due_date", "tasks", ["due_date"])
    op.create_index(
        "ix_tasks_search",
        "tasks",
        [sa.text("to_tsvector('english', title || ' ' || coalesce(description, ''))")],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_tasks_search", table_name="tasks")
    op.drop_index("ix_tasks_due_date", table_name="tasks")
    op.drop_index("ix_tasks_project_status", table_name="tasks")
