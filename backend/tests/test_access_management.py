"""HTTP evidence for identity isolation, scoped grants, inheritance and immediate revocation."""

import os
import uuid

import pytest
from sqlalchemy import select

from app.models.approval import AuditEvent
from app.models.identity import User
from tests import test_m4_api
from tests.test_account_security import login

context = test_m4_api.context

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


def change(version=1, **kw):
    return dict(expected_version=version, reason="权限集成测试核验", confirmed=True, **kw)


async def catalogs(client, headers):
    p = await client.get("/api/v1/access/permissions", headers=headers)
    assert p.status_code == 200, p.text
    r = await client.get("/api/v1/access/roles", headers=headers)
    return {x["code"]: x["id"] for x in p.json()}, {x["code"]: x for x in r.json()}


async def new_user(client, headers, account_type="employee"):
    dept = (await client.get("/api/v1/access/departments", headers=headers)).json()[0]["id"]
    body = dict(
        username="rbac_" + uuid.uuid4().hex[:12],
        department_id=dept,
        password="TestOnlyPassword123!",
        confirm_password="TestOnlyPassword123!",
        confirmed=True,
        account_type=account_type,
    )
    if account_type == "admin":
        body["operator_password"] = "DemoPass123!"
    response = await client.post("/api/v1/access/users", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def custom_role(client, headers, pids, name="测试业务角色"):
    response = await client.post(
        "/api/v1/access/roles",
        headers=headers,
        json=dict(code="R" + uuid.uuid4().hex[:15], name=name, permission_ids=pids),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def new_group(client, headers, rids):
    code = "G" + uuid.uuid4().hex[:15]
    response = await client.post(
        "/api/v1/access/groups", headers=headers, json=dict(code=code, name=code, role_ids=rids)
    )
    assert response.status_code == 201, response.text
    return response.json()


async def member(client, headers, group, user, action="ADD"):
    response = await client.post(
        "/api/v1/access/groups/" + group["id"] + "/members",
        headers=headers,
        json=change(
            group["version"],
            user_id=user["id"],
            expected_user_version=user["version"],
            action=action,
        ),
    )
    assert response.status_code == 200, response.text
    group["version"] = response.json()["version"]
    user["version"] = response.json()["user_version"]


@pytest.mark.asyncio
async def test_employee_has_no_management_even_with_role_named_admin_and_unknown_fields(context):
    client, _ = context
    employee = await login(client)
    for path in ["users", "roles", "permissions", "groups", "menus", "departments"]:
        assert (await client.get("/api/v1/access/" + path, headers=employee)).status_code == 403
    superadmin = await login(client, "superadmin")
    p, _ = await catalogs(client, superadmin)
    user = await new_user(client, superadmin)
    rid = await custom_role(client, superadmin, [p["supplier:view"]], name="超级管理员")
    response = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants",
        headers=superadmin,
        json=change(role_ids=[rid]),
    )
    assert response.status_code == 200, response.text
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    me = (await client.get("/api/v1/access/me", headers=h)).json()
    assert me["user"]["account_type"] == "employee"
    assert "user:list" not in me["permissions"]
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 200
    assert (
        await client.post("/api/v1/suppliers", headers=h, json={"name": "越权供应商"})
    ).status_code == 403
    forbidden = await client.post(
        "/api/v1/access/groups", headers=h, json={"name": "管理员", "code": "forbidden"}
    )
    assert forbidden.status_code == 403
    dept = user["department"]["id"]
    injected = await client.post(
        "/api/v1/access/users",
        headers=superadmin,
        json=dict(
            username="x_admin",
            department_id=dept,
            password="LongPassword123!",
            confirm_password="LongPassword123!",
            confirmed=True,
            role_ids=[rid],
        ),
    )
    assert injected.status_code == 400


@pytest.mark.asyncio
async def test_multi_group_union_and_source_specific_removal_with_old_token(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    rid = await custom_role(client, root, [p["supplier:view"]])
    a, b = await new_group(client, root, [rid]), await new_group(client, root, [rid])
    await member(client, root, a, user)
    await member(client, root, b, user)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    me = (await client.get("/api/v1/access/me", headers=h)).json()
    sources = next(x for x in me["sources"] if x["code"] == "supplier:view")["sources"]
    assert len([x for x in sources if x["kind"] == "GROUP_ROLE"]) == 2
    await member(client, root, a, user, "REMOVE")
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 200
    await member(client, root, b, user, "REMOVE")
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 403
    detail = (await client.get("/api/v1/access/users/" + user["id"], headers=root)).json()
    assert detail["roles"] == []


@pytest.mark.asyncio
async def test_disabled_roles_and_groups_stop_contributing_without_relogin(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    rid = await custom_role(client, root, [p["supplier:view"]])
    group = await new_group(client, root, [rid])
    await member(client, root, group, user)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 200
    body = change(group["version"], name=group["id"], description="", active=False, role_ids=[rid])
    assert (
        await client.patch("/api/v1/access/groups/" + group["id"], headers=root, json=body)
    ).status_code == 200
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 403
    body.update(expected_version=group["version"] + 1, active=True)
    assert (
        await client.patch("/api/v1/access/groups/" + group["id"], headers=root, json=body)
    ).status_code == 200
    role = next(
        r for r in (await client.get("/api/v1/access/roles", headers=root)).json() if r["id"] == rid
    )
    assert (
        await client.patch(
            "/api/v1/access/roles/" + rid,
            headers=root,
            json=change(
                role["version"],
                name=role["name"],
                active=False,
                permission_ids=role["permission_ids"],
            ),
        )
    ).status_code == 200
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_admin_delegation_is_separate_and_creation_does_not_copy_capabilities(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, roles = await catalogs(client, root)
    admin = await new_user(client, root, "admin")
    a = await login(client, admin["username"], password="TestOnlyPassword123!")
    assert (await client.get("/api/v1/access/users", headers=a)).status_code == 403
    created = await new_user(client, a)
    response = await client.post(
        "/api/v1/access/users",
        headers=a,
        json=dict(
            username="x" + uuid.uuid4().hex[:8],
            department_id=created["department"]["id"],
            password="LongPassword123!",
            confirm_password="LongPassword123!",
            account_type="admin",
            operator_password="TestOnlyPassword123!",
            confirmed=True,
        ),
    )
    assert response.status_code == 403
    # Usable management abilities and grantable scope are independent.
    manage = await custom_role(
        client,
        root,
        [
            p["user:list"],
            p["user:assign_role"],
            p["user:assign_permission"],
            p["role:list"],
            p["permission:list"],
        ],
    )
    resp = await client.put(
        "/api/v1/access/users/" + admin["id"] + "/grants",
        headers=root,
        json=change(role_ids=[manage]),
    )
    assert resp.status_code == 200, resp.text
    admin["version"] = resp.json()["version"]
    rid = await custom_role(client, root, [p["supplier:view"]])
    resp = await client.put(
        "/api/v1/access/users/" + created["id"] + "/grants", headers=a, json=change(role_ids=[rid])
    )
    assert resp.status_code == 403
    scope = change(
        admin["version"],
        role_ids=[rid],
        permission_ids=[p["supplier:view"]],
        group_ids=[],
        operator_password="DemoPass123!",
        allow_create_admin=True,
    )
    resp = await client.put("/api/v1/access/delegations/" + admin["id"], headers=root, json=scope)
    assert resp.status_code == 200, resp.text
    assigned = await client.put(
        "/api/v1/access/users/" + created["id"] + "/grants", headers=a, json=change(role_ids=[rid])
    )
    assert assigned.status_code == 200, assigned.text
    # Creating an admin requires the actual operator password and yields admin_base only.
    body = dict(
        username="x" + uuid.uuid4().hex[:12],
        department_id=created["department"]["id"],
        password="LongPassword123!",
        confirm_password="LongPassword123!",
        account_type="admin",
        operator_password="TestOnlyPassword123!",
        confirmed=True,
    )
    resp = await client.post("/api/v1/access/users", headers=a, json=body)
    assert resp.status_code == 201, resp.text
    assert resp.json()["permissions"] == ["user:create"]
    assert (
        await client.get("/api/v1/access/users/" + resp.json()["id"], headers=a)
    ).status_code == 404
    scope["expected_version"] += 1
    scope["allow_create_admin"] = False
    assert (
        await client.put("/api/v1/access/delegations/" + admin["id"], headers=root, json=scope)
    ).status_code == 200
    body["username"] = "x" + uuid.uuid4().hex[:12]
    assert (await client.post("/api/v1/access/users", headers=a, json=body)).status_code == 403
    assert roles["EMPLOYEE"]["is_builtin"]


@pytest.mark.asyncio
async def test_only_owner_grantor_can_replace_own_source_and_system_role_is_protected(context):
    client, _ = context
    root = await login(client, "superadmin")
    admin = await login(client, "admin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    rid = await custom_role(client, root, [p["supplier:view"]])
    await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=root, json=change(role_ids=[rid])
    )
    detail = (await client.get("/api/v1/access/users/" + user["id"], headers=admin)).json()
    assert all(not item["editable"] for item in detail["roles"])
    # Clearing admin's own empty source cannot remove grants created by superadmin.
    cleared = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=admin, json=change(2)
    )
    assert cleared.status_code == 200, cleared.text
    detail = (await client.get("/api/v1/access/users/" + user["id"], headers=root)).json()
    assert all(r["source"] == "GROUP" for r in detail["roles"])
    assert any(r["role_id"] == rid and r["source"] == "GROUP" for r in detail["roles"])
    illegal = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants",
        headers=root,
        json=change(3, permission_ids=[p["user:list"]]),
    )
    assert illegal.status_code == 403


@pytest.mark.asyncio
async def test_version_idempotency_and_audit_are_atomic(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    key = str(uuid.uuid4())
    headers = {**root, "Idempotency-Key": key}
    body = change(permission_ids=[p["supplier:view"]])
    first = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=headers, json=body
    )
    repeat = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=headers, json=body
    )
    assert first.status_code == repeat.status_code == 200
    assert first.json() == repeat.json()
    conflict = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=headers, json=change()
    )
    assert conflict.status_code == 409
    stale = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants", headers=root, json=body
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    events = (
        await db.scalars(
            select(AuditEvent).where(
                AuditEvent.resource_id == uuid.UUID(user["id"]),
                AuditEvent.action == "access.grants_changed",
            )
        )
    ).all()
    assert len(events) == 1


