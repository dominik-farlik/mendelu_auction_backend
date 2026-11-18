"""add group soft delete

Revision ID: d5e9f3a2b1c4
Revises: c4d8e2f1a9b3
Create Date: 2026-11-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5e9f3a2b1c4'
down_revision: Union[str, Sequence[str], None] = 'c4d8e2f1a9b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('group', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    # Unikátní název jen mezi nesmazanými skupinami, aby šel název po smazání skupiny použít znovu.
    op.drop_index('ix_group_name', table_name='group')
    op.create_index(
        'ix_group_name_active', 'group', ['name'],
        unique=True, postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_index('ix_group_name_active', table_name='group')
    # Smazané skupiny by mohly mít stejný název jako aktivní, unikátní index by pak nešel vytvořit.
    op.execute("""UPDATE "group" SET name = left(name, 40) || ' #' || id WHERE deleted_at IS NOT NULL""")
    op.create_index('ix_group_name', 'group', ['name'], unique=True)
    op.drop_column('group', 'deleted_at')
