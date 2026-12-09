"""add location, teacher_contact, age_min/max to extra_classes

Revision ID: c3d4e5f6a7b8
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-04 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("extra_classes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("location", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("teacher_contact", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("age_min", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("age_max", sa.Integer(), nullable=True))
        # creator_id already exists as created_by_id — no-op, just confirming
        batch_op.create_index(
            op.f("ix_extra_classes_created_by"), ["created_by_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("extra_classes", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_extra_classes_created_by"))
        batch_op.drop_column("age_max")
        batch_op.drop_column("age_min")
        batch_op.drop_column("teacher_contact")
        batch_op.drop_column("location")
