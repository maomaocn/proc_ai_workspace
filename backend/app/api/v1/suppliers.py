import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api.deps import DatabaseSession, require_permission
from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.models.identity import User
from app.models.procurement import InventoryItem, Supplier, SupplierQuote
from app.schemas.common import Page
from app.schemas.procurement import (
    SupplierCreate,
    SupplierQuoteCreate,
    SupplierQuoteRead,
    SupplierRead,
    SupplierUpdate,
)
from app.web_research.http import WebFetchError, public_url
from app.web_research.service import validate_public_quote

router = APIRouter(tags=["Suppliers"])
SupplierManager = Annotated[User, Depends(require_permission("supplier:view"))]


@router.get("/suppliers", response_model=Page[SupplierRead])
async def list_suppliers(
    _: SupplierManager,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    query: str | None = None,
) -> Page[SupplierRead]:
    filters = [Supplier.name.ilike(f"%{query.strip()}%")] if query and query.strip() else []
    total = await session.scalar(select(func.count()).select_from(Supplier).where(*filters)) or 0
    items = list(
        (
            await session.scalars(
                select(Supplier)
                .where(*filters)
                .order_by(Supplier.name)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return Page(items=items, page=page, page_size=page_size, total=total)


@router.post("/suppliers", response_model=SupplierRead, status_code=201)
async def create_supplier(
    body: SupplierCreate, _: SupplierManager, session: DatabaseSession
) -> Supplier:
    supplier = Supplier(**body.model_dump())
    session.add(supplier)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "供应商名称或信用代码已存在") from exc
    await session.refresh(supplier)
    return supplier


@router.patch("/suppliers/{supplier_id}", response_model=SupplierRead)
async def update_supplier(
    supplier_id: uuid.UUID,
    body: SupplierUpdate,
    actor: SupplierManager,
    session: DatabaseSession,
) -> Supplier:
    supplier = await get_live(session, Supplier, supplier_id)
    if supplier is None:
        raise AppError(404, "NOT_FOUND", "供应商不存在")
    for field, value in body.model_dump(exclude_unset=True, mode="json").items():
        if field == "background" and value is not None:
            value["recorded_by"] = str(actor.id)
        setattr(supplier, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "供应商名称已存在") from exc
    await session.refresh(supplier)
    return supplier


@router.get("/supplier-quotes", response_model=Page[SupplierQuoteRead])
async def list_supplier_quotes(
    _: SupplierManager,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    supplier_id: uuid.UUID | None = None,
    inventory_item_id: uuid.UUID | None = None,
) -> Page[SupplierQuoteRead]:
    filters = []
    if supplier_id:
        filters.append(SupplierQuote.supplier_id == supplier_id)
    if inventory_item_id:
        filters.append(SupplierQuote.inventory_item_id == inventory_item_id)
    total = (
        await session.scalar(select(func.count()).select_from(SupplierQuote).where(*filters)) or 0
    )
    items = list(
        (
            await session.scalars(
                select(SupplierQuote)
                .where(*filters)
                .options(
                    selectinload(SupplierQuote.supplier),
                    selectinload(SupplierQuote.inventory_item),
                )
                .order_by(SupplierQuote.quoted_at.desc(), SupplierQuote.unit_price)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return Page(items=items, page=page, page_size=page_size, total=total)


@router.post("/supplier-quotes", response_model=SupplierQuoteRead, status_code=201)
async def create_supplier_quote(
    body: SupplierQuoteCreate, actor: SupplierManager, session: DatabaseSession
) -> SupplierQuote:
    evidence = None
    expires = None
    actor_id = actor.id
    observed = datetime.now(UTC)
    if body.source_type != "DEMO":
        if not body.confirmed or not body.specification or not body.terms:
            raise AppError(
                422,
                "QUOTE_REVIEW_REQUIRED",
                "请核对型号配置、人民币单价及适用条件，并确认真实报价来源",
            )
        if body.source_type == "MANUAL_CONFIRMED" and not (body.source_reference or "").strip():
            raise AppError(422, "QUOTE_SOURCE_REQUIRED", "人工确认报价必须记录凭证或资料来源")
        expires = body.valid_until or observed + timedelta(hours=settings.web_quote_max_age_hours)
        if expires <= observed or expires > observed + timedelta(days=30):
            raise AppError(422, "QUOTE_EXPIRED", "报价有效期必须晚于当前时间且不超过30天")
        evidence = {
            "source_reference": body.source_reference,
            "specification": body.specification,
            "terms": body.terms,
            "confirmed_by": str(actor_id),
            "confirmed_at": observed.isoformat(),
            "verification": "HUMAN_CONFIRMED",
            "currency": "CNY",
        }
        if body.source_url:
            try:
                evidence["source_url"] = public_url(body.source_url)
            except WebFetchError as exc:
                raise AppError(
                    422, "UNSAFE_SOURCE_URL", "报价来源必须是公开 HTTP/HTTPS 网页"
                ) from exc
        if body.source_type == "WEB_PUBLIC":
            if not body.source_url:
                raise AppError(422, "QUOTE_SOURCE_REQUIRED", "网页报价必须填写原商品页面 URL")
            # Release the auth transaction before waiting on an external website.
            await session.commit()
            try:
                async with asyncio.timeout(settings.web_fetch_timeout_seconds + 10):
                    offer = await validate_public_quote(body.source_url, body.unit_price)
            except Exception as exc:
                raise AppError(
                    422,
                    "QUOTE_SOURCE_UNVERIFIED",
                    "网页未能核实唯一的人民币商品单价；请检查具体型号页面，或选择有凭证的人工确认报价",
                ) from exc
            evidence.update(
                offer=offer,
                source_url=offer["source_url"],
                verification="PAGE_PRICE_AND_HUMAN_REVIEW",
            )
            expires = min(expires, observed + timedelta(hours=settings.web_quote_max_age_hours))
            if offer.get("published_valid_until"):
                expires = min(expires, datetime.fromisoformat(offer["published_valid_until"]))
    supplier = await get_live(session, Supplier, body.supplier_id)
    item = await get_live(session, InventoryItem, body.inventory_item_id)
    if supplier is None or item is None:
        raise AppError(404, "NOT_FOUND", "供应商或库存商品不存在")
    if not supplier.active or not item.active:
        raise AppError(422, "BUSINESS_RULE_VIOLATION", "停用资源不能新增报价")
    if body.source_type != "DEMO" and supplier.demo_data:
        raise AppError(
            422,
            "DEMO_SUPPLIER_NOT_REAL",
            "请为真实报价选择真实供应商，示例供应商不能登记为真实来源",
        )
    values = body.model_dump(
        include={"supplier_id", "inventory_item_id", "unit_price", "quoted_at", "source_type"}
    )
    if body.source_type == "WEB_PUBLIC":
        values["quoted_at"] = observed
    quote = SupplierQuote(
        **values,
        currency="CNY",
        evidence=evidence,
        valid_until=expires,
    )
    session.add(quote)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "相同时间的供应商报价已存在") from exc
    return await session.scalar(
        select(SupplierQuote)
        .where(SupplierQuote.id == quote.id)
        .options(
            selectinload(SupplierQuote.supplier),
            selectinload(SupplierQuote.inventory_item),
        )
    )
