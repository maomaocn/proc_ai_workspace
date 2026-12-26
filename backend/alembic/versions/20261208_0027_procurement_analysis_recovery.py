"""Persist procurement analysis retry limits and the next eligible pickup time."""

import sqlalchemy as sa

from alembic import op

revision = "20261208_0027"
down_revision = "20261208_0026"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "procurement_analyses",
        sa.Column("recovery_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "procurement_analyses", sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_analysis_recovery_attempts",
        "procurement_analyses",
        "recovery_attempts BETWEEN 0 AND 3",
    )


def downgrade():
    op.drop_constraint("ck_analysis_recovery_attempts", "procurement_analyses", type_="check")
    op.drop_column("procurement_analyses", "retry_at")
    op.drop_column("procurement_analyses", "recovery_attempts")
