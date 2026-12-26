"""Uniform is_delete tombstones, active uniqueness and no physical business deletion."""

import json
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "20261125_0019"
down_revision = "20261125_0018"
branch_labels = None
depends_on = None


def upgrade():
    schema = json.loads(Path(__file__).with_name("20261125_0019_schema.json").read_text())
    for table in schema["tables"]:
        op.add_column(
            table, sa.Column("is_delete", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    for table in schema["timestamp_deleted"]:
        op.execute(sa.text(f'UPDATE "{table}" SET is_delete=true WHERE deleted_at IS NOT NULL'))
    op.execute("UPDATE knowledge_documents SET is_delete=true WHERE status='DELETED'")
    op.execute(
        "UPDATE knowledge_documents SET is_delete=true WHERE collection_id IN "
        "(SELECT id FROM knowledge_collections WHERE is_delete)"
    )
    op.execute(
        "UPDATE knowledge_chunks SET is_delete=true WHERE document_id IN "
        "(SELECT id FROM knowledge_documents WHERE is_delete)"
    )
    op.execute(
        "UPDATE chat_messages SET is_delete=true WHERE session_id IN "
        "(SELECT id FROM chat_sessions WHERE is_delete)"
    )
    for table, constraints in schema["active_constraints"].items():
        for name, columns in constraints:
            op.drop_constraint(name, table, type_="unique")
            extra = (
                {"postgresql_nulls_not_distinct": True} if table == "knowledge_categories" else {}
            )
            op.create_index(
                name,
                table,
                columns,
                unique=True,
                postgresql_where=sa.text("is_delete = false"),
                **extra,
            )
    for index in schema["partial"]:
        op.drop_index(index["name"], table_name=index["table"])
        columns = [sa.text(col) if "(" in col else col for col in index["columns"]]
        op.create_index(
            index["name"],
            index["table"],
            columns,
            unique=True,
            postgresql_where=sa.text(index["where"]),
        )
    op.drop_constraint("menus_path_key", "menus", type_="unique")
    op.create_index(
        "uq_menus_active_path",
        "menus",
        ["path"],
        unique=True,
        postgresql_where=sa.text("is_delete = false"),
    )


def downgrade():
    raise RuntimeError("Tombstones and retained source history must not be discarded.")
