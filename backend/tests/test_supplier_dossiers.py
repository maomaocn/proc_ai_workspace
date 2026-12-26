import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.models.approval import AuditEvent
from app.models.knowledge import KnowledgeDocument
from app.models.procurement import InventoryItem, PurchaseRequest, Supplier, SupplierQuote
from app.models.supplier_dossier import SupplierDossierDraft
from app.services.supplier_dossier import process_extraction
from tests import test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.knowledge_helpers import upload_ready_document
from tests.test_m4_api import auth, draft_payload, login

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def upload_extract(client, session, owner, text, name="供应商资料.md"):
    collection = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(owner),
        json={"name": f"档案流程-{uuid.uuid4().hex[:8]}"},
    )
    assert collection.status_code == 201, collection.text
    collection = collection.json()
    document = await upload_ready_document(
        client, auth(owner), collection["id"], (name, text.encode(), "text/markdown")
    )
    job = (
        await client.get(
            f"/api/v1/knowledge/documents/{document['id']}/supplier-extraction", headers=auth(owner)
        )
    ).json()
    assert job and job["status"] == "PENDING"

    @asynccontextmanager
    async def factory():
        yield session

    await process_extraction(uuid.UUID(job["id"]), factory)
    result = (
        await client.get(
            f"/api/v1/knowledge/documents/{document['id']}/supplier-extraction", headers=auth(owner)
        )
    ).json()
    assert result["status"] == "READY", result
    return collection, document, result


def payload(draft, *, name=None, demo=True, **changes):
    profile = {
        key: draft["proposed"][key]
        for key in (
            "name",
            "credit_code",
            "contact",
            "phone",
            "email",
            "address",
            "categories",
            "notes",
        )
    }
    if name:
        profile["name"] = name
    return {
        "version": draft["version"],
        "action": "CREATE",
        "supplier_id": None,
        "profile": profile,
        "demo_data": demo,
        "confirmed_identity": True,
        "review_comment": "TEST人工核对主体与原文资料",
        "quote": None,
        **changes,
    }


