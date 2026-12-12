import os
import uuid

import pytest
from sqlalchemy import select

from app.models.approval import AuditEvent
from app.models.knowledge import KnowledgeDocument
from tests import test_knowledge_catalog as catalog

client = catalog.client
context = catalog.context
auth = catalog.auth
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def accounts(client):
    return [
        await catalog.token(client, name) for name in ("employee", "admin", "manager", "approver")
    ]


async def published(client, employee, admin):
    row = await catalog.library(client, employee)
    doc = await catalog.upload(client, employee, row)
    request = await catalog.apply(client, employee, row)
    response = await client.post(
        f"/api/v1/knowledge/publications/{request['id']}/decision",
        headers=auth(admin),
        json={"action": "APPROVE", "comment": "内容核对通过"},
    )
    assert response.status_code == 200, response.text
    return row, doc


async def request_change(client, employee, row, action, **extra):
    response = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/change-requests",
        headers=auth(employee),
        json={"action": action, "reason": "资料需要修订或移除", **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def decide(client, user, request, action="APPROVE", comment="核对资料及影响后同意"):
    return await client.post(
        f"/api/v1/knowledge/change-requests/{request['id']}/decision",
        headers=auth(user),
        json={"action": action, "comment": comment},
    )


async def get_collection(client, user, row):
    rows = (await client.get("/api/v1/knowledge/collections", headers=auth(user))).json()
    return next((item for item in rows if item["id"] == row["id"]), None)


@pytest.mark.asyncio
async def test_owners_create_subcategories_and_delete_private_libraries(client):
    employee, admin, manager, _ = await accounts(client)
    categories = (await client.get("/api/v1/knowledge/categories", headers=auth(employee))).json()
    parent = next(cat for cat in categories if cat["name"] == "耗材")
    category = await client.post(
        "/api/v1/knowledge/categories",
        headers=auth(employee),
        json={"name": "电子耗材", "parent_id": parent["id"]},
    )
    assert category.status_code == 201
    row = await catalog.library(client, employee, category=category.json()["id"])
    assert not row["is_shared"]
    doc = await catalog.upload(client, employee, row)
    for user in (manager, admin):
        assert (
            await client.delete(f"/api/v1/knowledge/collections/{row['id']}", headers=auth(user))
        ).status_code == 403
    response = await client.delete(
        f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee)
    )
    assert response.status_code == 204, response.text
    assert await get_collection(client, employee, row) is None
    assert (
        await client.get(f"/api/v1/knowledge/documents/{doc['id']}", headers=auth(employee))
    ).status_code == 404
    await catalog.library(client, employee, name=row["name"])


@pytest.mark.asyncio
async def test_public_withdrawal_stays_public_until_department_approval_and_cannot_bypass_delete(
    client,
):
    employee, admin, manager, other_leader = await accounts(client)
    row, doc = await published(client, employee, admin)
    assert (
        await client.post(
            f"/api/v1/knowledge/collections/{row['id']}/withdraw", headers=auth(employee)
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee))
    ).status_code == 409
    request = await request_change(client, employee, row, "WITHDRAW_PUBLICATION")
    assert request["approver_name"] == "manager"
    assert (await request_change(client, employee, row, "WITHDRAW_PUBLICATION"))["id"] == request[
        "id"
    ]
    for user in (employee, admin, other_leader):
        assert (await decide(client, user, request)).status_code == 403
    assert (await get_collection(client, other_leader, row))["visibility"] == "PUBLIC"
    assert (
        await client.get(
            f"/api/v1/knowledge/documents/{doc['id']}/file", headers=auth(other_leader)
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/knowledge/collections/{row['id']}",
            headers=auth(employee),
            json={"name": row["name"], "category_id": row["category_id"]},
        )
    ).status_code == 409
    conflict = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/change-requests",
        headers=auth(employee),
        json={"action": "DELETE_COLLECTION", "reason": "同时请求删除"},
    )
    assert conflict.status_code == 409
    assert not any(
        r["id"] == request["id"]
        for r in (
            await client.get("/api/v1/knowledge/change-requests", headers=auth(other_leader))
        ).json()
    )
    approved = await decide(client, manager, request)
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"
    assert (await decide(client, manager, request)).status_code == 200

    assert (await decide(client, manager, request, action="REJECT")).status_code == 409
    private = await get_collection(client, employee, row)
    assert private["visibility"] == "PRIVATE" and private["ever_public"]
    assert await get_collection(client, other_leader, row) is None
    assert (
        await client.get(
            f"/api/v1/knowledge/documents/{doc['id']}/file", headers=auth(other_leader)
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee))
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/knowledge/documents/{doc['id']}", headers=auth(employee))
    ).status_code == 409


