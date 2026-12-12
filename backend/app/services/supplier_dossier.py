"""Persist untrusted document suggestions separately from reviewed supplier business records."""

import asyncio
import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.analysis.evidence import digest
from app.analysis.supplier_review import discover_unstructured, evaluate_suppliers
from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.models.approval import AuditEvent
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.procurement import InventoryItem, Supplier, SupplierQuote
from app.models.supplier_dossier import SupplierDossierDraft, SupplierExtraction
from app.rag.permissions import require_collection_permission
from app.rag.supplier_documents import normalized, structured_records
from app.schemas.supplier_dossier import DossierConfirm, DossierReject, SupplierProfile


def source_current(job, document):
    return (
        document.status == "READY"
        and document.index_version == job.source_index_version
        and document.sha256 == job.source_sha256
    )


async def enqueue_extraction(session, document):
    if document.status != "READY":
        raise AppError(409, "DOCUMENT_NOT_READY", "文档完成解析后才能提取供应商档案")
    await session.execute(
        insert(SupplierExtraction)
        .values(
            id=uuid.uuid4(),
            document_id=document.id,
            source_index_version=document.index_version,
            source_sha256=document.sha256,
            status="PENDING",
            warnings=[],
        )
        .on_conflict_do_nothing(index_elements=["document_id", "source_index_version"])
    )
    return await session.scalar(
        select(SupplierExtraction).where(
            SupplierExtraction.document_id == document.id,
            SupplierExtraction.source_index_version == document.index_version,
        )
    )


def profile_from_sources(row, material_by_id, extra):
    sections = [
        text
        for sid in row["evidence_ids"]
        for name, text, _ in structured_records(material_by_id[sid]["content"])
        if normalized(name) in row["aliases"]
    ]
    sections.extend(
        text
        for name, text, _, material in extra
        if normalized(name) in row["aliases"] and material["id"] in row["evidence_ids"]
    )
    text = "\n".join(sections)
    profile = {"name": row["name"], "categories": list(dict.fromkeys(row.get("categories", [])))}
    for key, pattern in {
        "credit_code": r"(?:统一社会信用代码|信用代码)\s*[：:]\s*([A-Z0-9]{18})(?![A-Z0-9])",
        "contact": r"(?:联系人|联络人)\s*[：:]\s*([^\n；;，,|]{1,100})",
        "phone": r"(?:联系电话|电话|手机)\s*[：:]\s*([+()（）0-9 -]{5,80})",
        "email": r"(?:邮箱|Email|email)\s*[：:]\s*([^\s；;，,|]{3,160})",
        "address": r"(?:公司地址|注册地址|地址)\s*[：:]\s*([^\n；;|]{2,500})",
    }.items():
        matches = {m[1].strip() for m in re.finditer(pattern, text)}
        if len(matches) == 1:
            profile[key] = next(iter(matches))
    # These are suggestions, never a statement that company identity or quote has been verified.
    return {**SupplierProfile.model_validate(profile).model_dump(), "facts": row["facts"]}


