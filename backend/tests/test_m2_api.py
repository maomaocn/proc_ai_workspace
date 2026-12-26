import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis import supplier_review
from app.core.config import settings
from app.db.seed import DEMO_PASSWORD, seed_demo_data
from app.db.session import engine, get_session
from app.main import app
from app.rag import supplier_search
from app.rag.loader import ExtractedPage
from app.rag.service import knowledge_service
from app.rag.vector_store import get_vector_store
from tests.analysis_helpers import complete_analysis
from tests.knowledge_helpers import upload_ready_document

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true",
    reason="set RUN_DB_TESTS=true to run PostgreSQL integration tests",
)

SAMPLE_POLICY = """# 企业采购管理制度（Mock 演示）

办公笔记本电脑单台预算原则上不超过 6000 元。采购前应优先核对可用库存。

采购总金额不超过 10000 元时，由部门负责人进行一级审批。采购总金额超过 10000 元时，
必须依次完成部门负责人审批和财务审批。审批规则缺失时不得自动提交。

申请人不得审批本人提交的采购申请。所有操作必须记录审计事件。
"""


@pytest_asyncio.fixture
async def client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    await seed_demo_data()
    old_upload_dir = settings.knowledge_upload_dir
    old_chroma_path = settings.chroma_path
    old_collection_name = settings.chroma_collection_name
    settings.knowledge_upload_dir = str(tmp_path / "uploads")
    settings.chroma_path = str(tmp_path / "chroma")
    settings.chroma_collection_name = f"test-{uuid.uuid4().hex}"
    get_vector_store.cache_clear()

    async with engine.connect() as connection:
        transaction = await connection.begin()
        db_session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        async def override_session() -> AsyncIterator[AsyncSession]:
            yield db_session

        app.dependency_overrides[get_session] = override_session
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as test_client:
            yield test_client
        app.dependency_overrides.clear()
        await db_session.close()
        await transaction.rollback()

    get_vector_store.cache_clear()
    settings.knowledge_upload_dir = old_upload_dir
    settings.chroma_path = old_chroma_path
    settings.chroma_collection_name = old_collection_name


