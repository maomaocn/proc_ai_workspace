"""Direct groups, personal extras, delegable menus, and unchanged privilege boundaries."""

import os
import uuid

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.models.identity import User
from app.models.rbac import GroupMember, GroupPermission, UserGroup
from app.tools.registry import tool_registry
from tests import test_m4_api
from tests.test_access_management import catalogs, change, member, new_user
from tests.test_account_security import login

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def direct_group(client, root, pids):
    code = "GD" + uuid.uuid4().hex[:14]
    response = await client.post(
        "/api/v1/access/groups", headers=root, json=dict(code=code, name=code, permission_ids=pids)
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_new_users_have_no_business_pages_and_direct_groups_select_different_pages(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    a, b = await new_user(client, root), await new_user(client, root)
    ha = await login(client, a["username"], password="TestOnlyPassword123!")
    hb = await login(client, b["username"], password="TestOnlyPassword123!")
    me = (await client.get("/api/v1/access/me", headers=ha)).json()
    assert me["permissions"] == []
    assert {m["component_key"] for m in me["menus"]} == {"dashboard", "assistant", "my-access"}
    assert (await client.get("/api/v1/inventory/items", headers=ha)).status_code == 403
    ga, gb = (
        await direct_group(client, root, [p["inventory:view"]]),
        await direct_group(client, root, [p["supplier:view"]]),
    )
    await member(client, root, ga, a)
    await member(client, root, gb, b)
    for headers, present, absent in [
        (ha, "inventory", "suppliers"),
        (hb, "suppliers", "inventory"),
    ]:
        result = (await client.get("/api/v1/access/me", headers=headers)).json()
        pages = {m["component_key"] for m in result["menus"]}
        assert present in pages and absent not in pages
        assert any(
            source["kind"] == "GROUP_PERMISSION"
            for row in result["sources"]
            for source in row["sources"]
        )
    assert (await client.get("/api/v1/access/users", headers=ha)).status_code == 403
    assert (
        await db.scalar(
            select(GroupPermission).where(GroupPermission.group_id == uuid.UUID(ga["id"]))
        )
    ) is not None


@pytest.mark.asyncio
async def test_extra_permission_survives_retiring_one_of_multiple_group_sources(context):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    a = await direct_group(client, root, [p["supplier:view"]])
    b = await direct_group(client, root, [p["supplier:view"]])
    await member(client, root, a, user)
    await member(client, root, b, user)
    response = await client.put(
        "/api/v1/access/users/" + user["id"] + "/grants",
        headers=root,
        json=change(user["version"], permission_ids=[p["supplier:view"]]),
    )
    assert response.status_code == 200, response.text
    user["version"] = response.json()["version"]
    result = (await client.get("/api/v1/access/me", headers=h)).json()
    row = next(row for row in result["sources"] if row["code"] == "supplier:view")
    assert [s["kind"] for s in row["sources"]].count("GROUP_PERMISSION") == 2
    await member(client, root, a, user, "REMOVE")
    await member(client, root, b, user, "REMOVE")
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 200
    assert (
        await client.put(
            "/api/v1/access/users/" + user["id"] + "/grants",
            headers=root,
            json=change(user["version"]),
        )
    ).status_code == 200
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "identity,source", [("employee", "GROUP"), ("employee", "DIRECT"), ("admin", "DIRECT")]
)
async def test_menu_management_can_be_granted_without_changing_management_identity(
    context, identity, source
):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root, identity)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    pids = [p["menu:list"], p["menu:create"], p["menu:update"], p["menu:delete"]]
    assert (await client.get("/api/v1/access/menus", headers=h)).status_code == 403
    if source == "GROUP":
        group = await direct_group(client, root, pids)
        await member(client, root, group, user)
    else:
        granted = await client.put(
            "/api/v1/access/users/" + user["id"] + "/grants",
            headers=root,
            json=change(permission_ids=pids),
        )
        assert granted.status_code == 200, granted.text
    result = (await client.get("/api/v1/access/me", headers=h)).json()
    assert result["user"]["account_type"] == identity
    assert "user:assign_permission" not in result["permissions"]
    assert any(m["component_key"] == "access-menus" for m in result["menus"])
    catalog = await client.get("/api/v1/access/menus", headers=h)
    assert catalog.status_code == 200 and catalog.json()["permission_options"]
    created = await client.post(
        "/api/v1/access/menus", headers=h, json=dict(name="授权人员维护目录", kind="DIRECTORY")
    )
    assert created.status_code == 201, created.text
    mid = created.json()["id"]
    changed = await client.patch(
        "/api/v1/access/menus/" + mid,
        headers=h,
        json=change(name="修改后的目录", kind="DIRECTORY", sort=123),
    )
    assert changed.status_code == 200, changed.text
    deleted = await client.request(
        "DELETE", "/api/v1/access/menus/" + mid, headers=h, json=change(2)
    )
    assert deleted.status_code == 200, deleted.text
    assert (await client.get("/api/v1/access/users", headers=h)).status_code == 403
    assert (
        await client.post(
            "/api/v1/access/groups", headers=h, json=dict(name="越权组", code="Forbidden")
        )
    ).status_code == 403
    if source == "GROUP":
        await member(client, root, group, user, "REMOVE")
        assert (await client.get("/api/v1/access/menus", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_direct_group_changes_revoke_old_tokens_and_legacy_client_preserves_direct_grants(
    context,
):
    client, _ = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    group = await direct_group(client, root, [p["supplier:view"]])
    await member(client, root, group, user)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    body = change(group["version"], name="保留直接权限", active=True, role_ids=[])
    response = await client.patch("/api/v1/access/groups/" + group["id"], headers=root, json=body)
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 200
    body.update(expected_version=response.json()["version"], permission_ids=[p["inventory:view"]])
    response = await client.patch("/api/v1/access/groups/" + group["id"], headers=root, json=body)
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/suppliers", headers=h)).status_code == 403
    assert (await client.get("/api/v1/inventory/items", headers=h)).status_code == 200
    body.update(expected_version=response.json()["version"], active=False)
    assert (
        await client.patch("/api/v1/access/groups/" + group["id"], headers=root, json=body)
    ).status_code == 200
    assert (await client.get("/api/v1/inventory/items", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_menu_only_group_does_not_unlock_procurement_tools_or_system_authorization(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    directory = (await client.get("/api/v1/access/permissions", headers=root)).json()
    assert next(p for p in directory if p["code"] == "menu:update")["assignable_to_group"]
    assert not next(p for p in directory if p["code"] == "delegation:update")["assignable_to_group"]
    user = await new_user(client, root)
    response = await client.post(
        "/api/v1/access/groups",
        headers=root,
        json=dict(
            code="MissingDep" + uuid.uuid4().hex[:8],
            name="缺少依赖",
            permission_ids=[p["menu:create"]],
        ),
    )
    assert response.status_code == 400
    group = await direct_group(client, root, [p["menu:list"], p["menu:update"]])
    await member(client, root, group, user)
    h = await login(client, user["username"], password="TestOnlyPassword123!")
    assert (await client.get("/api/v1/access/permissions", headers=h)).status_code == 403
    assert (
        await client.post("/api/v1/chat/parse-intent", headers=h, json={"text": "采购十台打印机"})
    ).status_code == 403
    actor = await db.get(User, uuid.UUID(user["id"]))
    with pytest.raises(AppError) as caught:
        await tool_registry.invoke("inventory.search", {"category": "打印机"}, actor, db)
    assert caught.value.status_code == 403
    forbidden = await direct_group(client, root, [p["user:list"]])
    response = await client.post(
        "/api/v1/access/groups/" + forbidden["id"] + "/members",
        headers=root,
        json=change(
            forbidden["version"],
            user_id=user["id"],
            expected_user_version=user["version"],
            action="ADD",
        ),
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_demo_initialization_keeps_retired_group_grants_retired(context):
    from app.db.seed import seed_demo_data

    client, db = context
    root = await login(client, "superadmin")
    employee = await db.scalar(select(User).where(User.username == "employee"))
    group = await db.scalar(select(UserGroup).where(UserGroup.code == "legacy_employee_access"))
    existing = await db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group.id, GroupMember.user_id == employee.id
        )
    )
    assert existing
    assert set(
        (await client.get("/api/v1/access/me", headers=await login(client))).json()["permissions"]
    ) >= {"knowledge:use", "procurement:use", "inventory:view"}
    # The independent seeder never re-adds existing account memberships; its transaction cannot
    # see this fixture's uncommitted deletion; verify the unchanged member path via HTTP.
    response = await client.post(
        "/api/v1/access/groups/" + str(group.id) + "/members",
        headers=root,
        json=change(
            group.version,
            user_id=str(employee.id),
            expected_user_version=employee.version,
            action="REMOVE",
        ),
    )
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/access/me", headers=await login(client))).json()[
        "permissions"
    ] == []
    await seed_demo_data()
    assert (await client.get("/api/v1/access/me", headers=await login(client))).json()[
        "permissions"
    ] == []
