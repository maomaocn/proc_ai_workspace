import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models.account_security import PasswordResetRequest, RememberSession
from app.models.approval import AuditEvent
from app.models.identity import User
from app.services.account_security import REMEMBER_COOKIE, secret_hash
from tests import test_m4_api

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def login(client, username="employee", remember=False, password="DemoPass123!"):
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, "remember": remember},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


async def request_reset(client, username="employee"):
    response = await client.post("/api/v1/auth/forgot-password", json={"username": username})
    assert response.status_code == 200, response.text
    return response


async def latest(client, headers, username="employee"):
    response = await client.get("/api/v1/admin/password-reset-requests", headers=headers)
    assert response.status_code == 200
    return next(row for row in response.json() if row["username"] == username)


async def review(client, headers, row, action="ISSUE", verified=True):
    return await client.post(
        f"/api/v1/admin/password-reset-requests/{row['id']}/decision",
        headers=headers,
        json={
            "action": action,
            "identity_verified": verified,
            "comment": "已通过独立渠道核验账号本人",
        },
    )


async def finish(client, code, username="employee", password="NewPrivatePassword123!"):
    return await client.post(
        "/api/v1/auth/reset-password",
        json={"username": username, "reset_code": code, "new_password": password},
    )


@pytest.mark.asyncio
async def test_remember_cookie_is_http_only_hashed_and_logout_revokes_it(context):
    client, db = context
    await login(client)
    assert (await client.post("/api/v1/auth/refresh")).json() is None
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": "employee", "password": "DemoPass123!", "remember": True},
    )
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=2592000" in cookie
    raw = client.cookies.get(REMEMBER_COOKIE)
    stored = await db.scalar(
        select(RememberSession).where(RememberSession.token_hash == secret_hash(raw))
    )
    assert stored and stored.token_hash != raw
    restored = await client.post("/api/v1/auth/refresh")
    assert restored.json()["user"]["username"] == "employee"
    assert restored.headers["cache-control"] == "no-store"
    assert (await client.post("/api/v1/auth/logout")).status_code == 204
    replay = await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"{REMEMBER_COOKIE}={raw}"}
    )
    assert replay.json() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["expired", "disabled", "version"])
async def test_persistent_login_rejects_expiry_disabled_accounts_and_old_versions(context, failure):
    client, db = context
    await login(client, remember=True)
    row = await db.scalar(select(RememberSession))
    user = await db.get(User, row.user_id)
    if failure == "expired":
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    elif failure == "disabled":
        user.is_active = False
    else:
        user.auth_version += 1
    await db.commit()
    assert (await client.post("/api/v1/auth/refresh")).json() is None


@pytest.mark.asyncio
async def test_recovery_does_not_reveal_account_existence_or_codes_and_deduplicates(context):
    client, db = context
    admin = await login(client, "admin")
    existing = await request_reset(client)
    unknown = await request_reset(client, "unknown-account")
    assert existing.json() == unknown.json()
    assert set(existing.json()) == {"message"}
    await request_reset(client)
    assert (
        await db.scalar(
            select(func.count())
            .select_from(PasswordResetRequest)
            .where(PasswordResetRequest.username == "employee")
        )
        == 1
    )
    rows = (await client.get("/api/v1/admin/password-reset-requests", headers=admin)).json()
    assert [row["username"] for row in rows] == ["employee"]
    assert "code_hash" not in rows[0] and "reset_code" not in rows[0]


@pytest.mark.asyncio
async def test_only_admins_review_and_identity_confirmation_and_no_self_review_are_enforced(
    context,
):
    client, _ = context
    admin = await login(client, "admin")
    await request_reset(client)
    row = await latest(client, admin)
    for name in ("employee", "manager", "approver", "procurement", "techadmin"):
        user = await login(client, name)
        assert (
            await client.get("/api/v1/admin/password-reset-requests", headers=user)
        ).status_code == 403
        assert (await review(client, user, row)).status_code == 403
    assert (await review(client, admin, row, verified=False)).status_code == 422
    await request_reset(client, "admin")
    own = await latest(client, admin, "admin")
    assert (await review(client, admin, own)).status_code == 403
    issued = await review(client, admin, row)
    assert issued.status_code == 200 and issued.json()["reset_code"]
    assert (await review(client, admin, row)).status_code == 409


