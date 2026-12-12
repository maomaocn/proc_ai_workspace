"""Move legacy direct role grants into source-preserving role groups."""

import uuid

import sqlalchemy as sa

from alembic import op

revision = "20261125_0020"
down_revision = "20261125_0019"
branch_labels = None
depends_on = None
NAMESPACE = uuid.UUID("0b619b86-fce3-479d-90d2-bfd0e8f21bfa")


def upgrade():
    op.add_column("user_groups", sa.Column("legacy_role_code", sa.String(32), nullable=True))
    op.add_column(
        "user_groups",
        sa.Column(
            "legacy_grantor_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column("user_groups", sa.Column("legacy_source", sa.String(16), nullable=True))
    db = op.get_bind()
    root = db.scalar(
        sa.text(
            "SELECT id FROM users WHERE account_type='super_admin' AND NOT is_delete "
            "ORDER BY created_at,id LIMIT 1"
        )
    )
    rows = (
        db.execute(
            sa.text(
                "SELECT ur.id,ur.user_id,ur.role,ur.grantor_id,ur.source,r.id AS "
                "role_id,r.name AS role_name FROM user_roles ur JOIN roles r ON "
                "ur.role=r.code JOIN users u ON u.id=ur.user_id WHERE NOT ur.is_delete AND "
                "NOT r.is_delete AND NOT u.is_delete ORDER BY ur.created_at,ur.id"
            )
        )
        .mappings()
        .all()
    )
    for row in rows:
        if row["role"] == "SUPER_ADMIN":
            continue
        actor = row["grantor_id"] or root
        if actor is None:
            raise RuntimeError(
                "Cannot preserve legacy grant provenance without a managing identity"
            )
        key = f"{row['role']}:{row['grantor_id'] or 'SYSTEM'}:{row['source']}"
        gid = uuid.uuid5(NAMESPACE, key)
        db.execute(
            sa.text(
                "INSERT INTO user_groups "
                "(id,code,name,description,created_by,legacy_role_code,legacy_grantor_id,legacy_source)"
                " VALUES (:id,:code,:name,:description,:actor,:role,:grantor,:source) ON "
                "CONFLICT (id) DO NOTHING"
            ),
            dict(
                id=gid,
                code="role_" + gid.hex[:26],
                name=f"{row['role_name']}·兼容组·{gid.hex[:8]}",
                description="由旧用户角色关系迁移；通过组继承，原始授权记录保留is_delete=true。",
                actor=actor,
                role=row["role"],
                grantor=row["grantor_id"],
                source=row["source"],
            ),
        )
        db.execute(
            sa.text(
                "INSERT INTO group_roles (group_id,role_id,grantor_id) VALUES "
                "(:group,:role,:actor) ON CONFLICT (group_id,role_id) DO NOTHING"
            ),
            dict(group=gid, role=row["role_id"], actor=actor),
        )
        db.execute(
            sa.text(
                "INSERT INTO user_group_members (id,group_id,user_id,added_by) VALUES "
                "(:id,:group,:user,:actor)"
            ),
            dict(id=uuid.uuid4(), group=gid, user=row["user_id"], actor=actor),
        )
    # Preserve the old relationship rows for source inspection; they cease contributing permissions.
    op.execute("UPDATE user_roles SET is_delete=true WHERE NOT is_delete")


def downgrade():
    raise RuntimeError("Role group migration and original grants must be retained.")
