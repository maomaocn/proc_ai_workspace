import hashlib
import os
import uuid
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter

from app.core.config import settings
from tests import test_m2_api
from tests.knowledge_helpers import upload_ready_document

client = test_m2_api.client
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


@pytest.mark.asyncio
async def test_original_markdown_is_authorized_inert_and_identical_with_missing_and_deleted_files(
    client,
):
    admin = test_m2_api.headers(await test_m2_api.login(client, "admin"))
    employee = test_m2_api.headers(await test_m2_api.login(client, "employee"))
    r = await client.post(
        "/api/v1/knowledge/collections",
        headers=admin,
        json={"name": f"原文件校验-{uuid.uuid4().hex[:8]}"},
    )
    content = "\ufeff# 采购制度\r\n<script>alert(1)</script>\r\n申请人不得自审。".encode()
    document = await upload_ready_document(
        client, admin, r.json()["id"], ("原文件.md", content, "text/markdown")
    )
    identifier = document["id"]
    url = f"/api/v1/knowledge/documents/{identifier}/file"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=employee)).status_code == 403
    response = await client.get(url, headers=admin)
    assert response.status_code == 200 and response.content == content
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith("inline;")
    source = Path(settings.knowledge_upload_dir) / f"{identifier}.md"
    source.unlink()
    response = await client.get(url, headers=admin)
    assert (
        response.status_code == 404
        and response.json()["error"]["code"] == "SOURCE_FILE_UNAVAILABLE"
    )
    assert (
        await client.delete(f"/api/v1/knowledge/documents/{identifier}", headers=admin)
    ).status_code == 200
    assert (await client.get(url, headers=admin)).status_code == 404


@pytest.mark.asyncio
async def test_pdf_original_preserves_bytes_and_supports_authenticated_ranges(client):
    admin = test_m2_api.headers(await test_m2_api.login(client, "admin"))
    r = await client.post(
        "/api/v1/knowledge/collections",
        headers=admin,
        json={"name": f"PDF原文校验-{uuid.uuid4().hex[:8]}"},
    )
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    buffer = BytesIO()
    writer.write(buffer)
    content = buffer.getvalue()
    r = await client.post(
        "/api/v1/knowledge/documents/batch",
        headers=admin,
        data={"collection_id": r.json()["id"]},
        files=[("files", ("原始.pdf", content, "application/pdf"))],
    )
    assert r.status_code == 202
    url = f"/api/v1/knowledge/documents/{r.json()['items'][0]['document']['id']}/file"
    response = await client.get(url, headers=admin)
    assert response.headers["content-type"] == "application/pdf"
    assert hashlib.sha256(response.content).digest() == hashlib.sha256(content).digest()
    response = await client.get(url, headers={**admin, "Range": "bytes=0-4"})
    assert response.status_code == 206 and response.content == b"%PDF-"
