"""Direct group permissions, delegable menu management, and preserved legacy base access."""

import uuid

import sqlalchemy as sa

from alembic import op

revision = "20261125_0018"
down_revision = "20261124_0017"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "group_permissions",
        sa.Column(
            "group_id",
            sa.Uuid(),
            sa.ForeignKey("user_groups.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "permission_id",
            sa.Uuid(),
            sa.ForeignKey("permissions.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "grantor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_group_permissions_permission_id", "group_permissions", ["permission_id"])
    op.execute("UPDATE permissions SET is_system_management=false WHERE code LIKE 'menu:%'")
    op.execute(
        "UPDATE permissions SET dependencies='[\"menu:list\"]'::jsonb "
        "WHERE code IN ('menu:create','menu:update','menu:delete')"
    )
    db = op.get_bind()
    actor = db.scalar(
        sa.text(
            "SELECT id FROM users WHERE deleted_at IS NULL "
            "ORDER BY (account_type='super_admin') DESC, created_at, id LIMIT 1"
        )
    )
    # Preserve existing default capabilities through an explicit compatibility group.
    # Newly created employees receive no business pages until assigned a group or extra permission.
    if actor:
        gid = uuid.uuid4()
        db.execute(
            sa.text(
                "INSERT INTO user_groups (id,code,name,description,created_by) "
                "VALUES (:id,'legacy_employee_access','既有员工基础权限',:description,:actor)"
            ),
            dict(
                id=gid,
                actor=actor,
                description="迁移保留原默认员工的知识库、采购申请和库存访问；新账号不自动加入。",
            ),
        )
        db.execute(
            sa.text(
                "INSERT INTO group_permissions (group_id,permission_id,grantor_id) "
                "SELECT :gid,rp.permission_id,:actor FROM role_permissions rp "
                "JOIN roles r ON r.id=rp.role_id WHERE r.code='EMPLOYEE'"
            ),
            dict(gid=gid, actor=actor),
        )
        db.execute(
            sa.text(
                "INSERT INTO user_group_members (id,group_id,user_id,added_by) "
                "SELECT gen_random_uuid(),:gid,u.id,:actor FROM users u WHERE u.deleted_at IS NULL "
                "AND EXISTS(SELECT 1 FROM user_roles ur WHERE ur.user_id=u.id "
                "AND ur.role='EMPLOYEE')"
            ),
            dict(gid=gid, actor=actor),
        )
    op.execute(
        "DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE code='EMPLOYEE')"
    )
    op.execute("UPDATE roles SET version=version+1 WHERE code='EMPLOYEE'")


def downgrade():
    raise RuntimeError("Group grants and source history must be retained; use a reviewed restore.")
