"Managed RBAC identity, grants, groups, menus and delegation. Additive migration."

import json
import uuid
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "20261124_0017"
down_revision = "20261124_0016"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
CREATE TABLE menus (
    parent_id UUID, 
    name VARCHAR(100) NOT NULL, 
    kind VARCHAR(16) DEFAULT 'PAGE' NOT NULL, 
    path VARCHAR(255), 
    component_key VARCHAR(64), 
    external_url VARCHAR(1000), 
    icon VARCHAR(40) DEFAULT 'menu' NOT NULL, 
    sort INTEGER DEFAULT '0' NOT NULL, 
    active BOOLEAN DEFAULT 'true' NOT NULL, 
    hidden BOOLEAN DEFAULT 'false' NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    version INTEGER DEFAULT '1' NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(parent_id) REFERENCES menus (id) ON DELETE RESTRICT, 
    UNIQUE (path)
)

"""
    )
    op.execute("CREATE INDEX ix_menus_parent_id ON menus (parent_id)")
    op.execute(
        """
CREATE TABLE permissions (
    code VARCHAR(80) NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    module VARCHAR(40) NOT NULL, 
    is_system_management BOOLEAN NOT NULL, 
    dependencies JSONB DEFAULT '[]' NOT NULL, 
    id UUID NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (code)
)

"""
    )
    op.execute(
        """
CREATE TABLE roles (
    code VARCHAR(32) NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    description TEXT DEFAULT '' NOT NULL, 
    active BOOLEAN DEFAULT 'true' NOT NULL, 
    is_builtin BOOLEAN DEFAULT 'false' NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    version INTEGER DEFAULT '1' NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (code)
)

"""
    )
    op.execute(
        """