@pytest.mark.asyncio
async def test_rejection_preserves_public_library_and_approved_deletion_hides_every_access(
    context, monkeypatch, tmp_path
):
    from app.core.config import settings

    client, db = context
    monkeypatch.setattr(settings, "knowledge_upload_dir", str(tmp_path / "uploads"))
    employee, admin, manager, other_leader = await accounts(client)
    row, doc = await published(client, employee, admin)
    request = await request_change(client, employee, row, "DELETE_COLLECTION")
    assert (await decide(client, manager, request, "REJECT", "资料仍有使用需求")).status_code == 200
    assert (await get_collection(client, other_leader, row))["visibility"] == "PUBLIC"
    request = await request_change(client, employee, row, "DELETE_COLLECTION")
    assert (await decide(client, manager, request)).status_code == 200
    for user in (employee, admin, manager, other_leader):
        assert await get_collection(client, user, row) is None
        for suffix in ("", "/file", "/guide"):
            assert (
                await client.get(
                    f"/api/v1/knowledge/documents/{doc['id']}{suffix}", headers=auth(user)
                )
            ).status_code == 404
        assert (
            await client.post(
                "/api/v1/knowledge/search",
                headers=auth(user),
                json={"collection_id": row["id"], "query": "耗材采购"},
            )
        ).status_code == 404
    persisted = await db.get(
        KnowledgeDocument, uuid.UUID(doc["id"]), execution_options={"include_deleted": True}
    )
    assert (
        persisted.is_delete
        and persisted.status == "DELETED"
        and persisted.error_code == "DOCUMENT_DELETE_PENDING"
    )
    history = (await client.get("/api/v1/knowledge/change-requests", headers=auth(employee))).json()
    assert {r["status"] for r in history if r["collection_id"] == row["id"]} == {
        "APPROVED",
        "REJECTED",
    }
    assert await db.scalar(
        select(AuditEvent.id).where(AuditEvent.resource_id == uuid.UUID(row["id"]))
    )


@pytest.mark.asyncio
async def test_document_deletion_requires_approval_and_keeps_other_documents(client):
    employee, admin, manager, _ = await accounts(client)
    row = await catalog.library(client, employee)
    doc = await catalog.upload(client, employee, row)
    other = await catalog.upload(client, employee, row, "另一份采购规则：研发耗材资料。")
    publication = await catalog.apply(client, employee, row)
    await client.post(
        f"/api/v1/knowledge/publications/{publication['id']}/decision",
        headers=auth(admin),
        json={"action": "APPROVE", "comment": "核对通过"},
    )
    request = await request_change(client, employee, row, "DELETE_DOCUMENT", document_id=doc["id"])
    assert (await decide(client, manager, request)).status_code == 200
    assert (await get_collection(client, manager, row))["visibility"] == "PUBLIC"
    docs = (
        await client.get(
            "/api/v1/knowledge/documents",
            headers=auth(manager),
            params={"collection_id": row["id"]},
        )
    ).json()["items"]
    assert [item["id"] for item in docs] == [other["id"]]


@pytest.mark.asyncio
async def test_missing_leader_and_other_owners_cannot_apply_or_mutate_public_state(context):
    client, db = context
    employee, admin, manager, _ = await accounts(client)
    row, _ = await published(client, employee, admin)
    denied = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/change-requests",
        headers=auth(manager),
        json={"action": "DELETE_COLLECTION", "reason": "试图删除他人的库"},
    )
    assert denied.status_code == 403
    from app.models.identity import User

    leader = await db.scalar(select(User).where(User.username == "manager"))
    leader.is_active = False
    await db.commit()
    missing = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/change-requests",
        headers=auth(employee),
        json={"action": "WITHDRAW_PUBLICATION", "reason": "需要撤回修订"},
    )
    assert (
        missing.status_code == 409
        and missing.json()["error"]["code"] == "APPROVER_CONFIGURATION_MISSING"
    )
    assert (await get_collection(client, employee, row))["visibility"] == "PUBLIC"


@pytest.mark.asyncio
async def test_pending_publication_can_be_cancelled_without_leader_approval(client):
    employee, _, _, _ = await accounts(client)
    row = await catalog.library(client, employee)
    await catalog.upload(client, employee, row)
    await catalog.apply(client, employee, row)
    response = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/withdraw", headers=auth(employee)
    )
    assert response.status_code == 200 and response.json()["publication_status"] == "NONE"
    assert (
        await client.delete(f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee))
    ).status_code == 204


@pytest.mark.asyncio
async def test_busy_document_does_not_commit_approval_and_can_be_retried(client):
    from app.rag.locking import document_lock

    employee, admin, manager, _ = await accounts(client)
    row, doc = await published(client, employee, admin)
    request = await request_change(client, employee, row, "DELETE_COLLECTION")
    async with document_lock(uuid.UUID(doc["id"])):
        response = await decide(client, manager, request)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DOCUMENT_BUSY"
        requests = (
            await client.get("/api/v1/knowledge/change-requests", headers=auth(employee))
        ).json()
        assert next(item for item in requests if item["id"] == request["id"])["status"] == "PENDING"
        assert (await get_collection(client, employee, row))["visibility"] == "PUBLIC"
    assert (await decide(client, manager, request)).status_code == 200


@pytest.mark.asyncio
async def test_explicit_acl_sharing_is_reported_without_claiming_publication(client):
    employee, admin, _, _ = await accounts(client)
    response = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(admin),
        json={
            "name": "授权共享-" + uuid.uuid4().hex[:8],
            "visibility": "PRIVATE",
            "readable_by_roles": ["EMPLOYEE"],
        },
    )
    assert response.status_code == 201
    row = response.json()
    assert row["is_shared"] and row["visibility"] == "PRIVATE"
    assert row["publication_status"] == "NONE"
    assert (await get_collection(client, employee, row))["is_shared"]
