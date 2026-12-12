import os
import uuid

import pytest
from sqlalchemy import select

from app.models.procurement import PurchaseRequest
from tests import test_m2_api, test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.knowledge_helpers import upload_ready_document

client = test_m2_api.client
context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def token(client, name):
    return await test_m2_api.login(client, name)


def auth(value):
    return test_m2_api.headers(value)


async def library(client, user, name=None, category=None):
    r = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(user),
        json={
            "name": name or f"个人资料-{uuid.uuid4().hex[:8]}",
            "category_id": category,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


async def upload(
    client, user, row, content="耗材采购：笔记本电脑采购预算与审批要求，预算不超过6000元。"
):
    return await upload_ready_document(
        client, auth(user), row["id"], ("采购规则.md", content.encode(), "text/markdown")
    )


async def apply(client, user, row):
    r = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/publication",
        headers=auth(user),
        json={"reason": "供团队参考采购规格与审批要求"},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_personal_creation_ownership_same_names_and_private_category(client):
    employee, admin, manager = [
        await token(client, name) for name in ("employee", "admin", "manager")
    ]
    cat = await client.post(
        "/api/v1/knowledge/categories", headers=auth(employee), json={"name": "研发材料类01"}
    )
    assert cat.status_code == 201
    category = cat.json()["id"]
    mine = await library(client, employee, "同名个人知识库", category)
    assert mine["effective_permission"] == "ADMIN" and mine["publication_status"] == "NONE"
    assert mine["category_path"] == ["研发材料类01"]
    await library(client, admin, "同名个人知识库")
    assert (
        await client.post(
            "/api/v1/knowledge/collections", headers=auth(employee), json={"name": "同名个人知识库"}
        )
    ).status_code == 409
    assert mine["id"] not in {
        r["id"]
        for r in (await client.get("/api/v1/knowledge/collections", headers=auth(manager))).json()
    }
    assert category not in {
        r["id"]
        for r in (await client.get("/api/v1/knowledge/categories", headers=auth(manager))).json()
    }
    forbidden = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(employee),
        json={"name": "跳过公开审批", "visibility": "INTERNAL", "readable_by_roles": ["EMPLOYEE"]},
    )
    assert forbidden.status_code == 403
    assert (
        await client.post(
            "/api/v1/knowledge/collections",
            headers=auth(employee),
            json={"name": "直接公开", "visibility": "PUBLIC"},
        )
    ).status_code == 400
    doc = await upload(client, employee, mine)
    detail = await client.get("/api/v1/knowledge/documents/" + doc["id"], headers=auth(employee))
    assert (
        detail.json()["effective_permission"] == "ADMIN" and not detail.json()["collection_locked"]
    )


