"""Persist conversation ordering and owner-controlled deletion.

Revision ID: 20261123_0014
Revises: 20261121_0013
"""

import sqlalchemy as sa

from alembic import op

revision = "20261123_0014"
down_revision = "20261121_0013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_sessions", sa.Column("deleted_at", sa.DateTime(timezone=True)))
    op.add_column(
        "chat_sessions",
        sa.Column(
            "sort_position",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
    )
    op.execute("""WITH ranked AS (
        SELECT id, row_number() OVER (
            PARTITION BY owner_id ORDER BY updated_at DESC, id
        ) AS position FROM chat_sessions
    ) UPDATE chat_sessions SET sort_position = ranked.position
      FROM ranked WHERE chat_sessions.id = ranked.id""")
    op.create_index(
        "ix_chat_sessions_owner_position", "chat_sessions", ["owner_id", "sort_position", "id"]
    )


def downgrade():
    op.drop_index("ix_chat_sessions_owner_position", table_name="chat_sessions")
    op.drop_column("chat_sessions", "sort_position")
    op.drop_column("chat_sessions", "deleted_at")