CREATE TABLE menu_permissions (
    menu_id UUID NOT NULL, 
    permission_id UUID NOT NULL, 
    PRIMARY KEY (menu_id, permission_id), 
    FOREIGN KEY(menu_id) REFERENCES menus (id) ON DELETE CASCADE, 
    FOREIGN KEY(permission_id) REFERENCES permissions (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_menu_permissions_permission_id ON menu_permissions (permission_id)")
    op.execute(
        """
CREATE TABLE role_permissions (
    role_id UUID NOT NULL, 
    permission_id UUID NOT NULL, 
    PRIMARY KEY (role_id, permission_id), 
    FOREIGN KEY(role_id) REFERENCES roles (id) ON DELETE CASCADE, 
    FOREIGN KEY(permission_id) REFERENCES permissions (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_role_permissions_permission_id ON role_permissions (permission_id)")
    op.execute(
        """
CREATE TABLE admin_grantable_permissions (
    admin_id UUID NOT NULL, 
    permission_id UUID NOT NULL, 
    PRIMARY KEY (admin_id, permission_id), 
    FOREIGN KEY(admin_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(permission_id) REFERENCES permissions (id) ON DELETE RESTRICT
)

"""
    )
    op.execute(
        "CREATE INDEX ix_admin_grantable_permissions_permission_id ON admin_grant"
        "able_permissions (permission_id)"
    )
    op.execute(
        """
CREATE TABLE admin_grantable_roles (
    admin_id UUID NOT NULL, 
    role_id UUID NOT NULL, 
    PRIMARY KEY (admin_id, role_id), 
    FOREIGN KEY(admin_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(role_id) REFERENCES roles (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_admin_grantable_roles_role_id ON admin_grantable_roles (role_id)")
    op.execute(
        """
CREATE TABLE user_groups (
    code VARCHAR(32) NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    description TEXT DEFAULT '' NOT NULL, 
    active BOOLEAN DEFAULT 'true' NOT NULL, 
    deleted_at TIMESTAMP WITH TIME ZONE, 
    created_by UUID NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    version INTEGER DEFAULT '1' NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (code), 
    FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE RESTRICT
)

"""
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_user_groups_active_name ON user_groups (name) WHE"
        "RE deleted_at IS NULL"
    )
    op.execute(
        """
CREATE TABLE user_permissions (
    user_id UUID NOT NULL, 
    permission_id UUID NOT NULL, 
    grantor_id UUID NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_user_permissions_source UNIQUE (user_id, permission_id, grantor_id), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(permission_id) REFERENCES permissions (id) ON DELETE RESTRICT, 
    FOREIGN KEY(grantor_id) REFERENCES users (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_user_permissions_grantor_id ON user_permissions (grantor_id)")
    op.execute("CREATE INDEX ix_user_permissions_permission_id ON user_permissions (permission_id)")
    op.execute("CREATE INDEX ix_user_permissions_user_id ON user_permissions (user_id)")
    op.execute(
        """
CREATE TABLE admin_manageable_groups (
    admin_id UUID NOT NULL, 
    group_id UUID NOT NULL, 
    PRIMARY KEY (admin_id, group_id), 
    FOREIGN KEY(admin_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(group_id) REFERENCES user_groups (id) ON DELETE RESTRICT
)

"""
    )
    op.execute(
        "CREATE INDEX ix_admin_manageable_groups_group_id ON admin_manageable_groups (group_id)"
    )
    op.execute(
        """
CREATE TABLE group_roles (
    group_id UUID NOT NULL, 
    role_id UUID NOT NULL, 
    grantor_id UUID NOT NULL, 
    PRIMARY KEY (group_id, role_id), 
    FOREIGN KEY(group_id) REFERENCES user_groups (id) ON DELETE RESTRICT, 
    FOREIGN KEY(role_id) REFERENCES roles (id) ON DELETE RESTRICT, 
    FOREIGN KEY(grantor_id) REFERENCES users (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_group_roles_role_id ON group_roles (role_id)")
    op.execute(
        """
CREATE TABLE user_group_members (
    group_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    added_by UUID NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_group_members_group_user UNIQUE (group_id, user_id), 
    FOREIGN KEY(group_id) REFERENCES user_groups (id) ON DELETE RESTRICT, 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(added_by) REFERENCES users (id) ON DELETE RESTRICT
)

"""
    )
    op.execute("CREATE INDEX ix_user_group_members_added_by ON user_group_members (added_by)")
    op.execute("CREATE INDEX ix_user_group_members_group_id ON user_group_members (group_id)")
    op.execute("CREATE INDEX ix_user_group_members_user_id ON user_group_members (user_id)")
    op.add_column(
        "users", sa.Column("account_type", sa.String(16), nullable=False, server_default="employee")
    )
    op.add_column("users", sa.Column("nickname", sa.String(100), nullable=False, server_default=""))
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.create_check_constraint(
        "ck_users_account_type", "users", "account_type IN ('employee','admin','super_admin')"
    )
    op.execute(
        "UPDATE users SET account_type='admin' WHERE id IN (SELECT user_id FROM u"
        "ser_roles WHERE role IN ('ADMIN','TECH_ADMIN'))"
    )
    op.execute(
        "UPDATE users SET account_type='super_admin' WHERE id IN (SELECT user_id "
        "FROM user_roles WHERE role='SUPER_ADMIN')"
    )
    op.drop_constraint("ck_user_roles_role", "user_roles", type_="check")
    op.drop_constraint("uq_user_roles_user_role", "user_roles", type_="unique")
    op.add_column(
        "user_roles",
        sa.Column(
            "grantor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
        ),
    )
    op.add_column(
        "user_roles", sa.Column("source", sa.String(16), nullable=False, server_default="SYSTEM")
    )
    op.create_index("ix_user_roles_grantor_id", "user_roles", ["grantor_id"])
    op.create_index("ix_user_roles_role", "user_roles", ["role"])
    op.execute(
        "CREATE UNIQUE INDEX uq_user_roles_source ON user_roles(user_id, role, CO"
        "ALESCE(grantor_id, '00000000-0000-0000-0000-000000000000'::uuid))"
    )
    db = op.get_bind()
    seed = json.loads(Path(__file__).with_name("20261124_0017_seed.json").read_text())
    permissions = {}
    for code, (name, module, system, deps) in seed["permissions"].items():
        identifier = uuid.uuid4()
        permissions[code] = identifier
        db.execute(
            sa.text(
                "INSERT INTO permissions (id,code,name,module,is_system_management,depend"
                "encies) VALUES (:id,:code,:name,:module,:system,CAST(:deps AS jsonb))"
            ),
            dict(
                id=identifier,
                code=code,
                name=name,
                module=module,
                system=system,
                deps=json.dumps(deps),
            ),
        )
    roles = {}
    for code, (name, codes) in seed["roles"].items():
        identifier = uuid.uuid4()
        roles[code] = identifier
        db.execute(
            sa.text("INSERT INTO roles (id,code,name,is_builtin) VALUES (:id,:code,:name,true)"),
            dict(id=identifier, code=code, name=name),
        )
        for permission in codes:
            db.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id,permission_id) VALUES (:role,:perm"
                    "ission)"
                ),
                dict(role=identifier, permission=permissions[permission]),
            )
    op.create_foreign_key(
        "fk_user_roles_role", "user_roles", "roles", ["role"], ["code"], ondelete="RESTRICT"
    )
    op.execute(
        "INSERT INTO user_roles (id,user_id,role,source) SELECT gen_random_uuid()"
        ",id,'admin_base','SYSTEM' FROM users WHERE account_type='admin'"
    )
    # Preserve existing delegated public-category authority as a traced direct grant.
    op.execute(
        "INSERT INTO user_permissions (id,user_id,permission_id,grantor_id) SELEC"
        "T gen_random_uuid(),u.id,p.id,u.id FROM users u CROSS JOIN permissions p"
        " WHERE u.can_manage_knowledge_categories AND p.code='knowledge:category:"
        "manage'"
    )
    for pos, (component, (name, path, codes)) in enumerate(seed["menus"].items()):
        identifier = uuid.uuid4()
        db.execute(
            sa.text(
                "INSERT INTO menus (id,name,path,component_key,sort) VALUES (:id,:name,:p"
                "ath,:component,:sort)"
            ),
            dict(id=identifier, name=name, path=path, component=component, sort=pos),
        )
        for code in codes:
            db.execute(
                sa.text(
                    "INSERT INTO menu_permissions (menu_id,permission_id) VALUES (:menu,:perm"
                    "ission)"
                ),
                dict(menu=identifier, permission=permissions[code]),
            )


def downgrade():
    raise RuntimeError(
        "Authorization provenance must not be discarded; restore a reviewed backup instead."
    )