@pytest.mark.asyncio
async def test_publication_requires_review_locks_content_then_withdraw_revokes_shared_access(
    client,
):
    employee, admin, manager = [
        await token(client, name) for name in ("employee", "admin", "manager")
    ]
    category = (
        await client.post(
            "/api/v1/knowledge/categories",
            headers=auth(admin),
            json={"name": "耗材专用自定义类", "scope": "SHARED"},
        )
    ).json()["id"]
    row = await library(client, employee, category=category)
    doc = await upload(client, employee, row)
    request = await apply(client, employee, row)
    assert (await apply(client, employee, row))["id"] == request["id"]
    assert (
        await client.get("/api/v1/knowledge/documents/" + doc["id"], headers=auth(manager))
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/knowledge/collections/{row['id']}/publication",
            headers=auth(manager),
            json={"reason": "试图替他人发布"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/knowledge/publications/{request['id']}/decision",
            headers=auth(manager),
            json={"action": "APPROVE", "comment": "不能越权审核"},
        )
    ).status_code == 403
    for endpoint in ("reindex",):
        r = await client.post(
            f"/api/v1/knowledge/documents/{doc['id']}/{endpoint}", headers=auth(employee)
        )
        assert r.status_code == 409 and r.json()["error"]["code"] == "KNOWLEDGE_READ_ONLY"
    assert (
        await client.delete("/api/v1/knowledge/documents/" + doc["id"], headers=auth(employee))
    ).status_code == 409
    patch = {"name": "未经审核的新名称", "category_id": category, "description": ""}
    assert (
        await client.patch(
            f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee), json=patch
        )
    ).status_code == 409
    decision = {"action": "APPROVE", "comment": "已核对文档与公开范围"}
    approved = await client.post(
        f"/api/v1/knowledge/publications/{request['id']}/decision",
        headers=auth(admin),
        json=decision,
    )
    assert approved.status_code == 200, approved.text
    assert (
        await client.post(
            f"/api/v1/knowledge/publications/{request['id']}/decision",
            headers=auth(admin),
            json=decision,
        )
    ).status_code == 200
    public = next(
        r
        for r in (await client.get("/api/v1/knowledge/collections", headers=auth(manager))).json()
        if r["id"] == row["id"]
    )
    assert public["visibility"] == "PUBLIC" and public["effective_permission"] == "READ"
    assert category in {
        r["id"]
        for r in (await client.get("/api/v1/knowledge/categories", headers=auth(manager))).json()
    }
    detail = await client.get("/api/v1/knowledge/documents/" + doc["id"], headers=auth(manager))
    assert detail.status_code == 200 and detail.json()["collection_locked"]
    conversation = (
        await client.post(
            "/api/v1/chat/sessions",
            headers=auth(manager),
            json={"knowledge_collection_ids": [row["id"]]},
        )
    ).json()
    withdrawn = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/withdraw", headers=auth(employee)
    )
    assert withdrawn.status_code == 409
    withdrawal = await client.post(
        f"/api/v1/knowledge/collections/{row['id']}/change-requests",
        headers=auth(employee),
        json={"action": "WITHDRAW_PUBLICATION", "reason": "需要补充并修订资料"},
    )
    assert withdrawal.status_code == 201, withdrawal.text
    approved = await client.post(
        f"/api/v1/knowledge/change-requests/{withdrawal.json()['id']}/decision",
        headers=auth(manager),
        json={"action": "APPROVE", "comment": "同意撤回修订资料"},
    )
    assert approved.status_code == 200, approved.text
    assert (
        await client.get("/api/v1/knowledge/documents/" + doc["id"], headers=auth(manager))
    ).status_code == 403
    denied = await client.post(
        f"/api/v1/chat/sessions/{conversation['id']}/messages",
        headers=auth(manager),
        json={"content": "笔记本电脑采购预算"},
    )
    assert denied.status_code == 403
    assert (
        await client.patch(
            f"/api/v1/knowledge/collections/{row['id']}", headers=auth(employee), json=patch
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_admin_self_review_is_denied_and_rejection_preserves_private_editing(client):
    admin, employee = [await token(client, name) for name in ("admin", "employee")]
    own = await library(client, admin)
    await upload(client, admin, own)
    request = await apply(client, admin, own)
    denied = await client.post(
        f"/api/v1/knowledge/publications/{request['id']}/decision",
        headers=auth(admin),
        json={"action": "APPROVE", "comment": "试图自审自己的资料"},
    )
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"
    private = await library(client, employee)
    await upload(client, employee, private)
    first = await apply(client, employee, private)
    rejection = await client.post(
        f"/api/v1/knowledge/publications/{first['id']}/decision",
        headers=auth(admin),
        json={"action": "REJECT", "comment": "请补充资料来源后重新申请"},
    )
    assert rejection.status_code == 200 and rejection.json()["status"] == "REJECTED"
    await upload(client, employee, private, "研发耗材：补充了公开资料来源，仅用于测试。")
    second = await apply(client, employee, private)
    assert second["id"] != first["id"]
    history = (await client.get("/api/v1/knowledge/publications", headers=auth(employee))).json()
    assert any(r["id"] == first["id"] and r["status"] == "REJECTED" for r in history)


@pytest.mark.asyncio
async def test_category_selection_scopes_chat_rag_and_freezes_scope_into_following_analysis(
    context,
):
    client, db = context
    employee = await token(client, "employee")
    categories = (await client.get("/api/v1/knowledge/categories", headers=auth(employee))).json()
    research = next(c["id"] for c in categories if c["name"] == "研发材料类")
    consumables = next(c["id"] for c in categories if c["name"] == "耗材")
    office = next(c["id"] for c in categories if c["name"] == "办公用品类")
    a = await library(client, employee, category=consumables)
    b = await library(client, employee, category=research)
    doc_a = await upload(
        client, employee, a, "笔记本电脑采购预算与审批要求：耗材资料A，单价上限6000元。"
    )
    await upload(client, employee, b, "笔记本电脑采购预算与审批要求：研发资料B，单价上限9000元。")
    conversation = await client.post(
        "/api/v1/chat/sessions",
        headers=auth(employee),
        json={"knowledge_category_id": research, "knowledge_collection_ids": [a["id"]]},
    )
    assert conversation.status_code == 201
    chat = conversation.json()
    base = f"/api/v1/chat/sessions/{chat['id']}"
    mismatch = await client.patch(
        base,
        headers=auth(employee),
        json={"knowledge_category_id": office, "knowledge_collection_ids": [a["id"]]},
    )
    assert (
        mismatch.status_code == 422
        and mismatch.json()["error"]["code"] == "KNOWLEDGE_CATEGORY_MISMATCH"
    )
    sent = await client.post(
        base + "/messages",
        headers=auth(employee),
        json={"content": "采购10台笔记本电脑，每台预算6000元，研发办公，采购预算与审批要求"},
    )
    assert sent.status_code == 200, sent.text
    response = sent.json()
    assert response["knowledge_result"]["hits"]
    assert {h["document_id"] for h in response["knowledge_result"]["hits"]} == {doc_a["id"]}
    await client.patch(base, headers=auth(employee), json={"knowledge_collection_ids": [b["id"]]})
    confirmed = await client.post(
        "/api/v1/chat/messages/" + response["assistant_message"]["id"] + "/confirm-intent",
        headers=auth(employee),
        json={
            "intent": {
                "category": "笔记本电脑",
                "item_description": "研发笔记本",
                "quantity": 10,
                "unit_price_limit": "6000.00",
                "purpose": "研发办公",
            }
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    identifier = confirmed.json()["purchase_request_id"]
    purchase = await db.scalar(
        select(PurchaseRequest).where(PurchaseRequest.id == uuid.UUID(identifier))
    )
    assert purchase.knowledge_collection_ids == [a["id"]]
    draft = (await client.get("/api/v1/procurements/" + identifier, headers=auth(employee))).json()
    analysis = await complete_analysis(client, employee, draft)
    assert analysis["report"]["facts"]["knowledge_collection_ids"] == [a["id"]]
    assert {h["document_id"] for h in analysis["report"]["facts"]["policy"]["hits"]} == {
        doc_a["id"]
    }
    await client.patch(base, headers=auth(employee), json={"knowledge_collection_ids": []})
    empty = await client.post(
        base + "/messages", headers=auth(employee), json={"content": "笔记本电脑采购预算与审批要求"}
    )
    assert empty.status_code == 200
    assert empty.json()["knowledge_result"]["hits"] == []
    assert (
        empty.json()["assistant_message"]["payload_json"]["knowledge_scope"]["collection_ids"] == []
    )


@pytest.mark.asyncio
async def test_publication_approval_rejects_stale_document_snapshot(context):
    from sqlalchemy import update

    from app.models.knowledge import KnowledgeDocument

    client, db = context
    employee, admin = [await token(client, name) for name in ("employee", "admin")]
    row = await library(client, employee)
    doc = await upload(client, employee, row)
    request = await apply(client, employee, row)
    await db.execute(
        update(KnowledgeDocument)
        .where(KnowledgeDocument.id == uuid.UUID(doc["id"]))
        .values(index_version=2)
    )
    await db.commit()
    response = await client.post(
        f"/api/v1/knowledge/publications/{request['id']}/decision",
        headers=auth(admin),
        json={"action": "APPROVE", "comment": "核对文档版本"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PUBLICATION_STALE"
