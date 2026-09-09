"""scheduled_items, and a timezone on the operator profile

The deadline calendar. Everything is stored UTC and the zone the employer
stated is kept beside it, because "2pm Thursday" is not a time until you know
whose 2pm -- and this is the one table whose failure mode is a missed
interview, so the conversion has to be showable rather than assumed. Cheaper
to get right in the first migration than to retrofit.

`operator_profiles.timezone` lands here too. It is what UTC renders *into*, and
it closes the KNOWN_GAPS entry about silence being counted in server-local
days.

The status enum deliberately has no `missed`: that is derived from the window
closing without completion, so it becomes true on its own rather than needing a
job to write it and reading as correct while stale.

The drift noted in f4165aa75f37 and carried forward since -- nullability on
operator_profiles/operator_targets, a unique constraint swapped for a unique
index, an index on postings.role_family -- is still outstanding and still left
for its own revision.

Revision ID: d5f2a71c3e88
Revises: c93a1d47be60
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d5f2a71c3e88"
down_revision: str | Sequence[str] | None = "c93a1d47be60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Member names, not values, because that is what SQLAlchemy sends for a native
# enum by default and what season/sponsorship/employment_type already store.
# Lowercase here would have needed a values_callable on this column alone.
#
# create_type=False: the type is created once, explicitly, below. Left to
# itself `create_table` also emits a CREATE TYPE and the two collide.
STATUS_VALUES = ("PENDING", "SCHEDULED", "COMPLETED")
SCHEDULE_STATUS = postgresql.ENUM(*STATUS_VALUES, name="schedule_status", create_type=False)


def upgrade() -> None:
    op.add_column("operator_profiles", sa.Column("timezone", sa.String(length=64), nullable=True))

    postgresql.ENUM(*STATUS_VALUES, name="schedule_status").create(
        op.get_bind(), checkfirst=True
    )
    op.create_table(
        "scheduled_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("stage_name", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("window_opens", sa.DateTime(timezone=True), nullable=True),
        sa.Column("window_closes", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_min", sa.Integer(), nullable=True),
        sa.Column("stated_timezone", sa.String(length=64), nullable=True),
        sa.Column("status", SCHEDULE_STATUS, nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_scheduled_items_application_id", "scheduled_items", ["application_id"]
    )
    op.create_index("ix_scheduled_items_window_closes", "scheduled_items", ["window_closes"])
    op.create_index(
        "ix_scheduled_items_user_window", "scheduled_items", ["user_id", "window_closes"]
    )


def downgrade() -> None:
    op.drop_index("ix_scheduled_items_user_window", table_name="scheduled_items")
    op.drop_index("ix_scheduled_items_window_closes", table_name="scheduled_items")
    op.drop_index("ix_scheduled_items_application_id", table_name="scheduled_items")
    op.drop_table("scheduled_items")
    postgresql.ENUM(name="schedule_status").drop(op.get_bind(), checkfirst=True)
    op.drop_column("operator_profiles", "timezone")
