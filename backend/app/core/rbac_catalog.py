"""Implemented permissions and immutable frontend component identifiers."""

BASE = {"knowledge:use", "procurement:use", "inventory:view"}
PERMISSIONS = {
    "knowledge:use": ("知识库访问", "知识库", False, []),
    "knowledge:category:manage": ("维护公共分类", "知识库", False, ["knowledge:use"]),
    "procurement:use": ("本人采购申请", "采购", False, []),
    "procurement:copy:view": ("查看抄送我的采购申请", "采购", False, ["procurement:use"]),
    "procurement:fulfill": ("模拟采购履约", "采购", False, ["procurement:use"]),
    "inventory:view": ("查看库存", "库存", False, []),
    "inventory:manage": ("维护库存", "库存", False, ["inventory:view"]),
    "supplier:view": ("查看供应商及待核对档案", "供应商", False, []),
    "supplier:manage": ("核对供应商及登记报价", "供应商", False, ["supplier:view"]),
    "approval:use": ("处理分配给本人的审批", "审批", False, []),
    "approval_rule:manage": ("管理采购审批规则", "审批", True, []),
    "ops:view": ("查看运行与工具监控", "运维", True, []),
    "user:list": ("查看员工", "用户", True, []),
    "user:create": ("创建普通员工", "用户", True, []),
    "user:create_admin": ("创建管理员专项授权", "用户", True, ["user:create"]),
    "user:update": ("编辑及启停员工", "用户", True, []),
    "user:delete": ("软删除员工", "用户", True, []),
    "user:assign_role": ("分配角色", "用户", True, []),
    "user:assign_permission": ("单独授权", "用户", True, []),
    "user:reset_password": ("核验密码找回申请", "用户", True, []),
    "role:list": ("查看角色", "角色", True, []),
    "role:create": ("创建角色", "角色", True, []),
    "role:update": ("修改角色及权限", "角色", True, []),
    "role:delete": ("删除未关联角色", "角色", True, []),
    "permission:list": ("查看权限目录", "权限", True, []),
    "menu:list": ("查看菜单配置", "菜单", False, []),
    "menu:create": ("创建菜单", "菜单", False, ["menu:list"]),
    "menu:update": ("修改菜单", "菜单", False, ["menu:list"]),
    "menu:delete": ("删除无子项菜单", "菜单", False, ["menu:list"]),
    "group:list": ("查看授权范围内的组", "组", True, []),
    "group:create": ("创建组", "组", True, []),
    "group:update": ("修改组及角色", "组", True, []),
    "group:delete": ("软删除组", "组", True, []),
    "group:member:update": ("维护组成员", "组", True, ["group:list", "user:assign_role"]),
    "delegation:view": ("查看管理员委派范围", "委派", True, []),
    "delegation:update": ("设置管理员委派范围", "委派", True, []),
    "account_type:update": ("变更管理员身份", "身份", True, []),
}
SUPER_ONLY = {
    code
    for code in PERMISSIONS
    if code.startswith(("role:", "delegation:")) and not code.endswith(":list")
} | {"group:create", "group:update", "group:delete", "account_type:update", "delegation:view"}
SPECIAL = {"user:create_admin"}
ADMIN_PERMISSIONS = {
    "user:list",
    "user:create",
    "user:update",
    "user:delete",
    "user:assign_role",
    "user:assign_permission",
    "user:reset_password",
    "role:list",
    "permission:list",
    "menu:list",
    "group:list",
    "group:member:update",
    "approval_rule:manage",
    "ops:view",
}
ROLES = {
    "EMPLOYEE": ("默认员工", set()),
    "APPROVER": ("采购审批人", BASE | {"approval:use"}),
    "PROCUREMENT": (
        "采购员",
        BASE | {"supplier:view", "supplier:manage", "procurement:fulfill", "procurement:copy:view"},
    ),
    "ADMIN": (
        "原有业务管理员",
        BASE
        | ADMIN_PERMISSIONS
        | {"knowledge:category:manage", "inventory:manage", "supplier:view", "supplier:manage"},
    ),
    "TECH_ADMIN": ("技术运维", BASE | {"ops:view"}),
    "SUPER_ADMIN": ("受保护超级管理员", set()),
    "admin_base": ("管理员基础能力", {"user:create"}),
}
# Runtime roles used by existing object-level services. Identity is never inferred from these.
BUSINESS_ROLES = {"EMPLOYEE", "APPROVER", "PROCUREMENT", "TECH_ADMIN"}
COMPONENTS = {
    "dashboard": ("工作台", "/", []),
    "assistant": ("AI 采购助手", "/assistant", []),
    "knowledge": ("企业知识库", "/knowledge", ["knowledge:use"]),
    "procurements": ("采购申请", "/procurements", ["procurement:use"]),
    "inventory": ("库存目录", "/inventory", ["inventory:view"]),
    "approvals": ("我的审批", "/approvals", ["approval:use"]),
    "procurement-copies": ("抄送我的", "/procurement-copies", ["procurement:copy:view"]),
    "suppliers": ("供应商报价", "/suppliers", ["supplier:view"]),
    "approval-rules": ("审批规则", "/admin/approval-rules", ["approval_rule:manage"]),
    "account-security": (
        "账号与安全",
        "/admin/account-security",
        ["user:list", "user:reset_password"],
    ),
    "workflow-runs": ("工作流运行", "/workflows/runs", ["ops:view"]),
    "agent-runs": ("模型运行", "/agent-runs", ["ops:view"]),
    "mcp-tools": ("MCP 工具", "/tools", ["ops:view"]),
    "access-users": ("用户管理", "/admin/access/users", ["user:list"]),
    "access-create": ("新建用户", "/admin/access/create", ["user:create"]),
    "access-roles": ("角色管理", "/admin/access/roles", ["role:list"]),
    "access-permissions": ("权限目录", "/admin/access/permissions", ["permission:list"]),
    "access-groups": ("用户组", "/admin/access/groups", ["group:list"]),
    "access-menus": ("菜单管理", "/admin/access/menus", ["menu:list"]),
    "access-delegation": ("管理员委派", "/admin/access/delegation", ["delegation:view"]),
    "my-access": ("我的权限", "/my-access", []),
}
