import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.evidence import capture_evidence, live_signature
from app.analysis.supplier_background import (
    capture_supplier_background,
    supplier_operating_status_issue,
)
from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.knowledge.scope import selected_search
from app.models.analysis import ProcurementAnalysis
from app.models.approval import AgentEvent, AgentRun, AuditEvent
from app.models.identity import User
from app.rag.permissions import require_collection_permission
from app.schemas.analysis import AGENTS, KnowledgeQuoteConfirmation


async def latest_analysis(session: AsyncSession, request_id: uuid.UUID):
    return await session.scalar(
        select(ProcurementAnalysis)
        .where(
            ProcurementAnalysis.request_id == request_id,
        )
        .order_by(ProcurementAnalysis.report_version.desc())
        .limit(1)
    )


async def require_analysis_idle(session: AsyncSession, request_id: uuid.UUID):
    active = await session.scalar(
        select(ProcurementAnalysis.id)
        .where(
            ProcurementAnalysis.request_id == request_id,
            ProcurementAnalysis.status.in_(["PENDING", "RUNNING"]),
        )
        .limit(1)
    )
    if active:
        raise AppError(409, "ANALYSIS_BUSY", "采购分析正在运行，请等待完成后再修改需求或方案")


async def start_analysis(session, purchase, actor, version, research_options=None):
    from app.services.procurement import procurement_service

    if actor.roles.isdisjoint({"EMPLOYEE", "APPROVER", "PROCUREMENT", "ADMIN"}):
        raise AppError(403, "FORBIDDEN", "当前角色无权发起采购分析")
    procurement_service.require_owner_draft(purchase, actor)
    if purchase.version != version:
        raise AppError(409, "STATE_CONFLICT", "采购需求已更新，请刷新后重新分析")
    from app.web_research.http import WebFetchError, public_url

    options = research_options or {}
    try:
        options = {
            "enabled": settings.web_research_enabled,
            "market_query": (
                options.get("market_query")
                or f"{purchase.category} {purchase.item_description} 价格 报价"
            ).strip()[:200],
            "market_urls": [public_url(url) for url in options.get("market_urls", [])],
            "supplier_names": list(
                dict.fromkeys(
                    name.strip()[:160] for name in options.get("supplier_names", []) if name.strip()
                )
            )[:3],
        }
    except (WebFetchError, TypeError) as exc:
        raise AppError(422, "UNSAFE_SOURCE_URL", "请填写公开 HTTP/HTTPS 商品页面地址") from exc
    latest = await latest_analysis(session, purchase.id)
    if latest and latest.status in {"PENDING", "RUNNING"}:
        if latest.research_options != options:
            raise AppError(409, "ANALYSIS_BUSY", "已有分析正在使用其他检索条件，请等待完成")
        return latest
    now = datetime.now(UTC)
    run = AgentRun(
        user_id=actor.id,
        request_id=purchase.id,
        run_type="ANALYSIS",
        status="CREATED",
        graph_thread_id=f"analysis:{uuid.uuid4()}",
        started_at=now,
        model_provider=settings.model_provider,
        max_steps=5,
        total_timeout_ms=settings.analysis_timeout_seconds * 1000,
        steps=[],
        events=[],
    )
    session.add(run)
    await session.flush()
    analysis = ProcurementAnalysis(
        request_id=purchase.id,
        run_id=run.id,
        source_version=version,
        report_version=(latest.report_version + 1) if latest else 1,
        status="PENDING",
        current_agent="QUEUED",
        snapshot={},
        research_options=options,
        outputs={},
    )
    session.add(analysis)
    await session.flush()
    await append_event(session, run, "run.started", {"status": "CREATED"})
    await session.commit()
    await session.refresh(analysis)
    return analysis


async def append_event(session, run, event_type, data):
    seq = (
        await session.scalar(select(func.max(AgentEvent.seq)).where(AgentEvent.run_id == run.id))
        or 0
    ) + 1
    session.add(
        AgentEvent(
            run_id=run.id,
            seq=seq,
            event_type=event_type,
            data_json={
                "run_id": str(run.id),
                "seq": seq,
                "timestamp": datetime.now(UTC).isoformat(),
                **data,
            },
        )
    )
    await session.flush()


async def active_actor(session, user_id) -> User:
    from sqlalchemy.orm import selectinload

    user = await session.scalar(
        select(User).where(User.id == user_id).options(selectinload(User.role_assignments))
    )
    if not user or not user.is_active or user.is_delete or user.deleted_at:
        raise AppError(403, "FORBIDDEN", "分析发起人账户已失效")
    from app.services.access import ensure_permission, load_access

    await load_access(session, user)
    ensure_permission(user, "procurement:use")
    if user.roles.isdisjoint({"EMPLOYEE", "APPROVER", "PROCUREMENT", "ADMIN"}):
        raise AppError(403, "FORBIDDEN", "分析发起人不再具备业务访问权限")
    return user


