import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models.approval import AuditEvent
from app.models.chat import ChatMessage, ChatSession
from app.models.identity import User
from app.models.knowledge import (
    DEFAULT_CATEGORY_ID,
    KnowledgeCategory,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
)
from tests import test_m4_api

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def account(client, name="employee"):
    return test_m4_api.auth(await test_m4_api.login(client, name))


async def category(client, headers, name, parent=None, scope="PERSONAL"):
    response = await client.post(
        "/api/v1/knowledge/categories",
        headers=headers,
        json={"name": name, "parent_id": parent, "scope": scope},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize("nested", [False, True])
async def test_deletion_keeps_children_libraries_documents_and_history(context, tmp_path, nested):
    client, db = context
    headers = await account(client)
    owner = await db.scalar(select(User).where(User.username == "employee"))
    parent = await category(client, headers, "上级分类") if nested else None
    target = await category(client, headers, "待删除个人分类", parent["id"] if parent else None)
    child = await category(client, headers, "保留子分类", target["id"])
    library_response = await client.post(
        "/api/v1/knowledge/collections",
        headers=headers,
        json={"name": "分类删除后保留的公开知识库", "category_id": target["id"]},
    )
    assert library_response.status_code == 201
    library_id = uuid.UUID(library_response.json()["id"])
    library = await db.get(KnowledgeCollection, library_id)
    library.visibility, library.publication_status, library.ever_public = "PUBLIC", "APPROVED", True
    archived = KnowledgeCollection(
        name="分类删除后保留的归档知识库",
        category_id=uuid.UUID(target["id"]),
        created_by=owner.id,
        deleted_at=datetime.now(UTC),
    )
    db.add(archived)
    file_path = tmp_path / "retained.md"
    content = "保留文档与索引".encode()
    file_path.write_bytes(content)
    doc = KnowledgeDocument(
        collection_id=library_id,
        filename="retained.md",
        sha256="a" * 64,
        mime_type="text/markdown",
        size_bytes=len(content),
        storage_path=str(file_path),
        uploaded_by=owner.id,
        status="READY",
        index_stage="READY",
        index_progress=100,
        index_settings={},
    )
    db.add(doc)
    await db.flush()
    chunk = KnowledgeChunk(
        document_id=doc.id, chunk_index=0, content="保留索引原文", vector_id=uuid.uuid4().hex
    )
    db.add(chunk)
    conversation = ChatSession(
        owner_id=owner.id,
        title="保留历史对话",
        knowledge_category_id=uuid.UUID(target["id"]),
        knowledge_collection_ids=[str(library_id)],
        sort_position=25,
    )
    db.add(conversation)
    await db.flush()
    message = ChatMessage(
        session_id=conversation.id,
        sender="USER",
        content="保留消息内容",
        payload_json={"category_id": target["id"]},
    )
    db.add(message)
    await db.commit()
    await db.refresh(conversation)
    await db.refresh(library)
    old_dates = (conversation.updated_at, library.updated_at)

    response = await client.delete(f"/api/v1/knowledge/categories/{target['id']}", headers=headers)
    assert response.status_code == 204, response.text
    assert await db.get(KnowledgeCategory, uuid.UUID(target["id"])) is None
    await db.refresh(library)
    await db.refresh(archived)
    await db.refresh(conversation)
    await db.refresh(doc)
    await db.refresh(chunk)
    await db.refresh(message)
    destination = uuid.UUID(parent["id"]) if parent else DEFAULT_CATEGORY_ID
    assert library.category_id == archived.category_id == destination
    assert (
        library.visibility,
        library.publication_status,
        library.ever_public,
        library.deleted_at,
    ) == ("PUBLIC", "APPROVED", True, None)
    assert (await db.get(KnowledgeCategory, uuid.UUID(child["id"]))).parent_id == (
        uuid.UUID(parent["id"]) if parent else None
    )
    assert conversation.knowledge_category_id == (uuid.UUID(parent["id"]) if parent else None)
    assert conversation.knowledge_collection_ids == [str(library_id)]
    assert conversation.sort_position == 25
    assert old_dates == (conversation.updated_at, library.updated_at)
    assert message.content == "保留消息内容" and message.payload_json == {
        "category_id": target["id"]
    }
    assert doc.status == "READY" and doc.index_version == 1 and doc.storage_path == str(file_path)
    assert chunk.content == "保留索引原文" and file_path.read_bytes() == content
    audit = await db.scalar(
        select(AuditEvent).where(AuditEvent.resource_id == uuid.UUID(target["id"]))
    )
    assert audit.action == "knowledge.category_deleted"
    assert audit.before_json["name"] == target["name"]
    assert audit.after_json["children_moved"] == 1
    assert audit.after_json["collections_moved"] == 2
    assert audit.after_json["conversations_updated"] == 1
    assert (
        await client.delete(f"/api/v1/knowledge/collections/{library_id}", headers=headers)
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/knowledge/categories/{target['id']}", headers=headers)
    ).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("other_name", ["manager", "admin", "superadmin", "techadmin"])
async def test_personal_category_delete_is_owner_only_even_for_administrators(context, other_name):
    client, db = context
    owner, other = await account(client), await account(client, other_name)
    target = await category(client, owner, "他人不得删除的个人分类")
    assert (
        await client.delete(f"/api/v1/knowledge/categories/{target['id']}", headers=other)
    ).status_code == 403
    assert await db.get(KnowledgeCategory, uuid.UUID(target["id"])) is not None
    assert (
        await client.delete(f"/api/v1/knowledge/categories/{target['id']}", headers=owner)
    ).status_code == 204


@pytest.mark.asyncio
@pytest.mark.parametrize("username", ["admin", "superadmin", "techadmin"])
async def test_shared_category_deletion_requires_role_or_explicit_grant(context, username):
    client, db = context
    admin, employee, actor = (
        await account(client, "admin"),
        await account(client),
        await account(client, username),
    )
    target = await category(client, admin, "新增的公共分类", scope="SHARED")
    endpoint = f"/api/v1/knowledge/categories/{target['id']}"
    assert (await client.delete(endpoint, headers=employee)).status_code == 403
    if username == "techadmin":
        admin = await account(client, "superadmin")
        assert (await client.delete(endpoint, headers=actor)).status_code == 403
        user = await db.scalar(select(User).where(User.username == username))
        grant = f"/api/v1/admin/users/{user.id}/category-permission"
        assert (await client.patch(grant, headers=admin, json={"allowed": True})).status_code == 200
        assert (
            await client.patch(grant, headers=admin, json={"allowed": False})
        ).status_code == 200
        assert (await client.delete(endpoint, headers=actor)).status_code == 403
        assert (await client.patch(grant, headers=admin, json={"allowed": True})).status_code == 200
    assert (await client.delete(endpoint, headers=actor)).status_code == 204


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["PERSONAL", "SHARED"])
async def test_children_move_up_with_safe_unique_names(context, scope):
    client, db = context
    headers = await account(client, "admin" if scope == "SHARED" else "employee")
    target = await category(client, headers, "待删除父类别", scope=scope)
    name = "测" * 80
    existing = await category(client, headers, name, scope=scope)
    child = await category(client, headers, name, target["id"], scope)
    grandchild = await category(client, headers, "保留孙类别", child["id"], scope)
    assert (
        await client.delete(f"/api/v1/knowledge/categories/{target['id']}", headers=headers)
    ).status_code == 204
    moved = await db.get(KnowledgeCategory, uuid.UUID(child["id"]))
    assert moved.parent_id is None and moved.name == name[:77] + "（2）"
    assert len(moved.name) == 80
    assert (await db.get(KnowledgeCategory, uuid.UUID(existing["id"]))).name == name
    assert (await db.get(KnowledgeCategory, uuid.UUID(grandchild["id"]))).parent_id == moved.id


@pytest.mark.asyncio
async def test_predefined_categories_and_unauthenticated_requests_are_protected(context):
    client, db = context
    headers = await account(client, "admin")
    endpoint = f"/api/v1/knowledge/categories/{DEFAULT_CATEGORY_ID}"
    assert (await client.delete(endpoint)).status_code == 401
    response = await client.delete(endpoint, headers=headers)
    assert response.status_code == 409 and response.json()["error"]["code"] == "PROTECTED_CATEGORY"
    assert await db.get(KnowledgeCategory, DEFAULT_CATEGORY_ID) is not None
