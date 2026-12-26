from contextlib import asynccontextmanager
from uuid import UUID

from app.db.session import get_session
from app.main import app
from app.rag.service import knowledge_service


async def upload_ready_document(client, headers, collection_id, file, *, index_settings=None):
    data = {"collection_id": str(collection_id)}
    if index_settings is not None:
        data["index_settings"] = index_settings
    response = await client.post(
        "/api/v1/knowledge/documents/batch", headers=headers, data=data, files=[("files", file)]
    )
    assert response.status_code == 202, response.text
    receipt = response.json()
    assert receipt["accepted"] == 1, receipt
    document = receipt["items"][0]["document"]
    assert document["status"] == "PENDING"

    # Transactional API fixtures share one connection. Run the index step inside it.
    async with asynccontextmanager(app.dependency_overrides[get_session])() as session:
        await knowledge_service.index_document(session, UUID(document["id"]))
    detail = await client.get(f"/api/v1/knowledge/documents/{document['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    ready = detail.json()
    assert ready["status"] == "READY", ready
    return ready
