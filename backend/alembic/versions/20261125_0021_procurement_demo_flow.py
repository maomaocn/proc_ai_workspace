"""Explicit reporting lines, department approval routing and internal procurement copies."""

import uuid

import sqlalchemy as sa

from alembic import op

revision = "20261125_0021"
down_revision = "20261125_0020"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "manager_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
        ),
    )
    op.create_index("ix_users_manager_id", "users", ["manager_id"])
    op.create_check_constraint(
        "ck_users_manager_not_self", "users", "manager_id IS NULL OR manager_id <> id"
    )
    op.add_column(
        "approval_rules",
        sa.Column(
            "department_id",
            sa.Uuid(),
            sa.ForeignKey("departments.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "approval_rules",
        sa.Column(
            "assignee_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
        ),
    )
    op.create_index("ix_approval_rules_department_id", "approval_rules", ["department_id"])
    op.create_index("ix_approval_rules_assignee_id", "approval_rules", ["assignee_id"])
    op.create_table(
        "procurement_copies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("purchase_requests.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recipient_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("is_delete", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "uq_procurement_copies_active_recipient",
        "procurement_copies",
        ["request_id", "recipient_id"],
        unique=True,
        postgresql_where=sa.text("is_delete = false"),
    )
    op.create_index(
        "ix_procurement_copies_recipient_created",
        "procurement_copies",
        ["recipient_id", "created_at"],
    )
    db = op.get_bind()
    permission_id = uuid.uuid5(uuid.NAMESPACE_URL, "eah/permission/procurement:copy:view")
    menu_id = uuid.uuid5(uuid.NAMESPACE_URL, "eah/menu/procurement-copies")
    db.execute(
        sa.text(
            "INSERT INTO permissions "
            "(id,code,name,module,is_system_management,dependencies) VALUES "
            "(:id,'procurement:copy:view','查看抄送我的采购申请','采购',false,"
            "'[\"procurement:use\"]'::jsonb)"
        ),
        {"id": permission_id},
    )
    db.execute(
        sa.text(
            'INSERT INTO role_permissions (role_id,permission_id) SELECT id,:pid '
            "FROM roles WHERE code='PROCUREMENT' AND NOT is_delete"
        ),
        {"pid": permission_id},
    )
    db.execute(
        sa.text(
            'INSERT INTO menus '
            '(id,name,kind,path,component_key,icon,sort,active,hidden) VALUES '
            "(:id,'抄送我的','PAGE','/procurement-copies',"
            "'procurement-copies','files',45,true,false)"
        ),
        {"id": menu_id},
    )
    db.execute(
        sa.text("INSERT INTO menu_permissions (menu_id,permission_id) VALUES (:mid,:pid)"),
        {"mid": menu_id, "pid": permission_id},
    )


def downgrade():
    raise RuntimeError(
        "Reporting lines, approval routing and procurement receipts must be retained."
    )