async def require_report_acl(session, actor, report):
    if report:
        for collection_id in set(
            [
                *report["facts"].get("policy_collection_ids", []),
                *report["facts"].get("supplier_collection_ids", []),
            ]
        ):
            await require_collection_permission(session, actor, uuid.UUID(collection_id), "READ")


async def can_review_knowledge_quotes(session, purchase, actor) -> bool:
    if (
        "PROCUREMENT" not in actor.roles
        or purchase.status != "DRAFT"
        or not purchase.knowledge_collection_ids
    ):
        return False
    if not purchase.knowledge_quote_confirmations:
        latest = await latest_analysis(session, purchase.id)
        if not latest or not latest.report or not latest.snapshot.get("knowledge_price_conflicts"):
            return False
    for collection_id in purchase.knowledge_collection_ids:
        await require_collection_permission(session, actor, uuid.UUID(collection_id), "READ")
    return True


async def confirm_knowledge_quote(
    session, purchase, actor, analysis_id, body: KnowledgeQuoteConfirmation, request_id
):
    if not await can_review_knowledge_quotes(session, purchase, actor):
        raise AppError(403, "FORBIDDEN", "只有有权查看原文的采购员可确认草稿报价")
    if purchase.version != body.version:
        raise AppError(409, "ANALYSIS_STALE", "采购需求已更新，请重新生成报告后核价")
    latest = await latest_analysis(session, purchase.id)
    previous = purchase.knowledge_quote_confirmations.get(body.supplier_id)
    if (
        previous
        and previous["analysis_id"] == str(analysis_id)
        and previous["source_id"] == body.source_id
        and previous["version"] == purchase.version
        and latest is not None
    ):
        if latest.status == "FAILED":
            owner = await active_actor(session, purchase.requester_id)
            return await start_analysis(
                session, purchase, owner, purchase.version, latest.research_options
            )
        return latest
    if (
        latest is None
        or latest.id != analysis_id
        or latest.status != "READY"
        or latest.source_version != purchase.version
        or latest.snapshot.get("approval_basis") != "KNOWLEDGE"
    ):
        raise AppError(409, "ANALYSIS_STALE", "请在最新的知识库采购报告上核价")

    await require_report_acl(session, actor, latest.report)
    facts = latest.snapshot
    signature = await live_signature(
        session,
        purchase,
        facts["policy_document_ids"],
        facts.get("supplier_collection_ids"),
        supplier_names=facts.get("supplier_background_names"),
        knowledge_approval=True,
    )
    if signature != facts["signature"]:
        raise AppError(409, "ANALYSIS_STALE", "报价原文或采购资料已变化，请重新生成报告后核价")
    review_options = [
        *facts.get("knowledge_price_conflicts", []),
        *facts.get("confirmed_knowledge_prices", []),
    ]
    supplier_ids = {
        row["name"]: row["id"] for row in facts.get("supplier_review", {}).get("ranking", [])
    }
    conflict = next(
        (
            row
            for row in review_options
            if (row.get("supplier_id") or supplier_ids.get(row["supplier"])) == body.supplier_id
        ),
        None,
    )
    if not conflict:
        raise AppError(422, "QUOTE_REVIEW_INVALID", "该供应商在当前报告中没有可确认的冲突报价")
    quotes = {quote["source_id"]: quote["unit_price"] for quote in conflict["quotes"]}
    if body.source_id not in quotes:
        raise AppError(422, "QUOTE_REVIEW_INVALID", "请选择报告里列出的原文报价")
    if (
        previous
        and previous["version"] == purchase.version
        and previous["source_id"] == body.source_id
        and previous["quotes"] == quotes
    ):
        return latest

    confirmation = {
        "analysis_id": str(analysis_id),
        "version": purchase.version,
        "source_id": body.source_id,
        "unit_price": quotes[body.source_id],
        "quotes": quotes,
        "confirmed_by_id": str(actor.id),
        "confirmed_by": actor.username,
        "confirmed_at": datetime.now(UTC).isoformat(),
    }
    purchase.knowledge_quote_confirmations = {
        **purchase.knowledge_quote_confirmations,
        body.supplier_id: confirmation,
    }
    session.add(
        AuditEvent(
            actor_id=actor.id,
            resource_type="PURCHASE_REQUEST",
            resource_id=purchase.id,
            action="KNOWLEDGE_QUOTE_CONFIRMED",
            request_id=uuid.UUID(str(request_id)),
            before_json=previous,
            after_json={**confirmation, "supplier": conflict["supplier"]},
        )
    )
    owner = await active_actor(session, purchase.requester_id)
    return await start_analysis(session, purchase, owner, purchase.version, latest.research_options)


