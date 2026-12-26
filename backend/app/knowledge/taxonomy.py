import uuid

from sqlalchemy import select

from app.models.knowledge import KnowledgeCategory

SYSTEM_CATEGORIES = (
    ("research", "研发材料类", None),
    ("office", "办公用品类", None),
    ("benefits", "公司福利类", None),
    ("general", "通用资料", None),
    ("consumables", "耗材", "research"),
    ("small-equipment", "小型设备", "research"),
    ("large-equipment", "大型设备", "research"),
)


def category_id(key):
    return uuid.uuid5(uuid.NAMESPACE_URL, "proc-ai:knowledge-category:" + key)


async def ensure_categories(session):
    for key, name, parent in SYSTEM_CATEGORIES:
        identifier = category_id(key)
        if not await session.scalar(
            select(KnowledgeCategory.id)
            .where(KnowledgeCategory.id == identifier)
            .execution_options(include_deleted=True)
        ):
            session.add(
                KnowledgeCategory(
                    id=identifier,
                    name=name,
                    parent_id=category_id(parent) if parent else None,
                    created_by=None,
                    is_system=True,
                )
            )
            await session.flush()