@pytest.mark.asyncio
async def test_menu_and_permissions_are_independent_and_components_are_whitelisted(context):
    client, _ = context
    root = await login(client, "superadmin")
    employee = await login(client)
    data = (await client.get("/api/v1/access/menus", headers=root)).json()
    inventory = next(x for x in data["items"] if x.get("component_key") == "inventory")
    body = {
        k: inventory[k]
        for k in [
            "name",
            "kind",
            "component_key",
            "icon",
            "sort",
            "active",
            "hidden",
            "permission_ids",
        ]
    }
    body.update(change(inventory["version"]))
    body["hidden"] = True
    response = await client.patch(
        "/api/v1/access/menus/" + inventory["id"], headers=root, json=body
    )
    assert response.status_code == 200, response.text
    menus = (await client.get("/api/v1/access/me", headers=employee)).json()["menus"]
    assert "/inventory" not in [x["path"] for x in menus]
    assert (await client.get("/api/v1/inventory/items", headers=employee)).status_code == 200
    injected = await client.post(
        "/api/v1/access/menus", headers=root, json={"name": "inject", "component_key": "../../bad"}
    )
    assert injected.status_code == 400
    external = await client.post(
        "/api/v1/access/menus",
        headers=root,
        json={"name": "inject", "kind": "EXTERNAL", "external_url": "javascript:alert(1)"},
    )
    assert external.status_code == 400
    directory = await client.post(
        "/api/v1/access/menus", headers=root, json={"name": "目录", "kind": "DIRECTORY"}
    )
    assert directory.status_code == 201, directory.text
    cycle = await client.patch(
        "/api/v1/access/menus/" + directory.json()["id"],
        headers=root,
        json=change(name="目录", kind="DIRECTORY", parent_id=directory.json()["id"]),
    )
    assert cycle.status_code == 400