@pytest.mark.asyncio
async def test_successful_reset_is_single_use_and_revokes_old_tokens_and_remembered_sessions(
    context,
):
    client, db = context
    admin = await login(client, "admin")
    employee = await login(client, remember=True)
    raw_cookie = client.cookies.get(REMEMBER_COOKIE)
    await request_reset(client)
    row = await latest(client, admin)
    issued = (await review(client, admin, row)).json()
    code = issued["reset_code"]
    assert (await finish(client, code, "manager")).status_code == 400
    assert (await finish(client, code)).status_code == 200
    assert (await finish(client, code)).status_code == 400
    assert (await client.get("/api/v1/auth/me", headers=employee)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=admin)).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/refresh", headers={"Cookie": f"{REMEMBER_COOKIE}={raw_cookie}"}
        )
    ).json() is None
    assert (
        await client.post(
            "/api/v1/auth/login", json={"username": "employee", "password": "DemoPass123!"}
        )
    ).status_code == 401
    await login(client, password="NewPrivatePassword123!")
    persisted = await db.get(PasswordResetRequest, uuid.UUID(row["id"]))
    assert persisted.status == "USED" and persisted.code_hash is None
    audits = (await db.scalars(select(AuditEvent).where(AuditEvent.action.like("auth.%")))).all()
    assert audits and all(
        code not in json.dumps(a.after_json)
        and "NewPrivatePassword" not in json.dumps(a.after_json)
        for a in audits
    )


@pytest.mark.asyncio
async def test_expired_and_bruteforced_codes_cannot_change_password(context):
    client, db = context
    admin = await login(client, "admin")
    await request_reset(client)
    row = await latest(client, admin)
    code = (await review(client, admin, row)).json()["reset_code"]
    for _ in range(5):
        assert (await finish(client, "wrong-reset-code")).status_code == 400
    assert (await finish(client, code)).status_code == 400
    persisted = await db.get(PasswordResetRequest, uuid.UUID(row["id"]))
    assert persisted.status == "LOCKED" and persisted.failed_attempts == 5
    await login(client)
    await request_reset(client)
    row = await latest(client, admin)
    code = (await review(client, admin, row)).json()["reset_code"]
    persisted = await db.get(PasswordResetRequest, uuid.UUID(row["id"]))
    persisted.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert (await finish(client, code)).status_code == 400
    await login(client)


@pytest.mark.asyncio
async def test_recovery_request_limit_and_rejection_preserve_existing_password(context):
    client, db = context
    admin = await login(client, "admin")
    for _ in range(3):
        await request_reset(client)
        row = await latest(client, admin)
        assert (await review(client, admin, row, "REJECT")).status_code == 200
    await request_reset(client)
    assert (
        await db.scalar(
            select(func.count())
            .select_from(PasswordResetRequest)
            .where(PasswordResetRequest.username == "employee")
        )
        == 3
    )
    await login(client)


