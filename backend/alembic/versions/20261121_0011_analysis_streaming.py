"""Persist latest streamed analysis preview for authorized SSE reconnects.

Revision ID: 20261121_0011
Revises: 20261121_0010
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261121_0011"
down_revision = "20261121_0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "procurement_analyses",
        sa.Column("live_progress", JSONB(), nullable=False, server_default="{}"),
    )


def downgrade():
    op.drop_column("procurement_analyses", "live_progress")
