"""add dynamic translations, news image_url and excerpt

Revision ID: a1b2c3d4e5f6
Revises: 76e0d0003453
Create Date: 2026-12-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '76e0d0003453'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def upgrade() -> None:
    """Add i18n JSON column to classes and news, plus image_url/excerpt on news."""
    with op.batch_alter_table(
        'extra_classes', schema=None, naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.add_column(sa.Column('i18n', sa.JSON(), nullable=True))

    with op.batch_alter_table(
        'news_posts', schema=None, naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.add_column(sa.Column('excerpt', sa.String(length=320), nullable=True))
        batch_op.add_column(sa.Column('image_url', sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column('i18n', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(
        'news_posts', schema=None, naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.drop_column('i18n')
        batch_op.drop_column('image_url')
        batch_op.drop_column('excerpt')

    with op.batch_alter_table(
        'extra_classes', schema=None, naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.drop_column('i18n')
