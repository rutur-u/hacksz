"""add username to users

Revision ID: 0a1b2c3d4e5f
Revises: b2c3d4e5f6a7
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0a1b2c3d4e5f"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(length=60), nullable=True))
        batch_op.create_unique_constraint("uq_users_username", ["username"])
        batch_op.create_index(op.f("ix_users_username"), ["username"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_users_username"))
        batch_op.drop_constraint("uq_users_username", type_="unique")
        batch_op.drop_column("username")
