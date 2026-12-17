"""add club images, dated meetings and event sign-ups

Revision ID: c7e8f9a0b1c2
Revises: b61f61182978
Create Date: 2026-12-17 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7e8f9a0b1c2"
down_revision: Union[str, Sequence[str], None] = "b61f61182978"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Club gallery images, one-off dated events and RSVP sign-ups."""
    with op.batch_alter_table("extra_classes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("images", sa.JSON(), nullable=True))

    with op.batch_alter_table("class_meetings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("date", sa.Date(), nullable=True))
        batch_op.drop_constraint("uq_class_meetings_slot", type_="unique")
        batch_op.create_unique_constraint(
            "uq_class_meetings_dated", ["class_id", "date", "start_time"]
        )

    op.create_table(
        "meeting_signups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("meeting_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["meeting_id"], ["class_meetings.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "meeting_id", "user_id", name="uq_meeting_signups_person"
        ),
    )
    with op.batch_alter_table("meeting_signups", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_meeting_signups_meeting_id"), ["meeting_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_meeting_signups_user_id"), ["user_id"], unique=False
        )


def downgrade() -> None:
    """Drop sign-ups, dated events and club images."""
    with op.batch_alter_table("meeting_signups", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_meeting_signups_user_id"))
        batch_op.drop_index(batch_op.f("ix_meeting_signups_meeting_id"))
    op.drop_table("meeting_signups")

    with op.batch_alter_table("class_meetings", schema=None) as batch_op:
        batch_op.drop_constraint("uq_class_meetings_dated", type_="unique")
        batch_op.create_unique_constraint(
            "uq_class_meetings_slot", ["class_id", "weekday", "start_time"]
        )
        batch_op.drop_column("date")

    with op.batch_alter_table("extra_classes", schema=None) as batch_op:
        batch_op.drop_column("images")