async def login(client: httpx.AsyncClient, username: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": DEMO_PASSWORD}
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def sample_policy() -> bytes:
    return SAMPLE_POLICY.encode()


@pytest.mark.asyncio
async def test_supplier_search_returns_the_correct_section_and_late_delivery_field(
    client, monkeypatch
):
    monkeypatch.setattr(settings, "rag_min_score", 0)
    token = await login(client, "admin")
    collection = await client.post(
        "/api/v1/knowledge/collections", headers=headers(token), json={"name": "供应商段落验收"}
    )
    assert collection.status_code == 201, collection.text
    cid = collection.json()["id"]
    source = (
        "## DEMO016 简签社办公设备有限公司（虚构）\n交货期：4个工作日。\n\n"
        "## DEMO017 纸岚桥办公设备有限公司（虚构）\n"
        f"公司背景：{'办公设备服务与技术记录。' * 45}\n"
        "报价详情：单价：3109元。可供数量：未注明。交货期：18个工作日。\n"
    )
    document = await upload_ready_document(
        client,
        headers(token),
        cid,
        ("供应商报价.md", source.encode(), "text/markdown"),
        index_settings='{"split_mode":"fixed","chunk_size":1000}',
    )
    (chunk,) = document["chunks"]
    assert chunk["content"].index("18个工作日") > 360

    async def search(query):
        response = await client.post(
            "/api/v1/knowledge/search",
            headers=headers(token),
            json={"collection_id": cid, "query": query, "top_k": 5},
        )
        assert response.status_code == 200, response.text
        return response.json()

    for query in ["DEMO017 的交期是多少个工作日？", "纸岚桥办公设备有限公司的交期是多少个工作日？"]:
        result = await search(query)
        assert result["has_sufficient_evidence"]
        assert "18个工作日" in result["answer"] and "4个工作日" not in result["answer"]
        (hit,) = result["hits"]
        assert hit["chunk_id"] == chunk["id"]
        assert hit["snippet"] == chunk["content"][hit["excerpt_start"] : hit["excerpt_end"]]
        assert hit["snippet"].startswith("## DEMO017") and "18个工作日" in hit["snippet"]
        assert "DEMO016" not in hit["snippet"] and "4个工作日" not in hit["snippet"]

    missing = await search("DEMO017 的可供数量是多少台？")
    assert not missing["has_sufficient_evidence"]
    assert all("DEMO016" not in hit["snippet"] for hit in missing["hits"])


@pytest.mark.asyncio
async def test_pdf_supplier_price_confirmation_reuses_the_selected_page(client, monkeypatch):
    page_one = "供应商 A：优质打印设备有限公司\n供货品类：打印机\n报价详情："
    page_two = "• 单价：{} 元\n供应商 B：另一家设备有限公司\n• 单价：2,500 元"
    parsed_pages = {}

    async def parse_document(_session, document, _reviewed_pages):
        price = {"修订报价.pdf": "3,500", "补充报价.pdf": "3,900"}.get(document.filename, "3,800")
        rows = [ExtractedPage(1, page_one), ExtractedPage(2, page_two.format(price))]
        stats = {"physical_pages": 2}
        parsed_pages[Path(document.storage_path)] = {
            "pages": [{"page_number": page.page_number, "content": page.content} for page in rows],
            "stats": stats,
        }
        return rows, stats

    monkeypatch.setattr(settings, "rag_min_score", 0)
    monkeypatch.setattr(knowledge_service, "_parse_document", parse_document)
    monkeypatch.setattr(supplier_search, "read_parse_cache", parsed_pages.get)
    monkeypatch.setattr(supplier_review, "read_parse_cache", parsed_pages.get)
    token = await login(client, "admin")
    auth = headers(token)
    collection = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth,
        json={"name": "PDF 跨页报价验收", "readable_by_roles": ["PROCUREMENT"]},
    )
    assert collection.status_code == 201, collection.text
    collection_id = collection.json()["id"]
    documents = {}
    for filename, price in [("原始报价.pdf", "3,800"), ("修订报价.pdf", "3,500")]:
        upload = (filename, f"%PDF-1.7\n{price}".encode(), "application/pdf")
        documents[filename] = await upload_ready_document(client, auth, collection_id, upload)

    response = await client.post(
        "/api/v1/knowledge/search",
        headers=auth,
        json={"collection_id": collection_id, "query": "优质打印设备有限公司的单价是多少？"},
    )
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["has_sufficient_evidence"] and "有不同记载" in answer["answer"]
    assert {hit["snippet"] for hit in answer["hits"]} == {"单价：3,800 元", "单价：3,500 元"}
    for hit in answer["hits"]:
        document = documents[hit["filename"]]
        chunk = document["chunks"][1]
        assert hit["document_id"] == document["id"]
        assert hit["chunk_id"] == chunk["id"] and hit["page_number"] == 2
        assert chunk["content"][hit["excerpt_start"] : hit["excerpt_end"]] == hit["snippet"]

    chat = await client.post(
        "/api/v1/chat/sessions", headers=auth, json={"knowledge_collection_ids": [collection_id]}
    )
    assert chat.status_code == 201, chat.text
    turn = await client.post(
        f"/api/v1/chat/sessions/{chat.json()['id']}/messages",
        headers=auth,
        json={"content": "我要采购10台打印机，每台预算5000元，用于办公室。"},
    )
    assert turn.status_code == 200, turn.text
    message_id = turn.json()["assistant_message"]["id"]
    confirmation = await client.post(
        f"/api/v1/chat/messages/{message_id}/confirm-intent",
        headers=auth,
        json={
            "intent": {
                "category": "打印机",
                "quantity": 10,
                "unit_price_limit": "5000",
                "purpose": "办公",
            }
        },
    )
    assert confirmation.status_code == 200, confirmation.text
    purchase_id = confirmation.json()["purchase_request_id"]
    draft = await client.get(f"/api/v1/procurements/{purchase_id}", headers=auth)
    analysis = await complete_analysis(client, token, draft.json())
    facts = analysis["report"]["facts"]
    (conflict,) = facts["knowledge_price_conflicts"]
    assert conflict["supplier"] == "优质打印设备有限公司"
    assert {quote["unit_price"] for quote in conflict["quotes"]} == {"3800.00", "3500.00"}
    assert all(row["supplier"] != conflict["supplier"] for row in facts["knowledge_quotes"])
    pricing = analysis["outputs"]["price_agent"]
    assert any("报价冲突" in concern for concern in pricing["concerns"])
    for quote in conflict["quotes"]:
        assert quote["source_id"] in pricing["evidence_ids"]
        source = facts["sources"][quote["source_id"]]
        expected = next(hit for hit in answer["hits"] if hit["filename"] == source["filename"])
        for field in ("document_id", "chunk_id", "page_number", "excerpt_start", "excerpt_end"):
            assert source[field] == expected[field]
        assert source["excerpt"] == expected["snippet"]

    procurement = headers(await login(client, "procurement"))
    source_id = next(
        quote["source_id"] for quote in conflict["quotes"] if quote["unit_price"] == "3500.00"
    )
    endpoint = f"/api/v1/procurements/{purchase_id}/analyses/{analysis['id']}/quote-confirmations"
    body = {
        "version": draft.json()["version"],
        "supplier_id": conflict["supplier_id"],
        "source_id": source_id,
    }
    employee = headers(await login(client, "employee"))
    assert (await client.post(endpoint, headers=employee, json=body)).status_code == 403
    invalid = await client.post(
        endpoint, headers=procurement, json={**body, "source_id": "unknown"}
    )
    assert invalid.status_code == 422, invalid.text
    queued = await client.post(endpoint, headers=procurement, json=body)
    assert queued.status_code == 202, queued.text
    revised = await complete_analysis(client, token, draft.json())
    assert revised["id"] == queued.json()["id"]
    assert revised["report_version"] == analysis["report_version"] + 1
    revised_facts = revised["report"]["facts"]
    assert revised_facts["knowledge_price_conflicts"] == []
    (quote,) = revised_facts["knowledge_quotes"]
    assert (quote["unit_price"], quote["total_price"], quote["price_score"]) == (
        "3500.00",
        "35000.00",
        "30.00",
    )
    assert (
        quote["source"] == source_id
        and quote["price_confirmation"]["confirmed_by"] == "procurement"
    )
    assert revised_facts["sources"][source_id] == facts["sources"][source_id]
    assert (
        quote["price_only"]
        and not quote["shortlisted"]
        and revised_facts["approval_quote_count"] == 0
    )
    repeated = await client.post(endpoint, headers=procurement, json=body)
    assert repeated.status_code == 202 and repeated.json()["id"] == revised["id"]

    await upload_ready_document(
        client, auth, collection_id, ("补充报价.pdf", b"%PDF-1.7\n3900", "application/pdf")
    )
    with_new_quote = await complete_analysis(client, token, draft.json())
    updated_facts = with_new_quote["report"]["facts"]
    assert updated_facts["confirmed_knowledge_prices"] == []
    (updated_conflict,) = updated_facts["knowledge_price_conflicts"]
    assert {row["unit_price"] for row in updated_conflict["quotes"]} == {
        "3800.00",
        "3500.00",
        "3900.00",
    }


