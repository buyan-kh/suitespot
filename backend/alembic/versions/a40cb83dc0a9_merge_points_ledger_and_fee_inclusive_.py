"""merge points_ledger and fee-inclusive backfill

Revision ID: a40cb83dc0a9
Revises: b7c1e05a92f4, e44408b054c4
Create Date: 2026-11-29 04:00:01.505078

Two migrations were written off the same parent (9d3f6b2e8a41) on separate
branches: e44408b054c4 adds the points_ledger table (US7.1) and b7c1e05a92f4
backfills reservation totals to fee-inclusive (US3.2). This branch contains
both, which leaves alembic with two heads and makes `alembic upgrade head`
fail with "Multiple head revisions are present".

This is an empty merge revision that joins them into one head. It changes no
schema and no data; both parents do all the work. Nothing to undo, so
downgrade is a no-op as well.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a40cb83dc0a9'
down_revision: Union[str, None] = ('b7c1e05a92f4', 'e44408b054c4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
