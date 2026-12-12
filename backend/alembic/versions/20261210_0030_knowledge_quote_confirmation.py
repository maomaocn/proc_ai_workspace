"""Store the confirmed knowledge quote for each supplier on a purchase draft."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261210_0030"
down_revision = "20261209_0029"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "purchase_requests",
        sa.Column(
            "knowledge_quote_confirmations",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade():
    op.drop_column("purchase_requests", "knowledge_quote_confirmations")
