"""Retained rows, active uniqueness, no authorization resurrection, and role-group migration."""

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import Boolean, delete, func, select, text

from app.db.base import Base
from app.db.soft_delete import get_history, get_live
from app.models.approval import AuditEvent
from app.models.identity import User, UserRole
from app.models.knowledge import (
    KnowledgeCategory,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
)
from app.models.rbac import (
    GroupPermission,
    Role,
    RolePermission,
)
from tests import test_m4_api
from tests.test_access_management import catalogs, change, member, new_user
from tests.test_account_security import login
from tests.test_group_permissions import direct_group

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def retained(db, table, identifier):
    # Raw SQL deliberately verifies physical row existence independently of ORM live-row scopes.
    result = await db.scalar(
        text(f'SELECT is_delete FROM "{table}" WHERE id=:id'), {"id": uuid.UUID(str(identifier))}
    )
    assert result is True


def test_every_application_table_has_nonnullable_boolean_tombstone():
    assert len(Base.metadata.tables) >= 46
    for table in Base.metadata.tables.values():
        assert "is_delete" in table.c, table.name
        assert isinstance(table.c.is_delete.type, Boolean) and not table.c.is_delete.nullable
        assert str(table.c.is_delete.server_default.arg) == "false"


@pytest.mark.asyncio
async def test_deleted_menu_and_role_rows_remain_and_business_reads_hide_them(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    created = await client.post(
        "/api/v1/access/roles",
        headers=root,
        json=dict(
            code="LD" + uuid.uuid4().hex[:12], name="保留角色", permission_ids=[p["inventory:view"]]
        ),
    )
    rid = created.json()["id"]
    response = await client.request(
        "DELETE", "/api/v1/access/roles/" + rid, headers=root, json=change()
    )
    assert response.status_code == 200 and response.json()["is_delete"]
    await retained(db, "roles", rid)
    assert await get_live(db, Role, uuid.UUID(rid)) is None
    assert (
        await db.scalar(
            select(func.count())
            .select_from(RolePermission)
            .where(RolePermission.role_id == uuid.UUID(rid))
        )
        == 0
    )
    assert (
        await db.scalar(
            text("SELECT count(*) FROM role_permissions WHERE role_id=:id AND is_delete"),
            {"id": uuid.UUID(rid)},
        )
        == 1
    )
    menu = (await client.get("/api/v1/access/menus", headers=root)).json()
    row = next(x for x in menu["items"] if x.get("component_key") == "inventory")
    response = await client.request(
        "DELETE", "/api/v1/access/menus/" + row["id"], headers=root, json=change(row["version"])
    )
    assert response.status_code == 200, response.text
    await retained(db, "menus", row["id"])
    replacement = await client.post(
        "/api/v1/access/menus",
        headers=root,
        json=dict(
            name="重新建立库存入口",
            kind="PAGE",
            component_key="inventory",
            permission_ids=[p["inventory:view"]],
        ),
    )
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["id"] != row["id"]


@pytest.mark.asyncio
async def test_category_deletion_retains_row_and_active_name_can_be_reused(context):
    client, db = context
    h = await login(client)
    body = dict(name="可重建分类" + uuid.uuid4().hex[:8], scope="PERSONAL")
    first = await client.post("/api/v1/knowledge/categories", headers=h, json=body)
    assert first.status_code == 201, first.text
    identifier = first.json()["id"]
    assert (
        await client.delete("/api/v1/knowledge/categories/" + identifier, headers=h)
    ).status_code == 204
    await retained(db, "knowledge_categories", identifier)
    assert await get_live(db, KnowledgeCategory, uuid.UUID(identifier)) is None
    second = await client.post("/api/v1/knowledge/categories", headers=h, json=body)
    assert second.status_code == 201, second.text
    assert second.json()["id"] != identifier


@pytest.mark.asyncio
async def test_members_and_personal_grants_can_be_removed_and_regranted_without_erasing_history(
    context,
):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    user = await new_user(client, root)
    group = await direct_group(client, root, [p["supplier:view"]])
    token = await login(client, user["username"], password="TestOnlyPassword123!")
    for _ in range(3):
        await member(client, root, group, user, "ADD")
        assert (await client.get("/api/v1/suppliers", headers=token)).status_code == 200
        await member(client, root, group, user, "REMOVE")
        assert (await client.get("/api/v1/suppliers", headers=token)).status_code == 403
    totals = (
        await db.execute(
            text(
                "SELECT count(*),count(*) FILTER(WHERE is_delete) FROM user_group_members "
                "WHERE group_id=:g AND user_id=:u"
            ),
            {"g": uuid.UUID(group["id"]), "u": uuid.UUID(user["id"])},
        )
    ).one()
    assert totals == (3, 3)
    for _ in range(3):
        response = await client.put(
            "/api/v1/access/users/" + user["id"] + "/grants",
            headers=root,
            json=change(user["version"], permission_ids=[p["supplier:view"]]),
        )
        assert response.status_code == 200, response.text
        user["version"] = response.json()["version"]
        assert (await client.get("/api/v1/suppliers", headers=token)).status_code == 200
        response = await client.put(
            "/api/v1/access/users/" + user["id"] + "/grants",
            headers=root,
            json=change(user["version"]),
        )
        user["version"] = response.json()["version"]
        assert (await client.get("/api/v1/suppliers", headers=token)).status_code == 403
    assert (
        await db.scalar(
            text("SELECT count(*) FROM user_permissions WHERE user_id=:id AND is_delete"),
            {"id": uuid.UUID(user["id"])},
        )
        == 3
    )


@pytest.mark.asyncio
async def test_composite_group_permission_links_toggle_without_duplicate_or_hard_delete(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    group = await direct_group(client, root, [p["inventory:view"]])
    for _ in range(3):
        for permission_ids in [[], [p["inventory:view"]]]:
            response = await client.patch(
                "/api/v1/access/groups/" + group["id"],
                headers=root,
                json=change(
                    group["version"],
                    name=group["id"],
                    active=True,
                    role_ids=[],
                    permission_ids=permission_ids,
                ),
            )
            assert response.status_code == 200, response.text
            group["version"] = response.json()["version"]
            assert await db.scalar(
                select(func.count())
                .select_from(GroupPermission)
                .where(GroupPermission.group_id == uuid.UUID(group["id"]))
            ) == len(permission_ids)
    assert (
        await db.scalar(
            text("SELECT count(*) FROM group_permissions WHERE group_id=:id"),
            {"id": uuid.UUID(group["id"])},
        )
        == 1
    )
    assert (
        await db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.resource_id == uuid.UUID(group["id"]),
                AuditEvent.action == "access.group_changed",
            )
        )
        == 6
    )


