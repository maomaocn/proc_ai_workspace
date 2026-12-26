"""Online research options and provenance for real public/manual supplier quotes.

Revision ID: 20261121_0010
Revises: 20261121_0009
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261121_0010"
down_revision = "20261121_0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "procurement_analyses",
        sa.Column("research_options", JSONB(), nullable=False, server_default="{}"),
    )
    op.add_column("supplier_quotes", sa.Column("evidence", JSONB(), nullable=True))
    op.add_column(
        "supplier_quotes", sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint("ck_supplier_quotes_source_type", "supplier_quotes", type_="check")
    op.create_check_constraint(
        "ck_supplier_quotes_source_type",
        "supplier_quotes",
        "source_type IN ('DEMO','WEB_PUBLIC','MANUAL_CONFIRMED')",
    )


def downgrade():
    real = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM supplier_quotes WHERE source_type <> 'DEMO'"))
        .scalar()
    )
    if real:
        raise RuntimeError("Cannot downgrade while real quotation records exist")
    op.drop_constraint("ck_supplier_quotes_source_type", "supplier_quotes", type_="check")
    op.create_check_constraint(
        "ck_supplier_quotes_source_type", "supplier_quotes", "source_type = 'DEMO'"
    )
    op.drop_column("supplier_quotes", "valid_until")
    op.drop_column("supplier_quotes", "evidence")
    op.drop_column("procurement_analyses", "research_options")