@pytest.mark.asyncio
async def test_soft_delete_revokes_sessions_and_superadmin_cannot_be_deleted(context):
    client, db = context
    root = await login(client, "superadmin")
    user = await new_user(client, root)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    deleted = await client.request(
        "DELETE", "/api/v1/access/users/" + user["id"], headers=root, json=change()
    )
    assert deleted.status_code == 200, deleted.text
    assert (await client.get("/api/v1/access/me", headers=h)).status_code == 401
    preserved = await db.get(
        User, uuid.UUID(user["id"]), execution_options={"include_deleted": True}
    )
    assert preserved.is_delete and preserved.deleted_at and not preserved.is_active
    super_id = (await client.get("/api/v1/access/me", headers=root)).json()["user"]["id"]
    assert (
        await client.request(
            "DELETE", "/api/v1/access/users/" + super_id, headers=root, json=change()
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_dependencies_and_system_group_membership_are_enforced(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    missing = await client.post(
        "/api/v1/access/roles",
        headers=root,
        json=dict(
            code="dep" + uuid.uuid4().hex[:10],
            name="依赖缺失",
            permission_ids=[p["supplier:manage"]],
        ),
    )
    assert missing.status_code == 400
    rid = await custom_role(client, root, [p["user:list"]])
    group = await new_group(client, root, [rid])
    employee = await new_user(client, root)
    forbidden = await client.post(
        "/api/v1/access/groups/" + group["id"] + "/members",
        headers=root,
        json=change(
            group["version"],
            user_id=employee["id"],
            expected_user_version=employee["version"],
            action="ADD",
        ),
    )
    assert forbidden.status_code == 403
    admin = await login(client, "admin")
    assert (
        await client.patch(
            "/api/v1/access/roles/" + rid,
            headers=admin,
            json=change(name="管理员越权修改角色", active=True, permission_ids=[p["user:list"]]),
        )
    ).status_code == 403
    special = await client.post(
        "/api/v1/access/roles",
        headers=root,
        json=dict(
            code="special" + uuid.uuid4().hex[:10],
            name="专项权限不能角色授予",
            permission_ids=[p["user:create"], p["user:create_admin"]],
        ),
    )
    assert special.status_code == 403


@pytest.mark.asyncio
async def test_identity_demotion_clears_own_system_grants_but_retains_grants_to_others(context):
    client, _ = context
    root = await login(client, "superadmin")
    admin = await new_user(client, root, "admin")
    h = await login(client, admin["username"], password="TestOnlyPassword123!")
    body = change(account_type="employee", operator_password="DemoPass123!")
    response = await client.put(
        "/api/v1/access/users/" + admin["id"] + "/account-type", headers=root, json=body
    )
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/access/me", headers=h)).status_code == 401
    fresh = await login(client, admin["username"], password="TestOnlyPassword123!")
    me = (await client.get("/api/v1/access/me", headers=fresh)).json()
    assert me["user"]["account_type"] == "employee"
    assert "user:create" not in me["permissions"]
    assert (await client.get("/api/v1/access/users", headers=fresh)).status_code == 403


@pytest.mark.asyncio
async def test_concurrent_role_edits_cannot_silently_overwrite_each_other(context):
    import asyncio

    from app.db.session import get_session
    from app.main import app

    client, _ = context
    previous = app.dependency_overrides.pop(get_session)
    try:
        root = await login(client, "superadmin")
        p, _ = await catalogs(client, root)
        rid = await custom_role(client, root, [p["supplier:view"]])
        responses = await asyncio.gather(
            *[
                client.patch(
                    "/api/v1/access/roles/" + rid,
                    headers=root,
                    json=change(
                        name="并发版本" + str(i), active=True, permission_ids=[p["supplier:view"]]
                    ),
                )
                for i in range(2)
            ]
        )
        assert sorted(r.status_code for r in responses) == [200, 409]
        rejected = next(r for r in responses if r.status_code == 409)
        assert rejected.json()["error"]["code"] == "VERSION_CONFLICT"
    finally:
        app.dependency_overrides[get_session] = previous


@pytest.mark.asyncio
async def test_superadmin_can_remove_historical_business_role_without_removing_employee_base(
    context,
):
    client, _ = context
    root = await login(client, "superadmin")
    listing = (await client.get("/api/v1/access/users?q=manager", headers=root)).json()
    manager = next(row for row in listing["items"] if row["username"] == "manager")
    old_token = await login(client, "manager")
    detail = (await client.get("/api/v1/access/users/" + manager["id"], headers=root)).json()
    approver = next(row for row in detail["roles"] if row["code"] == "APPROVER")
    employee = next(row for row in detail["roles"] if row["code"] == "EMPLOYEE")
    assert not approver["editable"] and not employee["editable"]
    assert approver["source"] == "GROUP"
    group = next(
        g
        for g in (await client.get("/api/v1/access/groups", headers=root)).json()
        if g["id"] == approver["group_id"]
    )
    removed = await client.post(
        "/api/v1/access/groups/" + group["id"] + "/members",
        headers=root,
        json=change(
            group["version"],
            user_id=manager["id"],
            expected_user_version=manager["version"],
            action="REMOVE",
        ),
    )
    assert removed.status_code == 200, removed.text
    assert (await client.get("/api/v1/approvals/tasks", headers=old_token)).status_code == 403
    detail = (await client.get("/api/v1/access/users/" + manager["id"], headers=root)).json()
    assert [row["code"] for row in detail["roles"]] == ["EMPLOYEE"]


@pytest.mark.asyncio
async def test_grant_options_explain_empty_delegation_and_filter_live_authority(context):
    from app.models.rbac import AdminGrantablePermission, AdminGrantableRole

    client, db = context
    admin = await login(client, "admin")
    root = await login(client, "superadmin")
    employee = await db.scalar(select(User).where(User.username == "employee"))
    operator = await db.scalar(select(User).where(User.username == "admin"))
    path = f"/api/v1/access/users/{employee.id}/grant-options"
    result = await client.get(path, headers=admin)
    assert result.status_code == 200, result.text
    assert result.json()["can_edit"] is False
    assert result.json()["role_ids"] == result.json()["permission_ids"] == []
    assert "管理员委派" in result.json()["reason"]
    p, _ = await catalogs(client, root)
    rid = await custom_role(client, root, [p["supplier:view"]])
    denied = await client.put(
        f"/api/v1/access/users/{employee.id}/grants",
        headers=admin,
        json=change(employee.version, role_ids=[rid]),
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["message"] == "超出管理员可授予范围"
    db.add(
        AdminGrantablePermission(admin_id=operator.id, permission_id=uuid.UUID(p["supplier:view"]))
    )
    db.add(AdminGrantableRole(admin_id=operator.id, role_id=uuid.UUID(rid)))
    await db.commit()
    result = await client.get(path, headers=admin)
    assert result.json()["can_edit"] is True
    assert result.json()["role_ids"] == [rid]
    assert result.json()["permission_ids"] == [p["supplier:view"]]
    user = await login(client)
    assert (await client.get(path, headers=user)).status_code == 403


@pytest.mark.asyncio
async def test_delegation_validation_lists_exact_missing_role_permissions_without_saving(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, roles = await catalogs(client, root)
    admin = await new_user(client, root, "admin")
    path = "/api/v1/access/delegations/" + admin["id"]
    before = (await client.get(path, headers=root)).json()
    payload = change(
        admin["version"],
        role_ids=[roles["APPROVER"]["id"]],
        permission_ids=[p["approval:use"]],
        operator_password="DemoPass123!",
    )
    response = await client.put(path, headers=root, json=payload)
    assert response.status_code == 400, response.text
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    missing = {row["code"] for row in error["details"]["missing_permissions"]}
    assert missing == {"knowledge:use", "inventory:view", "procurement:use"}
    assert error["details"]["roles"][0]["code"] == "APPROVER"
    assert "inventory:view" in error["message"] and "采购审批人" in error["message"]
    assert (await client.get(path, headers=root)).json() == before
    payload["permission_ids"] = roles["APPROVER"]["permission_ids"]
    response = await client.put(path, headers=root, json=payload)
    assert response.status_code == 200, response.text
    # A transfer scope does not itself grant these abilities to the administrator.
    target = (await client.get("/api/v1/access/users/" + admin["id"], headers=root)).json()
    assert "approval:use" not in target["user"]["permissions"]