async def process_extraction(identifier, factory):
    async with factory() as session:
        job = await get_live(session, SupplierExtraction, identifier)
        if not job or job.status not in {"PENDING", "RUNNING"}:
            return
        document = await get_live(session, KnowledgeDocument, job.document_id)
        if not document or not source_current(job, document):
            job.status = "STALE"
            await session.commit()
            return
        chunks = list(
            (
                await session.scalars(
                    select(KnowledgeChunk)
                    .where(KnowledgeChunk.document_id == document.id)
                    .order_by(KnowledgeChunk.chunk_index)
                )
            ).all()
        )
        materials = [
            {
                "id": f"knowledge:{c.id}",
                "document_id": str(document.id),
                "chunk_id": str(c.id),
                "filename": document.filename,
                "page_number": c.page_number,
                "content": c.content,
            }
            for c in chunks
        ]
        job.status, job.error_code = "RUNNING", None
        await session.commit()
    try:
        async with asyncio.timeout(settings.analysis_timeout_seconds):
            extra, warnings = await discover_unstructured(materials)
            review = evaluate_suppliers(
                materials,
                [],
                {
                    "quantity": 1,
                    "unit_price_limit": "999999999999.99",
                    "total_budget": "999999999999.99",
                },
                extra,
            )
        sources = {m["id"]: m for m in materials}
        demo = any(
            re.search(
                r"（虚构）|\(虚构\)|TEST[-_]|全部.{0,10}虚构|虚构的本地流程测试", m["content"]
            )
            for m in materials
        )
        proposals = []
        for row in review["ranking"]:
            try:
                proposed = profile_from_sources(row, sources, extra)
            except ValueError:
                warnings.append(
                    "部分公司名称或联系字段格式不完整，已排除无法验证格式的记录，请复核原文。"
                )
                continue
            evidence = [
                {
                    "source_id": sid,
                    **{k: v for k, v in sources[sid].items() if k not in {"id", "content"}},
                    "excerpt": next(
                        (
                            excerpt
                            for name, excerpt, _ in structured_records(sources[sid]["content"])
                            if normalized(name) in row["aliases"]
                        ),
                        next(
                            (
                                excerpt
                                for name, excerpt, _, source in extra
                                if source["id"] == sid and normalized(name) in row["aliases"]
                            ),
                            sources[sid]["content"],
                        ),
                    ),
                }
                for sid in row["evidence_ids"]
            ]
            proposals.append(
                (hashlib.sha256(normalized(row["name"]).encode()).hexdigest(), proposed, evidence)
            )
        async with factory() as session:
            job = await get_live(session, SupplierExtraction, identifier)
            document = await get_live(session, KnowledgeDocument, job.document_id)
            if not source_current(job, document):
                job.status = "STALE"
                await session.commit()
                return
            for company_key, proposed, evidence in proposals:
                await session.execute(
                    insert(SupplierDossierDraft)
                    .values(
                        id=uuid.uuid4(),
                        extraction_id=job.id,
                        company_key=company_key,
                        proposed=proposed,
                        evidence=evidence,
                        demo_data=demo,
                        status="PENDING",
                        version=0,
                    )
                    .on_conflict_do_nothing(index_elements=["extraction_id", "company_key"])
                )
            model_used = settings.model_provider == "ollama" and any(
                not structured_records(m["content"])
                and re.search(r"供应商|公司|企业", m["content"])
                for m in materials
            )
            job.status, job.provider = (
                "READY",
                "OLLAMA"
                if model_used
                else "MOCK"
                if settings.model_provider == "mock"
                else "RULES",
            )
            job.model = settings.ollama_chat_model if model_used else "deterministic-extraction"
            job.warnings = list(dict.fromkeys(warnings))
            job.finished_at = datetime.now(UTC)
            await session.commit()
    except asyncio.CancelledError:
        async with factory() as session:
            job = await get_live(session, SupplierExtraction, identifier)
            job.status = "PENDING"
            await session.commit()
        raise
    except Exception:
        async with factory() as session:
            job = await get_live(session, SupplierExtraction, identifier)
            job.status, job.error_code = "FAILED", "SUPPLIER_EXTRACTION_FAILED"
            job.finished_at = datetime.now(UTC)
            await session.commit()


async def draft_context(session, identifier, actor, *, for_update=False):
    query = select(SupplierDossierDraft).where(SupplierDossierDraft.id == identifier)
    if for_update:
        query = query.with_for_update()
    draft = await session.scalar(query.execution_options(populate_existing=True))
    if not draft:
        raise AppError(404, "NOT_FOUND", "待核对档案不存在")
    job = await get_live(session, SupplierExtraction, draft.extraction_id)
    document_query = select(KnowledgeDocument).where(KnowledgeDocument.id == job.document_id)
    if for_update:
        document_query = document_query.with_for_update()
    document = await session.scalar(document_query.execution_options(populate_existing=True))
    if not document or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "来源文档已删除")
    await require_collection_permission(session, actor, document.collection_id, "READ")
    return draft, job, document


async def dossier_read(session, draft, job, document):
    supplier = await get_live(session, Supplier, draft.supplier_id) if draft.supplier_id else None
    return {
        "id": draft.id,
        "extraction_id": job.id,
        "document_id": document.id,
        "collection_id": document.collection_id,
        "filename": document.filename,
        "source_index_version": job.source_index_version,
        "status": draft.status if source_current(job, document) else "STALE",
        **{
            k: getattr(draft, k)
            for k in (
                "version",
                "proposed",
                "evidence",
                "demo_data",
                "supplier_id",
                "quote_id",
                "reviewed_profile",
                "reviewed_by",
                "reviewed_at",
                "review_comment",
                "created_at",
                "updated_at",
            )
        },
        "supplier_name": supplier.name if supplier else None,
    }