@pytest.mark.asyncio
async def test_only_shared_categories_require_management_grant(context):
    from app.models.knowledge import KnowledgeCategory

    client, db = context
    admin = await login(client, "superadmin")
    employee = await login(client)
    user = await db.scalar(select(User).where(User.username == "employee"))
    shared = await db.scalar(select(KnowledgeCategory).where(KnowledgeCategory.is_system.is_(True)))
    for name in ("employee", "manager", "approver", "procurement", "techadmin"):
        headers = employee if name == "employee" else await login(client, name)
        assert (
            await client.post(
                "/api/v1/knowledge/categories",
                headers=headers,
                json={"name": "试图新增公共分类", "scope": "SHARED"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/knowledge/categories/{shared.id}",
                headers=headers,
                json={"name": "试图修改分类"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/admin/users/{user.id}/category-permission",
                headers=headers,
                json={"allowed": True},
            )
        ).status_code == 403
    granted = await client.patch(
        f"/api/v1/admin/users/{user.id}/category-permission", headers=admin, json={"allowed": True}
    )
    assert granted.status_code == 200 and granted.json()["can_manage_knowledge_categories"]
    created = await client.post(
        "/api/v1/knowledge/categories",
        headers=employee,
        json={"name": "指定人员创建的公共分类", "scope": "SHARED"},
    )
    assert created.status_code == 201 and created.json()["is_system"]
    renamed = await client.patch(
        f"/api/v1/knowledge/categories/{created.json()['id']}",
        headers=employee,
        json={"name": "指定人员修改分类"},
    )
    assert renamed.status_code == 200
    manager = await login(client, "manager")
    assert created.json()["id"] in {
        row["id"]
        for row in (await client.get("/api/v1/knowledge/categories", headers=manager)).json()
    }
    await client.patch(
        f"/api/v1/admin/users/{user.id}/category-permission", headers=admin, json={"allowed": False}
    )
    assert (
        await client.post(
            "/api/v1/knowledge/categories",
            headers=employee,
            json={"name": "撤销后新增", "scope": "SHARED"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/knowledge/categories/{created.json()['id']}",
            headers=employee,
            json={"name": "撤销后修改"},
        )
    ).status_code == 403
    own_library = await client.post(
        "/api/v1/knowledge/collections", headers=employee, json={"name": "仍可创建个人知识库"}
    )
    assert own_library.status_code == 201
    personal = await client.post(
        "/api/v1/knowledge/categories", headers=employee, json={"name": "撤权后仍能创建个人分类"}
    )
    assert personal.status_code == 201 and not personal.json()["is_system"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "username", ["employee", "manager", "approver", "procurement", "techadmin"]
)
async def test_every_user_can_manage_personal_categories_without_shared_permission(
    context, username
):
    client, _ = context
    own, other = await login(client, username), await login(client, "admin")
    categories = (await client.get("/api/v1/knowledge/categories", headers=own)).json()
    parent = next(row for row in categories if row["name"] == "耗材")
    response = await client.post(
        "/api/v1/knowledge/categories",
        headers=own,
        json={"name": "我自己的子类", "parent_id": parent["id"]},
    )
    assert response.status_code == 201
    row = response.json()
    assert not row["is_system"]
    own_id = (await client.get("/api/v1/auth/me", headers=own)).json()["id"]
    assert row["created_by"] == own_id
    child = await client.post(
        "/api/v1/knowledge/categories",
        headers=own,
        json={"name": "我的细分类", "parent_id": row["id"], "scope": "PERSONAL"},
    )
    assert child.status_code == 201
    renamed = await client.patch(
        f"/api/v1/knowledge/categories/{row['id']}",
        headers=own,
        json={"name": "我修改的子类", "scope": "SHARED", "is_system": True},
    )
    assert renamed.status_code == 200 and not renamed.json()["is_system"]
    assert (
        await client.patch(
            f"/api/v1/knowledge/categories/{row['id']}", headers=other, json={"name": "他人不能改"}
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/knowledge/categories",
            headers=other,
            json={
                "name": "公共类别不能挂在他人个人分类下",
                "parent_id": row["id"],
                "scope": "SHARED",
            },
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/knowledge/collections",
            headers=own,
            json={"name": "自己的资料", "category_id": child.json()["id"]},
        )
    ).status_code == 201
    observer = await login(client, "employee" if username != "employee" else "manager")
    assert row["id"] not in {
        item["id"]
        for item in (await client.get("/api/v1/knowledge/categories", headers=observer)).json()
    }


@pytest.mark.asyncio
async def test_admin_and_superadmin_manage_categories_but_web_creation_cannot_create_superadmin(
    context,
):
    client, _ = context
    admin, superadmin = await login(client, "admin"), await login(client, "superadmin")
    me = (await client.get("/api/v1/auth/me", headers=superadmin)).json()
    assert {"SUPER_ADMIN", "ADMIN"}.issubset(set(me["roles"]))
    for name, headers in (("管理员分类", admin), ("超级管理员分类", superadmin)):
        created = await client.post(
            "/api/v1/knowledge/categories", headers=headers, json={"name": name, "scope": "SHARED"}
        )
        assert created.status_code == 201
        assert (
            await client.patch(
                f"/api/v1/knowledge/categories/{created.json()['id']}",
                headers=headers,
                json={"name": name + "已修改"},
            )
        ).status_code == 200
    payload = {
        "username": "new-super-" + uuid.uuid4().hex[:8],
        "password": "NewSuperPassword123!",
        "department_id": me["department"]["id"],
        "roles": ["SUPER_ADMIN"],
    }
    assert (
        await client.post("/api/v1/admin/users", headers=admin, json=payload)
    ).status_code == 403
    assert (
        await client.post("/api/v1/admin/users", headers=superadmin, json=payload)
    ).status_code == 403