async def prepare_analysis(session, analysis):
    from app.services.procurement import procurement_service

    run = await get_live(session, AgentRun, analysis.run_id)
    actor = await active_actor(session, run.user_id)
    purchase = await procurement_service.get(session, analysis.request_id, for_update=True)
    procurement_service.require_owner_draft(purchase, actor)
    if purchase.version != analysis.source_version:
        raise AppError(409, "ANALYSIS_STALE", "分析引用的需求版本已变化")
    if analysis.snapshot and not analysis.snapshot.get("operating_status_required"):
        raise AppError(409, "ANALYSIS_STALE", "企业存续筛选规则已更新，请重新生成报告")
    if analysis.recovery_attempts and analysis.snapshot:
        snapshot = analysis.snapshot
        signature = await live_signature(
            session,
            purchase,
            snapshot["policy_document_ids"],
            snapshot.get("supplier_collection_ids"),
            supplier_names=snapshot.get("supplier_background_names"),
            knowledge_approval=snapshot.get("approval_basis") == "KNOWLEDGE",
        )
        if signature != snapshot["signature"]:
            raise AppError(409, "ANALYSIS_STALE", "报价、库存或资料已变化，请重新生成分析")
    if not analysis.snapshot:
        knowledge_approval = bool(purchase.knowledge_collection_ids)
        candidates = []
        if knowledge_approval:
            policy = await selected_search(
                session,
                actor,
                purchase.knowledge_collection_ids,
                f"{purchase.category} 采购预算与审批要求",
            )
        else:
            plan = await procurement_service.build_plan(
                session, purchase, actor, analysis_internal=True
            )
            purchase = await procurement_service.get(session, purchase.id)
            policy, candidates = plan.policy, plan.procurement.candidates
        analysis.snapshot = await capture_evidence(
            session,
            purchase,
            policy,
            planned_candidates=candidates,
            online=analysis.research_options.get("enabled", settings.web_research_enabled),
            knowledge_approval=knowledge_approval,
        )
    analysis.status = "RUNNING"
    analysis.error_code = None
    analysis.retry_at = None
    run.status = "RUNNING"
    await session.commit()


async def report_for_submit(session, purchase, actor, report_id):
    from app.analysis.supplier_review import knowledge_approval_quotes

    analysis = await latest_analysis(session, purchase.id)
    if (
        not analysis
        or not report_id
        or analysis.id != report_id
        or analysis.status != "READY"
        or not analysis.report
    ):
        raise AppError(422, "ANALYSIS_REPORT_REQUIRED", "提交前请完成五阶段分析并核对最新报告")
    if analysis.source_version != purchase.version or set(analysis.outputs) != set(AGENTS):
        raise AppError(409, "ANALYSIS_STALE", "报告对应的需求版本已失效，请重新生成报告")
    if not analysis.snapshot.get("operating_status_required"):
        raise AppError(409, "ANALYSIS_STALE", "企业存续筛选规则已更新，请重新生成报告")
    knowledge_approval = analysis.snapshot.get("approval_basis") == "KNOWLEDGE"
    if purchase.knowledge_collection_ids and not knowledge_approval:
        raise AppError(409, "ANALYSIS_STALE", "知识库审批规则已更新，请重新生成报告")
    if settings.web_research_enabled and analysis.snapshot.get("research_mode") != "ONLINE":
        raise AppError(409, "ANALYSIS_STALE", "当前已启用真实市场分析，请重新生成联网报告")
    if analysis.snapshot.get("research_mode") == "ONLINE" and (
        not analysis.finished_at
        or datetime.now(UTC) - analysis.finished_at
        > timedelta(hours=settings.web_quote_max_age_hours)
    ):
        raise AppError(409, "ANALYSIS_STALE", "联网报告已超过时效，请重新抓取市场资料并生成报告")
    signature = await live_signature(
        session,
        purchase,
        analysis.snapshot["policy_document_ids"],
        analysis.snapshot.get("supplier_collection_ids"),
        supplier_names=analysis.snapshot.get("supplier_background_names"),
        knowledge_approval=knowledge_approval,
    )
    if signature != analysis.snapshot["signature"]:
        raise AppError(409, "ANALYSIS_STALE", "报价、库存、供应商资料或制度已变化，请重新生成报告")
    await require_report_acl(session, actor, analysis.report)
    if analysis.snapshot["blockers"]:
        raise AppError(
            422, "BUSINESS_RULE_VIOLATION", "报告存在阻止提交的问题，请调整需求后重新分析"
        )
    if knowledge_approval:
        if not knowledge_approval_quotes(analysis.snapshot):
            raise AppError(
                422,
                "BUSINESS_RULE_VIOLATION",
                "至少需要一家符合采购条件且原文可追溯的正式入围供应商",
            )
        return json.loads(json.dumps(analysis.report))
    eligible_ids = {row["id"] for row in analysis.snapshot["candidates"] if row["eligible"]}
    suppliers = {
        candidate.supplier.id: candidate.supplier
        for candidate in purchase.candidates
        if str(candidate.id) in eligible_ids
    }
    profiles, _, _ = await capture_supplier_background(
        list(suppliers.values()), online=analysis.snapshot["research_mode"] == "ONLINE"
    )
    if any(supplier_operating_status_issue(profile) for profile in profiles):
        raise AppError(409, "ANALYSIS_STALE", "供应商经营状态待重新核验，请更新资料并重新生成报告")
    # Deep copy freezes exactly what the employee reviewed, independent of later supplier changes.
    return json.loads(json.dumps(analysis.report))