async def extraction_read(session, job, document):
    drafts = list(
        (
            await session.scalars(
                select(SupplierDossierDraft)
                .where(SupplierDossierDraft.extraction_id == job.id)
                .order_by(SupplierDossierDraft.created_at, SupplierDossierDraft.id)
            )
        ).all()
    )
    return {
        **{
            k: getattr(job, k)
            for k in (
                "id",
                "document_id",
                "source_index_version",
                "provider",
                "model",
                "warnings",
                "error_code",
                "finished_at",
            )
        },
        "status": job.status if source_current(job, document) else "STALE",
        "drafts": [await dossier_read(session, draft, job, document) for draft in drafts],
    }


async def document_quote(session, draft, supplier, body, actor, document):
    if not body.confirmed:
        raise AppError(422, "QUOTE_REVIEW_REQUIRED", "请确认已核对币种、单价、规格和交易条件")
    item = await get_live(session, InventoryItem, body.inventory_item_id)
    if not item or not item.active:
        raise AppError(422, "BUSINESS_RULE_VIOLATION", "请选择启用的库存商品并核对型号与可用数量")
    now = datetime.now(UTC)
    if body.quoted_at > now + timedelta(minutes=5):
        raise AppError(422, "QUOTE_TIME_INVALID", "报价时间不能晚于当前时间")
    expires = body.valid_until
    if not supplier.demo_data and (
        not expires or expires <= now or expires > now + timedelta(days=30)
    ):
        raise AppError(422, "QUOTE_EXPIRED", "请核对真实报价有效期，须晚于当前时间且不超过30天")
    quote = SupplierQuote(
        supplier_id=supplier.id,
        inventory_item_id=item.id,
        unit_price=body.unit_price,
        currency="CNY",
        quoted_at=body.quoted_at,
        source_type="DEMO" if supplier.demo_data else "MANUAL_CONFIRMED",
        valid_until=expires if not supplier.demo_data else None,
        evidence={
            "source_reference": f"知识资料核对记录 {draft.id}",
            "supplier_dossier_id": str(draft.id),
            "source_document_id": str(document.id),
            "source_index_version": document.index_version,
            "specification": body.specification,
            "terms": body.terms,
            "currency": "CNY",
            "available_qty": body.available_qty,
            "confirmed_by": str(actor.id),
            "confirmed_at": now.isoformat(),
            "verification": "DEMO" if supplier.demo_data else "HUMAN_CONFIRMED",
        },
    )
    session.add(quote)
    await session.flush()
    return quote