@pytest.mark.asyncio
async def test_upload_search_acl_duplicate_and_delete_flow(client: httpx.AsyncClient) -> None:
    admin = await login(client, "admin")
    employee = await login(client, "employee")
    techadmin = await login(client, "techadmin")

    admin_collections = await client.get("/api/v1/knowledge/collections", headers=headers(admin))
    assert admin_collections.status_code == 200
    collection = next(item for item in admin_collections.json() if item["name"] == "企业采购制度")
    collection_id = collection["id"]

    employee_collections = await client.get(
        "/api/v1/knowledge/collections", headers=headers(employee)
    )
    assert collection_id in {item["id"] for item in employee_collections.json()}
    tech_collections = await client.get("/api/v1/knowledge/collections", headers=headers(techadmin))
    assert collection_id not in {item["id"] for item in tech_collections.json()}

    removed_upload = await client.post(
        "/api/v1/knowledge/documents",
        headers=headers(admin),
        data={"collection_id": collection_id},
        files={"file": ("采购管理制度.md", sample_policy(), "text/markdown")},
    )
    assert removed_upload.status_code == 405

    document = await upload_ready_document(
        client, headers(admin), collection_id, ("采购管理制度.md", sample_policy(), "text/markdown")
    )
    assert document["status"] == "READY"
    assert document["chunk_count"] >= 1
    document_id = document["id"]

    duplicate = await client.post(
        "/api/v1/knowledge/documents/batch",
        headers=headers(admin),
        data={"collection_id": collection_id},
        files={"files": ("duplicate.md", sample_policy(), "text/markdown")},
    )
    assert duplicate.status_code == 202
    assert duplicate.json()["rejected"] == 1
    assert duplicate.json()["items"][0]["error_code"] == "STATE_CONFLICT"

    employee_upload = await client.post(
        "/api/v1/knowledge/documents/batch",
        headers=headers(employee),
        data={"collection_id": collection_id},
        files={"files": ("employee.md", b"employee content", "text/markdown")},
    )
    assert employee_upload.status_code == 403

    search = await client.post(
        "/api/v1/knowledge/search",
        headers=headers(employee),
        json={"collection_id": collection_id, "query": "笔记本超过一万元如何审批", "top_k": 5},
    )
    assert search.status_code == 200, search.text
    result = search.json()
    assert result["has_sufficient_evidence"] is True
    assert result["source"] == "MOCK"
    assert result["hits"][0]["document_id"] == document_id
    assert result["hits"][0]["filename"] == "采购管理制度.md"
    assert result["hits"][0]["page_number"] == 1
    assert "超过 10000 元" in result["answer"]

    reindexed = await client.post(
        f"/api/v1/knowledge/documents/{document_id}/reindex", headers=headers(admin)
    )
    assert reindexed.status_code == 200, reindexed.text
    assert reindexed.json()["status"] == "READY"
    assert reindexed.json()["index_version"] == 2

    no_evidence = await client.post(
        "/api/v1/knowledge/search",
        headers=headers(employee),
        json={"collection_id": collection_id, "query": "火星土壤采样器", "top_k": 5},
    )
    assert no_evidence.status_code == 200
    assert no_evidence.json()["hits"] == []
    assert no_evidence.json()["has_sufficient_evidence"] is False
    assert no_evidence.json()["answer"] == "当前知识库未检索到足够依据。"

    deleted = await client.delete(
        f"/api/v1/knowledge/documents/{document_id}", headers=headers(admin)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["status"] == "DELETED"

    after_delete = await client.post(
        "/api/v1/knowledge/search",
        headers=headers(employee),
        json={"collection_id": collection_id, "query": "笔记本审批额度", "top_k": 5},
    )
    assert after_delete.status_code == 200
    assert after_delete.json()["hits"] == []


@pytest.mark.asyncio
async def test_private_collection_does_not_leak_name_or_content(client: httpx.AsyncClient) -> None:
    admin = await login(client, "admin")
    employee = await login(client, "employee")

    created = await client.post(
        "/api/v1/knowledge/collections",
        headers=headers(admin),
        json={"name": f"私有制度-{uuid.uuid4().hex[:8]}", "visibility": "PRIVATE"},
    )
    assert created.status_code == 201
    private_id = created.json()["id"]

    employee_collections = await client.get(
        "/api/v1/knowledge/collections", headers=headers(employee)
    )
    assert private_id not in {item["id"] for item in employee_collections.json()}

    forbidden = await client.post(
        "/api/v1/knowledge/search",
        headers=headers(employee),
        json={"collection_id": private_id, "query": "私有制度内容", "top_k": 5},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.asyncio
async def test_upload_rejects_unsupported_extension(client: httpx.AsyncClient) -> None:
    admin = await login(client, "admin")
    collections = await client.get("/api/v1/knowledge/collections", headers=headers(admin))
    collection_id = collections.json()[0]["id"]

    response = await client.post(
        "/api/v1/knowledge/documents/batch",
        headers=headers(admin),
        data={"collection_id": collection_id},
        files={"files": ("malware.exe", b"unsafe", "application/octet-stream")},
    )

    assert response.status_code == 202
    assert response.json()["rejected"] == 1
    assert response.json()["items"][0]["error_code"] == "UNSUPPORTED_MEDIA_TYPE"
