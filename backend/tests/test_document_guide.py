import os
import uuid
from types import SimpleNamespace

import pytest

from app.knowledge.guide import MAX_ENTRIES, build_guide
from tests import test_m2_api
from tests.knowledge_helpers import upload_ready_document

client = test_m2_api.client


def chunk(index, content, page=1):
    return SimpleNamespace(id=uuid.uuid4(), chunk_index=index, content=content, page_number=page)


def guide(chunks):
    return build_guide(
        SimpleNamespace(id=uuid.uuid4(), filename="资料.md", index_version=2), chunks
    )


def test_guide_preserves_heading_order_and_citation_deduplicates_overlap():
    first = chunk(0, "# 采购制度\n## 预算审批\n一万元以上两级审批。")
    last = chunk(1, "## 预算审批\n## 供应商核验\n核对主体和报价来源。", 3)
    result = guide([last, first])
    assert result.mode == "HEADINGS" and result.source == "INDEXED_TEXT"
    assert [row.title for row in result.entries] == ["采购制度", "预算审批", "供应商核验"]
    assert result.entries[-1].page_number == 3 and result.entries[-1].chunk_id == last.id
    assert result.entries[1].level == 2


def test_pdf_radicals_normalized_and_chapter_headings_preferred_to_body_lists():
    result = guide(
        [
            chunk(0, "⼀、⾯试基础\n1.简历写法\n⼆、机器学习（25题）\n2.回归算法"),
            chunk(1, "二、机器学习\n正文资料", 5),
        ]
    )
    assert [row.title for row in result.entries] == ["一、面试基础", "二、机器学习(25题)"]


def test_plain_text_uses_real_excerpts_across_document_and_handles_empty():
    rows = [
        chunk(i, f"采购资料核对事项，正文位置{chr(65 + i)}，应核对规格与库存。", i + 1)
        for i in range(20)
    ]
    result = guide(rows)
    assert result.mode == "EXCERPTS" and len(result.entries) == 8
    assert result.entries[0].chunk_id == rows[0].id
    assert result.entries[-1].chunk_id == rows[-1].id
    assert all(entry.excerpt in rows[entry.chunk_index].content for entry in result.entries)
    assert guide([]).entries == []


def test_long_heading_list_is_bounded_but_includes_late_sections():
    result = guide([chunk(i, f"## 资料主题{i}", i + 1) for i in range(200)])
    assert result.total_entries == 200 and result.truncated
    assert len(result.entries) == MAX_ENTRIES
    assert result.entries[-1].title == "资料主题199"


@pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)
@pytest.mark.asyncio
async def test_document_guide_enforces_read_acl_and_index_lifecycle(client):
    admin = test_m2_api.headers(await test_m2_api.login(client, "admin"))
    employee = test_m2_api.headers(await test_m2_api.login(client, "employee"))
    r = await client.post(
        "/api/v1/knowledge/collections",
        headers=admin,
        json={"name": f"导览隔离-{uuid.uuid4().hex[:8]}"},
    )
    assert r.status_code == 201
    document = await upload_ready_document(
        client,
        admin,
        r.json()["id"],
        ("资料.md", "# 采购目录\n## 耗材\n核对规格。".encode(), "text/markdown"),
    )
    identifier = document["id"]
    url = f"/api/v1/knowledge/documents/{identifier}/guide"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=employee)).status_code == 403
    response = await client.get(url, headers=admin)
    assert response.status_code == 200
    assert [row["title"] for row in response.json()["entries"]] == ["采购目录", "耗材"]
    r = await client.post(
        f"/api/v1/knowledge/documents/{identifier}/reindex?background=true", headers=admin
    )
    assert r.status_code == 202
    response = await client.get(url, headers=admin)
    assert response.status_code == 409 and response.json()["error"]["code"] == "DOCUMENT_NOT_READY"
    assert (
        await client.get(f"/api/v1/knowledge/documents/{uuid.uuid4()}/guide", headers=admin)
    ).status_code == 404