async def grant(client, owner, collection, buyer_id):
    response = await client.post(
        f"/api/v1/knowledge/collections/{collection['id']}/supplier-reviewers",
        headers=auth(owner),
        json={"reviewer_id": str(buyer_id)},
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_private_upload_extraction_grant_confirm_quote_is_atomic_idempotent_and_audited(
    context,
):
    client, session = context
    owner, buyer = await login(client, "employee"), await login(client, "procurement")
    buyer_id = (await client.get("/api/v1/auth/me", headers=auth(buyer))).json()["id"]
    before = await session.scalar(select(func.count()).select_from(Supplier))
    collection, document, job = await upload_extract(
        client,
        session,
        owner,
        "# TEST-供应商测试资料\n## TEST甲方设备（虚构）\n联系人：张三\n电话：13800000001\n"
        "单价3000元；可供数量20台；7个工作日交付；3年保修。\n"
        "## TEST乙方设备（虚构）\n联系人：李四\n电话：13800000002\n单价3200元；可供数量20台。",
    )
    assert len(job["drafts"]) == 2
    drafts = {d["proposed"]["name"]: d for d in job["drafts"]}
    first = drafts["TEST甲方设备（虚构）"]
    second = drafts["TEST乙方设备（虚构）"]
    assert first["proposed"]["contact"] == "张三" and second["proposed"]["contact"] == "李四"
    assert await session.scalar(select(func.count()).select_from(Supplier)) == before
    assert (
        await client.post(
            f"/api/v1/supplier-dossiers/{first['id']}/confirm",
            headers=auth(owner),
            json=payload(first),
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/supplier-dossiers/{first['id']}", headers=auth(buyer))
    ).status_code == 403
    assert not (await client.get("/api/v1/supplier-dossiers", headers=auth(buyer))).json()["items"]
    await grant(client, owner, collection, buyer_id)
    item = await session.scalar(select(InventoryItem).where(InventoryItem.active.is_(True)))
    body = payload(
        first,
        quote={
            "inventory_item_id": str(item.id),
            "unit_price": "3000.00",
            "currency": "CNY",
            "available_qty": 20,
            "specification": item.model,
            "terms": "TEST含税含运，七个工作日交付",
            "quoted_at": datetime.now(UTC).isoformat(),
            "valid_until": None,
            "confirmed": False,
        },
    )
    bad = await client.post(
        f"/api/v1/supplier-dossiers/{first['id']}/confirm", headers=auth(buyer), json=body
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "QUOTE_REVIEW_REQUIRED"
    assert await session.scalar(select(func.count()).select_from(Supplier)) == before
    body["quote"]["confirmed"] = True
    response = await client.post(
        f"/api/v1/supplier-dossiers/{first['id']}/confirm", headers=auth(buyer), json=body
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "CONFIRMED" and result["quote_id"]
    again = await client.post(
        f"/api/v1/supplier-dossiers/{first['id']}/confirm", headers=auth(buyer), json=body
    )
    assert again.status_code == 200 and again.json()["quote_id"] == result["quote_id"]
    assert await session.scalar(select(func.count()).select_from(Supplier)) == before + 1
    assert (
        await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.action == "SUPPLIER_DOSSIER_CONFIRMED",
                AuditEvent.resource_id == uuid.UUID(first["id"]),
            )
        )
        == 1
    )
    quote = await session.get(SupplierQuote, uuid.UUID(result["quote_id"]))
    assert quote.source_type == "DEMO"
    assert "张三" not in str(quote.evidence) and document["filename"] not in str(quote.evidence)
    body["review_comment"] = "另一种核对结果"
    assert (
        await client.post(
            f"/api/v1/supplier-dossiers/{first['id']}/confirm", headers=auth(buyer), json=body
        )
    ).status_code == 409
    revoked = await client.delete(
        f"/api/v1/knowledge/collections/{collection['id']}/supplier-reviewers/{buyer_id}",
        headers=auth(owner),
    )
    assert revoked.status_code == 200
    assert (
        await client.post(
            f"/api/v1/supplier-dossiers/{second['id']}/confirm",
            headers=auth(buyer),
            json=payload(second),
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_demo_source_cannot_become_real_and_source_revision_prevents_review(context):
    client, session = context
    owner, admin = await login(client, "employee"), await login(client, "admin")
    _, doc, job = await upload_extract(
        client, session, owner, "## TEST虚构设备（虚构）\n单价3000元；可供数量20台。"
    )
    draft = job["drafts"][0]
    denied = await client.post(
        f"/api/v1/supplier-dossiers/{draft['id']}/confirm",
        headers=auth(admin),
        json=payload(draft, demo=False),
    )
    assert denied.status_code == 422 and denied.json()["error"]["code"] == "DEMO_SOURCE_NOT_REAL"
    await session.execute(
        update(KnowledgeDocument)
        .where(KnowledgeDocument.id == uuid.UUID(doc["id"]))
        .values(index_version=2)
    )
    await session.commit()
    stale = await client.post(
        f"/api/v1/supplier-dossiers/{draft['id']}/confirm", headers=auth(admin), json=payload(draft)
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "SOURCE_STALE"


@pytest.mark.asyncio
async def test_real_quote_requires_manual_currency_validity_and_source_link(context):
    client, session = context
    owner, admin = await login(client, "employee"), await login(client, "admin")
    _, doc, job = await upload_extract(
        client,
        session,
        owner,
        "## 已核对设备有限公司\n联系人：档案联系人\n单价3000元；可供数量20台。",
        "私有原始资料.md",
    )
    draft = job["drafts"][0]
    item = await session.scalar(select(InventoryItem).where(InventoryItem.active.is_(True)))
    body = payload(
        draft,
        demo=False,
        quote={
            "inventory_item_id": str(item.id),
            "unit_price": "3000.00",
            "currency": "CNY",
            "available_qty": 20,
            "specification": item.model,
            "terms": "人工核对含税含运",
            "quoted_at": datetime.now(UTC).isoformat(),
            "valid_until": None,
            "confirmed": True,
        },
    )
    bad = await client.post(
        f"/api/v1/supplier-dossiers/{draft['id']}/confirm", headers=auth(admin), json=body
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "QUOTE_EXPIRED"
    body["quote"]["valid_until"] = (datetime.now(UTC) + timedelta(hours=12)).isoformat()
    saved = await client.post(
        f"/api/v1/supplier-dossiers/{draft['id']}/confirm", headers=auth(admin), json=body
    )
    assert saved.status_code == 200, saved.text
    quote = await session.get(SupplierQuote, uuid.UUID(saved.json()["quote_id"]))
    assert quote.source_type == "MANUAL_CONFIRMED" and quote.currency == "CNY"
    assert quote.evidence["source_document_id"] == doc["id"]
    assert "私有原始资料" not in str(quote.evidence)


@pytest.mark.asyncio
async def test_ledger_alias_does_not_change_knowledge_shortlist_or_report_signature(context):
    client, session = context
    owner, admin = await login(client, "employee"), await login(client, "admin")
    name = "TEST原文别名有限公司（虚构）"
    incomplete = "TEST缺字段别名有限公司（虚构）"
    collection, doc, job = await upload_extract(
        client,
        session,
        owner,
        f"## {name}\n供货品类：笔记本电脑；工商登记状态：存续。"
        "单价3000元；可供数量20台；7个工作日交付；3年保修。\n"
        f"## {incomplete}\n单价2900元；可供数量20台；7个工作日交付；3年保修。",
    )
    existing = await session.scalar(
        select(Supplier).where(Supplier.demo_data.is_(True)).order_by(Supplier.name)
    )
    purchase = (
        await client.post("/api/v1/procurements", headers=auth(owner), json=draft_payload())
    ).json()
    await session.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(purchase["id"]))
        .values(knowledge_collection_ids=[collection["id"]])
    )
    await session.commit()
    before_analysis = await complete_analysis(client, owner, purchase)
    before = before_analysis["report"]["facts"]
    assert {draft["proposed"]["name"] for draft in job["drafts"]} == {name, incomplete}
    for draft in job["drafts"]:
        body = payload(draft, name=existing.name, action="LINK", supplier_id=str(existing.id))
        saved = await client.post(
            f"/api/v1/supplier-dossiers/{draft['id']}/confirm", headers=auth(admin), json=body
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["supplier_id"] == str(existing.id)
    after = (await complete_analysis(client, owner, purchase))["report"]["facts"]

    for facts in (before, after):
        review = facts["supplier_review"]
        assert review["selection_basis"] == "KNOWLEDGE" and review["shortlisted_count"] == 1
        rows = {row["name"]: row for row in review["ranking"]}
        assert set(rows) == {name, incomplete}
        assert rows[name]["shortlisted"] and rows[name]["linked_supplier_id"] is None
        assert not rows[incomplete]["shortlisted"]
        assert "经营状态待核验" in rows[incomplete]["selection_reason"]
        quote = facts["knowledge_quotes"][0]
        assert quote["supplier"] == name and quote["total_price"] == "30000.00"
        assert facts["sources"][quote["source"]]["document_id"] == doc["id"]
    assert after["supplier_review"]["shortlist_ids"] == before["supplier_review"]["shortlist_ids"]
    assert before["approval_quote_count"] == after["approval_quote_count"] == 1
    assert before["signature"] == after["signature"]


@pytest.mark.asyncio
async def test_credit_code_duplicate_rolls_back_and_reject_is_idempotent(context):
    client, session = context
    owner, admin = await login(client, "employee"), await login(client, "admin")
    _, _, job = await upload_extract(
        client,
        session,
        owner,
        "## TEST一号设备（虚构）\n单价3000元。\n## TEST二号设备（虚构）\n单价3200元。",
    )
    first, second = job["drafts"]
    body = payload(first)
    body["profile"]["credit_code"] = "91310000123456789A"
    assert (
        await client.post(
            f"/api/v1/supplier-dossiers/{first['id']}/confirm", headers=auth(admin), json=body
        )
    ).status_code == 200
    body = payload(second)
    body["profile"]["credit_code"] = "91310000123456789A"
    duplicate = await client.post(
        f"/api/v1/supplier-dossiers/{second['id']}/confirm", headers=auth(admin), json=body
    )
    assert duplicate.status_code == 409
    current = (
        await client.get(f"/api/v1/supplier-dossiers/{second['id']}", headers=auth(admin))
    ).json()
    assert current["status"] == "PENDING"
    rejection = {"version": current["version"], "reason": "TEST不属于本次供应商"}
    rejected = await client.post(
        f"/api/v1/supplier-dossiers/{second['id']}/reject", headers=auth(admin), json=rejection
    )
    again = await client.post(
        f"/api/v1/supplier-dossiers/{second['id']}/reject", headers=auth(admin), json=rejection
    )
    assert rejected.status_code == again.status_code == 200
    assert (await session.get(SupplierDossierDraft, uuid.UUID(second["id"]))).status == "REJECTED"
