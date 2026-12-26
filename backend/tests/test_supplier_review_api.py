import os
import uuid

import pytest
from sqlalchemy import select, update

from app.models.procurement import PurchaseRequest, Supplier
from tests import test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.knowledge_helpers import upload_ready_document
from tests.test_m4_api import auth, draft_payload, login

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def library(client, token, name):
    response = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(token),
        json={"name": name, "visibility": "PRIVATE"},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def document(client, token, collection, name, filename, *, operating_status=None):
    registration = f"经营状态：{operating_status}。" if operating_status else ""
    return await upload_ready_document(
        client,
        auth(token),
        collection["id"],
        (
            filename,
            (
                f"供应商名称：{name}\n供货品类：笔记本电脑；"
                "单价3000元；可供数量20台；7个工作日交付；3年保修。"
                f"{registration}"
            ).encode(),
            "text/markdown",
        ),
    )


@pytest.mark.asyncio
async def test_full_knowledge_scope_not_top_k_and_added_document_invalidates_report(context):
    client, session = context
    employee, admin = await login(client, "employee"), await login(client, "admin")
    own = await library(client, employee, "选中供应商资料")
    private = await library(client, admin, "禁止访问的供应商资料")
    await document(client, admin, private, "绝密供应商有限公司", "私有供应商.md")
    names = list((await session.scalars(select(Supplier.name).order_by(Supplier.name))).all())
    names += ["第四设备有限公司", "第五设备有限公司", "第六设备有限公司"]
    uploaded = [
        await document(
            client, employee, own, name, f"供应商{i}.md", operating_status="存续" if i < 2 else None
        )
        for i, name in enumerate(names)
    ]

    draft = (
        await client.post("/api/v1/procurements", headers=auth(employee), json=draft_payload())
    ).json()
    await session.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(draft["id"]))
        .values(knowledge_collection_ids=[own["id"]])
    )
    await session.commit()
    report = await complete_analysis(client, employee, draft)
    review = report["report"]["facts"]["supplier_review"]
    assert review["supplier_count"] == len(names) and review["document_count"] == len(uploaded)
    assert review["chunk_count"] >= len(uploaded) > 3
    assert review["shortlisted_count"] == 2
    assert all(row["linked_supplier_id"] is None for row in review["ranking"])
    assert all(
        "经营状态待核验" in row["selection_reason"]
        for row in review["ranking"]
        if not row["shortlisted"]
    )
    assert "绝密供应商" not in str(report)
    assert report["report"]["facts"]["supplier_collection_ids"] == [own["id"]]
    cited = {
        s["document_id"]
        for s in report["report"]["facts"]["sources"].values()
        if s["kind"] == "KNOWLEDGE_SUPPLIER"
    }
    assert cited == {d["id"] for d in uploaded}
    # New supplier documents must invalidate a frozen comparison even if RAG top-k is unchanged.
    await document(client, employee, own, "新增设备有限公司", "新增供应商.md")
    response = await client.post(
        f"/api/v1/procurements/{draft['id']}/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["id"]},
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "ANALYSIS_STALE"


@pytest.mark.asyncio
async def test_supplier_sources_remain_private_to_an_unassigned_employee(context):
    client, session = context
    employee, manager = await login(client, "employee"), await login(client, "manager")
    own = await library(client, employee, "个人供应商机密")
    await document(client, employee, own, "保密设备有限公司", "机密.md")
    draft = (
        await client.post("/api/v1/procurements", headers=auth(employee), json=draft_payload())
    ).json()
    await session.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(draft["id"]))
        .values(knowledge_collection_ids=[own["id"]])
    )
    await session.commit()
    report = await complete_analysis(client, employee, draft)
    response = await client.get(
        f"/api/v1/procurements/{draft['id']}/analyses/{report['id']}/report", headers=auth(manager)
    )
    assert response.status_code == 403
    assert report["report"]["facts"][
        "blockers"
    ]  # Unrelated inventory cannot bypass the knowledge shortlist.
    response = await client.post(
        f"/api/v1/procurements/{draft['id']}/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["id"]},
    )
    assert (
        response.status_code == 422
        and response.json()["error"]["code"] == "BUSINESS_RULE_VIOLATION"
    )


@pytest.mark.asyncio
async def test_unregistered_knowledge_supplier_is_shortlisted_priced_and_submitted(context):
    client, session = context
    employee = await login(client, "employee")
    own = await library(client, employee, "独立知识库报价")
    name = "知识库独立报价有限公司"
    await upload_ready_document(
        client,
        auth(employee),
        own["id"],
        (
            "独立供应商.md",
            (
                f"## {name}\n供应商名称：{name}\n"
                "供货品类：笔记本电脑；经营状态：存续。"
                "单价3000元；可供数量20台；交期3个工作日。"
            ).encode(),
            "text/markdown",
        ),
    )
    draft = (
        await client.post("/api/v1/procurements", headers=auth(employee), json=draft_payload())
    ).json()
    await session.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(draft["id"]))
        .values(knowledge_collection_ids=[own["id"]])
    )
    await session.commit()
    report = (await complete_analysis(client, employee, draft))["report"]
    facts = report["facts"]
    supplier = facts["supplier_review"]["ranking"][0]
    assert supplier["shortlisted"] and supplier["linked_supplier_id"] is None
    assert facts["candidates"] == [] and facts["blockers"] == []
    assert facts["approval_basis"] == "KNOWLEDGE" and facts["approval_quote_count"] == 1
    assert await session.scalar(select(Supplier.id).where(Supplier.name == name)) is None
    assert facts["knowledge_quotes"][0]["total_price"] == "30000.00"
    assert any(name in line for line in report["agents"]["price_agent"]["findings"])
    submission = await client.post(
        f"/api/v1/procurements/{draft['id']}/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["analysis_id"]},
    )
    assert submission.status_code == 200, submission.text
    assert submission.json()["purchase_status"] == "PENDING_APPROVAL"
    manager = await login(client, "manager")
    task_id = submission.json()["approval_tasks"][0]["id"]
    task = await client.get(f"/api/v1/approvals/tasks/{task_id}", headers=auth(manager))
    assert task.status_code == 200, task.text
    assert task.json()["procurement"]["submitted_report"] == report
    assert task.json()["procurement"]["candidates"] == []