async def confirm_dossier(session, identifier, actor, body: DossierConfirm, request_id):
    draft, job, document = await draft_context(session, identifier, actor, for_update=True)
    if not source_current(job, document):
        raise AppError(409, "SOURCE_STALE", "来源文件已删除或重建，请核对最新提取档案")
    signature = digest(body.model_dump(mode="json"))
    if draft.status == "CONFIRMED" and draft.confirmation_hash == signature:
        return await dossier_read(session, draft, job, document)
    if draft.status != "PENDING" or draft.version != body.version:
        raise AppError(409, "STATE_CONFLICT", "档案已被处理或更新，请刷新")
    if not body.confirmed_identity:
        raise AppError(
            422, "SUPPLIER_REVIEW_REQUIRED", "请核对供应商主体、联系信息及原文出处后确认"
        )
    if draft.demo_data and not body.demo_data:
        raise AppError(
            422, "DEMO_SOURCE_NOT_REAL", "来源明确为虚构测试资料，不能登记为真实供应商或真实报价"
        )
    profile = body.profile.model_dump()
    values = {k: v for k, v in profile.items() if k not in {"name", "credit_code"}}
    try:
        if body.action == "LINK":
            if not body.supplier_id:
                raise AppError(422, "SUPPLIER_REQUIRED", "请选择要关联的供应商")
            supplier = await session.scalar(
                select(Supplier).where(Supplier.id == body.supplier_id).with_for_update()
            )
            if not supplier or not supplier.active:
                raise AppError(422, "SUPPLIER_INACTIVE", "供应商不存在或已停用")
            if normalized(supplier.name) != normalized(body.profile.name):
                raise AppError(
                    422,
                    "SUPPLIER_IDENTITY_MISMATCH",
                    "关联时请以所选供应商登记全称为核对名称；原文别名会保留",
                )
            if supplier.demo_data != body.demo_data:
                raise AppError(
                    422,
                    "SUPPLIER_MODE_MISMATCH",
                    "请核对所选供应商的真实/测试属性，不能通过关联改变属性",
                )
            if (
                supplier.credit_code
                and body.profile.credit_code
                and supplier.credit_code != body.profile.credit_code
            ):
                raise AppError(
                    422, "SUPPLIER_IDENTITY_MISMATCH", "信用代码与所选供应商不同，请核对主体"
                )
            if not supplier.credit_code:
                supplier.credit_code = body.profile.credit_code
            # Preserve existing business data. The complete newly reviewed profile stays in history.
            supplier.profile = {
                **values,
                **{k: v for k, v in (supplier.profile or {}).items() if v},
            }
        else:
            if body.supplier_id:
                raise AppError(422, "INVALID_SUPPLIER_ACTION", "新建档案无需传入已有供应商编号")
            supplier = Supplier(
                name=body.profile.name,
                credit_code=body.profile.credit_code,
                profile=values,
                active=True,
                demo_data=body.demo_data,
            )
            session.add(supplier)
            await session.flush()
        quote = (
            await document_quote(session, draft, supplier, body.quote, actor, document)
            if body.quote
            else None
        )
        draft.status, draft.supplier_id = "CONFIRMED", supplier.id
        draft.quote_id = quote.id if quote else None
        draft.reviewed_profile, draft.reviewed_by = profile, actor.id
        draft.reviewed_at, draft.review_comment = datetime.now(UTC), body.review_comment
        draft.confirmation_hash, draft.version = signature, draft.version + 1
        session.add(
            AuditEvent(
                actor_id=actor.id,
                action="SUPPLIER_DOSSIER_CONFIRMED",
                resource_type="SUPPLIER_DOSSIER",
                resource_id=draft.id,
                before_json={"status": "PENDING"},
                after_json={
                    "status": "CONFIRMED",
                    "supplier_id": str(supplier.id),
                    "quote_id": str(quote.id) if quote else None,
                    "document_id": str(document.id),
                    "source_index_version": job.source_index_version,
                },
                request_id=request_id,
            )
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            409, "SUPPLIER_DUPLICATE", "名称、信用代码或同时间报价已存在，请刷新后关联已有记录"
        ) from exc
    except AppError:
        await session.rollback()
        raise
    await session.refresh(draft)
    return await dossier_read(session, draft, job, document)


async def reject_dossier(session, identifier, actor, body: DossierReject, request_id):
    draft, job, document = await draft_context(session, identifier, actor, for_update=True)
    if not source_current(job, document):
        raise AppError(409, "SOURCE_STALE", "来源已变化，请核对最新档案")
    signature = digest({"action": "REJECT", **body.model_dump()})
    if draft.status == "REJECTED" and draft.confirmation_hash == signature:
        return await dossier_read(session, draft, job, document)
    if draft.status != "PENDING" or draft.version != body.version:
        raise AppError(409, "STATE_CONFLICT", "档案已被处理，请刷新")
    reason = body.reason.strip()
    if len(reason) < 2:
        raise AppError(422, "REVIEW_REASON_REQUIRED", "请填写不采纳的原因")
    draft.status, draft.version = "REJECTED", draft.version + 1
    draft.reviewed_by, draft.reviewed_at, draft.review_comment = actor.id, datetime.now(UTC), reason
    draft.confirmation_hash = signature
    session.add(
        AuditEvent(
            actor_id=actor.id,
            action="SUPPLIER_DOSSIER_REJECTED",
            resource_type="SUPPLIER_DOSSIER",
            resource_id=draft.id,
            before_json={"status": "PENDING"},
            after_json={"status": "REJECTED"},
            request_id=request_id,
        )
    )
    await session.commit()
    await session.refresh(draft)
    return await dossier_read(session, draft, job, document)
