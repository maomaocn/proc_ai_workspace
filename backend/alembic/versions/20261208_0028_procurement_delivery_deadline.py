"""Persist the optional procurement delivery limit in working days."""

import sqlalchemy as sa

from alembic import op

revision = "20261208_0028"
down_revision = "20261208_0027"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "purchase_requests", sa.Column("max_delivery_workdays", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        "ck_purchase_requests_delivery_workdays",
        "purchase_requests",
        "max_delivery_workdays BETWEEN 1 AND 3650",
    )


def downgrade():
    op.drop_constraint("ck_purchase_requests_delivery_workdays", "purchase_requests", type_="check")
    op.drop_column("purchase_requests", "max_delivery_workdays")