@pytest.mark.asyncio
async def test_deleted_document_retains_source_and_chunks_but_cannot_be_retrieved(
    context, tmp_path: Path
):
    client, db = context
    root = await login(client, "superadmin")
    owner = await db.scalar(select(User).where(User.username == "admin"))
    library = KnowledgeCollection(
        name="逻辑删除原文" + uuid.uuid4().hex[:8],
        created_by=owner.id,
        visibility="PRIVATE",
        acl_entries=[],
    )
    db.add(library)
    await db.flush()
    source = tmp_path / "retained.md"
    source.write_text("不可物理擦除的知识库原文")
    pages = source.with_suffix(".md.pages.json")
    pages.write_text("[]")
    doc = KnowledgeDocument(
        collection_id=library.id,
        filename=source.name,
        sha256=uuid.uuid4().hex * 2,
        mime_type="text/markdown",
        size_bytes=source.stat().st_size,
        storage_path=str(source),
        uploaded_by=owner.id,
        status="READY",
        index_settings={},
        index_stage="READY",
        index_progress=100,
    )
    db.add(doc)
    await db.flush()
    chunk = KnowledgeChunk(
        document_id=doc.id, chunk_index=0, content="保留切片", vector_id=uuid.uuid4().hex
    )
    db.add(chunk)
    await db.commit()
    response = await client.delete("/api/v1/knowledge/documents/" + str(doc.id), headers=root)
    assert response.status_code == 200, response.text
    assert response.json()["is_delete"] and response.json()["status"] == "DELETED"
    assert source.read_text() == "不可物理擦除的知识库原文" and pages.exists()
    await retained(db, "knowledge_documents", doc.id)
    await retained(db, "knowledge_chunks", chunk.id)
    assert (
        await client.get("/api/v1/knowledge/documents/" + str(doc.id), headers=root)
    ).status_code == 404
    assert (
        await client.get("/api/v1/knowledge/documents/" + str(doc.id) + "/file", headers=root)
    ).status_code == 404


