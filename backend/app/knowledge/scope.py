import uuid

from app.core.errors import AppError
from app.knowledge.catalog import category_descendants, require_category
from app.rag.permissions import require_collection_permission
from app.rag.service import knowledge_service


async def validate_scope(session, user, category_id, collection_ids):
    if collection_ids is None:
        raise AppError(422, "VALIDATION_ERROR", "请选择知识库，或使用空列表明确全不选")
    ids = list(dict.fromkeys(uuid.UUID(str(value)) for value in collection_ids))
    if len(ids) > 50:
        raise AppError(422, "VALIDATION_ERROR", "每个会话最多选择50个知识库")
    categories = None
    if category_id:
        await require_category(session, user, category_id)
        categories = await category_descendants(session, category_id)
    for identifier in ids:
        collection, _ = await require_collection_permission(session, user, identifier, "READ")
        if categories is not None and collection.category_id not in categories:
            raise AppError(422, "KNOWLEDGE_CATEGORY_MISMATCH", "所选知识库不在当前分类及其子分类中")
    return list(map(str, ids))


async def selected_search(session, user, identifiers, query, top_k=3):
    ids = await validate_scope(session, user, None, identifiers)
    result = await knowledge_service.search(session, list(map(uuid.UUID, ids)), query[:1000], top_k)
    # Public visibility/ACL may change while a local model is generating the query embedding.
    await validate_scope(session, user, None, ids)
    return result
