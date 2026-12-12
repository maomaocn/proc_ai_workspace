from fastapi import APIRouter

from app.api.v1 import (
    access,
    admin,
    analysis,
    approvals,
    auth,
    chat,
    inventory,
    knowledge,
    knowledge_catalog,
    notifications,
    observability,
    procurement_copies,
    procurements,
    supplier_dossiers,
    suppliers,
)

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(access.router)
router.include_router(chat.router)
router.include_router(notifications.router)
router.include_router(admin.router)
router.include_router(approvals.rules_router)
router.include_router(approvals.router)
router.include_router(knowledge.router)
router.include_router(knowledge_catalog.router)
router.include_router(procurements.router)
router.include_router(procurement_copies.router)
router.include_router(analysis.router)
router.include_router(inventory.router)
router.include_router(suppliers.router)
router.include_router(supplier_dossiers.router)
router.include_router(observability.router)
router.include_router(observability.mcp_router)
