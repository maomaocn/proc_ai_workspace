import asyncio
import json
import os
import uuid
from io import BytesIO
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from sqlalchemy import delete, select, update

from app.core.config import settings
from app.db.seed import DEMO_PASSWORD, seed_demo_data
from app.db.session import SessionFactory
from app.main import app
from app.models.knowledge import (
    KnowledgeACL,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
)
from app.models.procurement import PurchaseRequest
from app.models.supplier_dossier import SupplierDossierDraft, SupplierExtraction
from app.rag.embedding import MockHashEmbeddingProvider
from app.rag.locking import document_lock
from app.rag.service import knowledge_service
from app.rag.vector_store import get_vector_store
from app.rag.worker import knowledge_indexer

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="requires isolated PostgreSQL"
)


@pytest_asyncio.fixture
async def batch_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    await seed_demo_data()
    monkeypatch.setattr(settings, "knowledge_upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "chroma_path", str(tmp_path / "chroma"))
    monkeypatch.setattr(settings, "chroma_collection_name", f"batch-{uuid.uuid4().hex}")
    get_vector_store.cache_clear()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        tokens = {}
        for name in ["admin", "employee"]:
            response = await client.post(
                "/api/v1/auth/login", json={"username": name, "password": DEMO_PASSWORD}
            )
            tokens[name] = {"Authorization": f"Bearer {response.json()['access_token']}"}
        created = await client.post(
            "/api/v1/knowledge/collections",
            headers=tokens["admin"],
            json={
                "name": f"batch-{uuid.uuid4().hex}",
                "readable_by_roles": ["EMPLOYEE"],
            },
        )
        collection_id = created.json()["id"]
        try:
            yield client, tokens, collection_id
        finally:
            async with SessionFactory() as session:
                # PDF report tests commit a draft scoped to this temporary collection.
                await session.execute(
                    delete(PurchaseRequest).where(
                        PurchaseRequest.knowledge_collection_ids == [collection_id]
                    )
                )
                ids = select(KnowledgeDocument.id).where(
                    KnowledgeDocument.collection_id == uuid.UUID(collection_id)
                )
                extractions = select(SupplierExtraction.id).where(
                    SupplierExtraction.document_id.in_(ids)
                )
                await session.execute(
                    delete(SupplierDossierDraft).where(
                        SupplierDossierDraft.extraction_id.in_(extractions)
                    )
                )
                await session.execute(
                    delete(SupplierExtraction).where(SupplierExtraction.document_id.in_(ids))
                )
                await session.execute(
                    delete(KnowledgeChunk).where(KnowledgeChunk.document_id.in_(ids))
                )
                # Complete derived-index cleanup as well as retaining the source rows.
                # Leaving delete-pending records would consume the next worker test's task.
                documents = (
                    await session.scalars(
                        select(KnowledgeDocument).where(
                            KnowledgeDocument.collection_id == uuid.UUID(collection_id)
                        )
                    )
                ).all()
                for document in documents:
                    await knowledge_service.delete_document(session, document)
                await session.execute(
                    delete(KnowledgeACL).where(
                        KnowledgeACL.collection_id == uuid.UUID(collection_id)
                    )
                )
                await session.execute(
                    delete(KnowledgeCollection).where(
                        KnowledgeCollection.id == uuid.UUID(collection_id)
                    )
                )
                await session.commit()
    get_vector_store.cache_clear()


async def upload(client, tokens, collection_id, files=None, config=None, role="admin"):
    return await client.post(
        "/api/v1/knowledge/documents/batch",
        headers=tokens[role],
        data={
            "collection_id": collection_id,
            "index_settings": json.dumps(
                config
                or {
                    "split_mode": "paragraph",
                    "chunk_size": 150,
                    "chunk_overlap": 20,
                }
            ),
        },
        files=files
        or [
            (
                "files",
                (
                    "policy.md",
                    "采购总额超过一万元须财务审批。\n\n申请人不能自审。".encode(),
                    "text/markdown",
                ),
            )
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("ocr_succeeded", [True, False], ids=["recognized", "exhausted"])
async def test_scanned_pdf_review_rebuilds_index_and_preserves_original(
    batch_context, monkeypatch, ocr_succeeded
):
    from app.rag import loader
    from tests.analysis_helpers import complete_analysis

    client, tokens, collection_id = batch_context
    original = (
        "供应商名称：示例设备有限公司\n供货品类：打印机\n"
        "单价：2490元\n可供数量：308台\n交货期：4个工作日\n经营状态：存续"
    )
    corrected = original.replace("308台", "30台")
    original_text = original if ocr_succeeded else ""
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 10 10 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with BytesIO() as file:
        writer.write(file)
        pdf = file.getvalue()

    ocr_calls = []

    def recognize(path, pages, stopped):
        assert pages == [1]
        ocr_calls.append(pages)
        if not ocr_succeeded:
            return {}, {"ocr_status": "FAILED", "ocr_unreadable_pages": [1], "ocr_attempts": 5}
        return {1: original}, {"ocr_status": "RECOVERED", "ocr_pages": [1], "ocr_attempts": 1}

    monkeypatch.setattr(loader, "recognize_pages", recognize)
    result = await upload(
        client, tokens, collection_id, [("files", ("scan.pdf", pdf, "application/pdf"))]
    )
    assert result.status_code == 202, result.text
    identifier = result.json()["items"][0]["document"]["id"]
    url = f"/api/v1/knowledge/documents/{identifier}"
    assert await knowledge_indexer.run_once()
    document = (await client.get(url, headers=tokens["admin"])).json()
    if ocr_succeeded:
        assert document["status"] == "READY" and document["index_stats"]["ocr_pages"] == [1]
    else:
        assert document["status"] == "FAILED" and document["error_code"] == "DOCUMENT_EMPTY"
        assert document["index_stats"]["ocr_attempts"] == 5
    raw = await client.get(f"{url}/pages/1/text", headers=tokens["admin"])
    assert raw.status_code == 200 and raw.json()["original_text"] == original_text
    assert raw.json()["source"] == ("OCR" if ocr_succeeded else "PDF")
    actor = tokens["employee"]
    token = actor["Authorization"].split()[1]
    draft = await client.post(
        "/api/v1/procurements",
        headers=actor,
        json={
            "title": "打印机采购",
            "category": "打印机",
            "item_description": "办公打印机",
            "quantity": 40,
            "unit_price_limit": "3500.00",
            "purpose": "办公",
            "max_delivery_workdays": 5,
        },
    )
    assert draft.status_code == 201, draft.text
    async with SessionFactory() as session:
        await session.execute(
            update(PurchaseRequest)
            .where(PurchaseRequest.id == uuid.UUID(draft.json()["id"]))
            .values(knowledge_collection_ids=[collection_id])
        )
        await session.commit()
    pending = await complete_analysis(client, token, draft.json())
    assert pending["report"]["facts"]["supplier_collection_ids"] == [collection_id]
    assert not pending["report"]["facts"]["supplier_review"]["shortlist_ids"]
    if ocr_succeeded:
        assert any(
            "OCR 页面尚未校准" in warning for warning in pending["report"]["facts"]["warnings"]
        )
    body = {"index_version": document["index_version"], "text": corrected}
    endpoint = f"{url}/pages/1/text-review"
    assert (await client.put(endpoint, headers=tokens["employee"], json=body)).status_code == 403
    saved = await client.put(endpoint, headers=tokens["admin"], json=body)
    assert saved.status_code == 202, saved.text
    replay = await client.put(endpoint, headers=tokens["admin"], json=body)
    assert (
        replay.status_code == 202
        and replay.json()["index_version"] == saved.json()["index_version"]
    )
    assert await knowledge_indexer.run_once()
    document = (await client.get(url, headers=tokens["admin"])).json()
    assert document["status"] == "READY" and document["index_stats"]["reviewed_pages"] == [1]
    assert ocr_calls == [[1]], "索引重建不得再次 OCR 已确认的页面"
    assert document["chunks"][0]["page_number"] == 1
    assert (
        "30台" in document["chunks"][0]["content"]
        and "308台" not in document["chunks"][0]["content"]
    )
    stale = await client.put(endpoint, headers=tokens["admin"], json={**body, "text": original})
    assert stale.status_code == 409
    page_text = (await client.get(f"{url}/pages/1/text", headers=tokens["admin"])).json()
    assert page_text["reviewed_text"] == corrected and page_text["original_text"] == original_text
    assert (await client.get(f"{url}/file", headers=tokens["admin"])).content == pdf
    updated = await complete_analysis(client, token, draft.json())
    review = updated["report"]["facts"]["supplier_review"]
    assert not review["shortlist_ids"]
    assert review["ranking"][0]["facts"]["stock"]["value"] == "30"
    assert review["ranking"][0]["facts"]["stock"]["text_origin"] == "REVIEWED"


@pytest.mark.asyncio
async def test_batch_partial_errors_queue_recovery_progress_cache_and_new_settings(
    batch_context,
) -> None:
    client, tokens, collection_id = batch_context
    content = "采购总额超过一万元须财务审批。\n\n申请人不能自审。".encode()
    result = await upload(
        client,
        tokens,
        collection_id,
        [
            ("files", ("policy.md", content, "text/markdown")),
            ("files", ("bad.exe", b"unsafe", "application/octet-stream")),
            ("files", ("duplicate.md", content, "text/markdown")),
            ("files", ("more.txt", "第二份制度要求采购员验收。".encode(), "text/plain")),
        ],
    )
    assert result.status_code == 202, result.text
    body = result.json()
    assert body["accepted"] == 2 and body["rejected"] == 2
    document = body["items"][0]["document"]
    assert document["status"] == "PENDING" and document["chunk_count"] == 0
    assert body["items"][1]["error_code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert body["items"][2]["error_code"] == "STATE_CONFLICT"
    # Simulate an API dying after it marked a job INDEXING, without leaving a lock behind.
    async with SessionFactory() as session:
        row = await session.get(KnowledgeDocument, uuid.UUID(document["id"]))
        row.status = "INDEXING"
        await session.commit()
    await asyncio.gather(knowledge_indexer.run_once(), knowledge_indexer.run_once())
    for _ in range(3):
        await knowledge_indexer.run_once()
    detail = await client.get(
        f"/api/v1/knowledge/documents/{document['id']}", headers=tokens["admin"]
    )
    original = detail.json()
    assert original["status"] == "READY", detail.text
    assert original["index_progress"] == 100
    assert original["index_settings"]["split_mode"] == "paragraph"
    assert original["index_stats"]["embedded_texts"] == 2
    assert original["chunk_count"] == 2
    queued = await client.post(
        f"/api/v1/knowledge/documents/{document['id']}/reindex?background=true",
        headers=tokens["admin"],
    )
    assert queued.status_code == 202 and queued.json()["status"] == "PENDING"
    async with SessionFactory() as session:
        await knowledge_service.index_document(session, uuid.UUID(document["id"]))
    again = (
        await client.get(f"/api/v1/knowledge/documents/{document['id']}", headers=tokens["admin"])
    ).json()
    assert again["status"] == "READY" and again["index_version"] == 2
    assert again["index_stats"]["parse_cache_hit"] is True
    assert again["index_stats"]["embedded_texts"] == 0
    assert again["index_stats"]["reused_texts"] == 2
    changed = await client.post(
        f"/api/v1/knowledge/documents/{document['id']}/reindex?background=true",
        headers=tokens["admin"],
        json={"split_mode": "fixed", "chunk_size": 100, "chunk_overlap": 0},
    )
    assert changed.status_code == 202
    await knowledge_indexer.run_once()
    latest = (
        await client.get(f"/api/v1/knowledge/documents/{document['id']}", headers=tokens["admin"])
    ).json()
    assert latest["status"] == "READY" and latest["chunk_count"] == 1
    search = await client.post(
        "/api/v1/knowledge/search",
        headers=tokens["employee"],
        json={
            "collection_id": collection_id,
            "query": "采购一万元财务审批",
            "top_k": 5,
        },
    )
    assert search.status_code == 200 and search.json()["has_sufficient_evidence"]


@pytest.mark.asyncio
async def test_batch_permissions_limits_and_invalid_settings(
    batch_context, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, tokens, collection_id = batch_context
    assert (await upload(client, tokens, collection_id, role="employee")).status_code == 403
    assert (
        await upload(
            client, tokens, collection_id, config={"chunk_size": 100, "chunk_overlap": 100}
        )
    ).status_code == 400
    monkeypatch.setattr(settings, "knowledge_max_batch_bytes", 5)
    result = await upload(client, tokens, collection_id)
    assert result.json()["accepted"] == 0
    assert result.json()["items"][0]["error_code"] == "BATCH_TOO_LARGE"


@pytest.mark.asyncio
async def test_background_failure_is_persisted_and_retryable(
    batch_context, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, tokens, collection_id = batch_context
    result = await upload(client, tokens, collection_id)
    document_id = result.json()["items"][0]["document"]["id"]

    async def fail(*_):
        from app.core.errors import AppError

        raise AppError(503, "MODEL_UNAVAILABLE", "model offline")

    with monkeypatch.context() as patch:
        patch.setattr(MockHashEmbeddingProvider, "embed_documents", fail)
        await knowledge_indexer.run_once()
    document = (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()
    assert document["status"] == "FAILED" and document["error_code"] == "MODEL_UNAVAILABLE"
    assert document["chunk_count"] == 0
    retry = await client.post(
        f"/api/v1/knowledge/documents/{document_id}/reindex?background=true",
        headers=tokens["admin"],
    )
    assert retry.status_code == 202
    await knowledge_indexer.run_once()
    assert (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()["status"] == "READY"


@pytest.mark.asyncio
async def test_document_lock_prevents_delete_and_reindex_races(batch_context) -> None:
    client, tokens, collection_id = batch_context
    queued = await upload(client, tokens, collection_id)
    document_id = queued.json()["items"][0]["document"]["id"]
    async with document_lock(uuid.UUID(document_id)):
        deleted = await client.delete(
            f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"]
        )
        assert deleted.status_code == 409
        assert deleted.json()["error"]["code"] == "DOCUMENT_BUSY"
    deleted = await client.delete(
        f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"]
    )
    assert deleted.status_code == 200
    assert not await knowledge_indexer.run_once()


@pytest.mark.asyncio
async def test_partial_vector_write_failure_leaves_no_visible_generation(
    batch_context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.rag.embedding import embedding_profile
    from app.rag.vector_store import ChromaVectorStore

    client, tokens, collection_id = batch_context
    result = await upload(client, tokens, collection_id)
    document_id = result.json()["items"][0]["document"]["id"]
    monkeypatch.setattr(settings, "knowledge_index_batch_size", 1)
    original = ChromaVectorStore.upsert
    count = 0

    async def fail_second(self, **kwargs):
        nonlocal count
        count += 1
        await original(self, **kwargs)
        if count == 2:
            raise RuntimeError("failure after partial upsert")

    with monkeypatch.context() as patch:
        patch.setattr(ChromaVectorStore, "upsert", fail_second)
        await knowledge_indexer.run_once()
    document = (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()
    assert document["status"] == "FAILED" and document["chunk_count"] == 0
    store = get_vector_store(embedding_profile())
    assert store.collection.get(where={"document_id": document_id})["ids"] == []


@pytest.mark.asyncio
async def test_timeout_is_terminal_and_cancellation_is_recoverable(
    batch_context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.errors import AppError

    client, tokens, collection_id = batch_context
    result = await upload(client, tokens, collection_id)
    document_id = uuid.UUID(result.json()["items"][0]["document"]["id"])
    entered = asyncio.Event()

    async def slow(*_):
        entered.set()
        await asyncio.sleep(100)

    with monkeypatch.context() as patch:
        patch.setattr(MockHashEmbeddingProvider, "embed_documents", slow)
        async with SessionFactory() as session:
            task = asyncio.create_task(knowledge_service.index_document(session, document_id))
            await asyncio.wait_for(entered.wait(), 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        async with SessionFactory() as session:
            row = await session.get(KnowledgeDocument, document_id)
            assert row.status == "PENDING"
        patch.setattr(settings, "knowledge_index_timeout_seconds", 0.05)
        async with SessionFactory() as session:
            with pytest.raises(AppError) as exc:
                await knowledge_service.index_document(session, document_id)
            assert exc.value.code == "DOCUMENT_INDEX_TIMEOUT"
        async with SessionFactory() as session:
            row = await session.get(KnowledgeDocument, document_id)
            assert row.status == "FAILED" and row.error_code == "DOCUMENT_INDEX_TIMEOUT"


@pytest.mark.asyncio
async def test_changed_model_namespace_requires_explicit_rebuild(
    batch_context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, tokens, collection_id = batch_context
    queued = await upload(client, tokens, collection_id)
    document_id = queued.json()["items"][0]["document"]["id"]
    await knowledge_indexer.run_once()
    first = (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()
    assert first["status"] == "READY" and not first["requires_reindex"]
    monkeypatch.setattr(settings, "embedding_dimensions", 512)
    changed = (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()
    assert changed["requires_reindex"]
    search = await client.post(
        "/api/v1/knowledge/search",
        headers=tokens["employee"],
        json={
            "collection_id": collection_id,
            "query": "采购预算审批",
            "top_k": 5,
        },
    )
    assert not search.json()["hits"]
    await client.post(
        f"/api/v1/knowledge/documents/{document_id}/reindex?background=true",
        headers=tokens["admin"],
    )
    await knowledge_indexer.run_once()
    rebuilt = (
        await client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tokens["admin"])
    ).json()
    assert rebuilt["status"] == "READY" and not rebuilt["requires_reindex"]
    assert rebuilt["embedding_profile"] != first["embedding_profile"]


@pytest.mark.asyncio
async def test_sse_handshake_permissions_snapshots_and_document_filter(batch_context):
    client, tokens, collection_id = batch_context
    url = f"/api/v1/knowledge/collections/{collection_id}/events"
    assert (await client.get(url)).status_code == 401
    empty = await client.get(url, headers=tokens["admin"])
    assert empty.status_code == 200 and "text/event-stream" in empty.headers["content-type"]
    assert empty.headers["x-accel-buffering"] == "no"
    assert '"documents": []' in empty.text
    assert (
        await client.get(url, headers=tokens["admin"], params={"document_id": str(uuid.uuid4())})
    ).status_code == 404
    queued = await upload(client, tokens, collection_id)
    document_id = queued.json()["items"][0]["document"]["id"]
    await knowledge_indexer.run_once()
    response = await client.get(
        url, headers=tokens["employee"], params={"document_id": document_id}
    )
    assert response.status_code == 200
    data = json.loads(
        next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
    )
    assert data["documents"][0]["status"] == "READY"
    stats = data["documents"][0]["index_stats"]
    assert stats["completed_chunks"] == stats["total_chunks"] == stats["written_chunks"] == 2
    assert "started_at" in stats
    # Reconnecting is read-only and returns current state; it does not start another generation.
    again = await client.get(url, headers=tokens["employee"], params={"document_id": document_id})
    assert again.text == response.text
    async with SessionFactory() as session:
        await session.execute(
            delete(KnowledgeACL).where(KnowledgeACL.collection_id == uuid.UUID(collection_id))
        )
        await session.commit()
    assert (await client.get(url, headers=tokens["employee"])).status_code == 403