@pytest.mark.asyncio
async def test_deleted_owner_metadata_does_not_break_public_library_or_request_display(context):
    client, db = context
    root = await login(client, "superadmin")
    user = await new_user(client, root)
    library = KnowledgeCollection(
        name="删除账号后保留公开库" + uuid.uuid4().hex[:8],
        created_by=uuid.UUID(user["id"]),
        visibility="PUBLIC",
        publication_status="APPROVED",
        ever_public=True,
        acl_entries=[],
    )
    db.add(library)
    await db.commit()
    response = await client.request(
        "DELETE", "/api/v1/access/users/" + user["id"], headers=root, json=change()
    )
    assert response.status_code == 200, response.text
    assert await get_live(db, User, uuid.UUID(user["id"])) is None
    historical = await get_history(db, User, uuid.UUID(user["id"]))
    assert historical.is_delete and historical.username == user["username"]
    libraries = await client.get("/api/v1/knowledge/collections", headers=root)
    assert libraries.status_code == 200, libraries.text
    assert any(
        x["id"] == str(library.id) and x["creator_name"] == user["username"]
        for x in libraries.json()
    )


@pytest.mark.asyncio
async def test_sqlalchemy_delete_is_converted_and_direct_physical_delete_is_blocked(context):
    _, db = context
    r = Role(
        code="Guard" + uuid.uuid4().hex[:12], name="不准物理删除", active=True, is_builtin=False
    )
    db.add(r)
    await db.flush()
    connection = await db.connection()
    with pytest.raises(RuntimeError, match="Physical deletion"):
        await connection.execute(delete(Role).where(Role.id == r.id))
    assert await get_live(db, Role, r.id)
    await db.execute(delete(Role).where(Role.id == r.id))
    assert await get_live(db, Role, r.id) is None
    await retained(db, "roles", r.id)


@pytest.mark.asyncio
async def test_legacy_role_grants_live_only_in_groups_and_extra_permission_edit_preserves_them(
    context,
):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    manager = await db.scalar(select(User).where(User.username == "manager"))
    result = (await client.get("/api/v1/access/users/" + str(manager.id), headers=root)).json()
    inherited = next(r for r in result["roles"] if r["code"] == "APPROVER")
    assert inherited["source"] == "GROUP" and not inherited["editable"]
    assert inherited["group_id"] in {g["id"] for g in result["groups"]}
    assert (
        await db.scalar(
            select(func.count()).select_from(UserRole).where(UserRole.user_id == manager.id)
        )
        == 0
    )
    token = await login(client, "manager")
    response = await client.put(
        "/api/v1/access/users/" + str(manager.id) + "/grants",
        headers=root,
        json=change(manager.version, permission_ids=[p["menu:list"]]),
    )
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/approvals/tasks", headers=token)).status_code == 200
    result = (await client.get("/api/v1/access/users/" + str(manager.id), headers=root)).json()
    assert any(r["code"] == "APPROVER" and r["source"] == "GROUP" for r in result["roles"])
