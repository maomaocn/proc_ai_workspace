import asyncio
import hashlib
import json
import time
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import AnyHttpUrl
from sqlalchemy import select

from app.analysis.evidence import report_markdown
from app.analysis.service import (
    active_actor,
    can_review_knowledge_quotes,
    confirm_knowledge_quote,
    latest_analysis,
    require_report_acl,
    start_analysis,
)
from app.api.deps import CurrentUser, DatabaseSession
from app.core.errors import AppError
from app.db.session import SessionFactory
from app.db.soft_delete import get_live
from app.models.analysis import ProcurementAnalysis
from app.models.approval import ApprovalTask
from app.schemas.analysis import AnalysisRead, AnalysisStart, KnowledgeQuoteConfirmation
from app.services.procurement import procurement_service

router = APIRouter(prefix="/procurements", tags=["Procurement Analysis"])


async def authorize(session, request_id, actor):
    purchase = await procurement_service.get(session, request_id)
    if purchase is None:
        raise AppError(404, "NOT_FOUND", "采购申请不存在")
    if purchase.requester_id == actor.id or "ADMIN" in actor.roles:
        return purchase
    assigned = await session.scalar(
        select(ApprovalTask.id)
        .where(
            ApprovalTask.request_id == request_id,
            ApprovalTask.assignee_id == actor.id,
        )
        .limit(1)
    )
    if not assigned and not await can_review_knowledge_quotes(session, purchase, actor):
        procurement_service.require_read(purchase, actor)
    return purchase


async def readable_analysis(session, purchase, actor, analysis_id=None):
    owner = purchase.requester_id == actor.id or "ADMIN" in actor.roles
    if not owner and not await can_review_knowledge_quotes(session, purchase, actor):
        pinned = (purchase.submitted_report or {}).get("analysis_id")
        if not pinned or (analysis_id and str(analysis_id) != pinned):
            raise AppError(403, "FORBIDDEN", "只能查看随采购申请提交的报告版本")
        analysis_id = uuid.UUID(pinned)
    if analysis_id:
        result = await get_live(session, ProcurementAnalysis, analysis_id)
        if result is None or result.request_id != purchase.id:
            raise AppError(404, "NOT_FOUND", "分析报告不存在")
    else:
        result = await latest_analysis(session, purchase.id)
    if result:
        await require_report_acl(session, actor, result.report or {"facts": result.snapshot})
    return result


@router.post("/{request_id}/analyses", response_model=AnalysisRead, status_code=202)
async def create_analysis(
    request_id: uuid.UUID, body: AnalysisStart, actor: CurrentUser, session: DatabaseSession
):
    purchase = await procurement_service.get(session, request_id, for_update=True)
    return await start_analysis(
        session, purchase, actor, body.version, body.model_dump(exclude={"version"})
    )


@router.get("/{request_id}/analyses/latest", response_model=AnalysisRead | None)
async def get_analysis(request_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    purchase = await authorize(session, request_id, actor)
    return await readable_analysis(session, purchase, actor)


@router.post(
    "/{request_id}/analyses/{analysis_id}/quote-confirmations",
    response_model=AnalysisRead,
    status_code=202,
)
async def confirm_quote(
    request_id: uuid.UUID,
    analysis_id: uuid.UUID,
    body: KnowledgeQuoteConfirmation,
    request: Request,
    actor: CurrentUser,
    session: DatabaseSession,
):
    purchase = await procurement_service.get(session, request_id, for_update=True)
    return await confirm_knowledge_quote(
        session, purchase, actor, analysis_id, body, request.state.request_id
    )


async def analysis_events(request_id, user_id, auth_version=None):
    previous = ""
    started = last_sent = time.monotonic()
    while time.monotonic() - started < 55:
        try:
            async with SessionFactory() as session:
                actor = await active_actor(session, user_id)
                if auth_version is not None and actor.auth_version != auth_version:
                    raise AppError(401, "UNAUTHORIZED", "登录状态已失效，请重新登录")
                purchase = await authorize(session, request_id, actor)
                row = await readable_analysis(session, purchase, actor)
                value = AnalysisRead.model_validate(row).model_dump(mode="json") if row else None
        except AppError as exc:
            yield f"event: access_denied\ndata: {json.dumps({'code': exc.code})}\n\n"
            return
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True)
        revision = hashlib.sha256(payload.encode()).hexdigest()[:24]
        if revision != previous:
            yield f"id: {revision}\nevent: analysis\ndata: {payload}\n\n"
            previous = revision
            last_sent = time.monotonic()
        elif time.monotonic() - last_sent >= 10:
            yield ": keep-alive\n\n"
            last_sent = time.monotonic()
        if value is None or value["status"] in {"READY", "FAILED"}:
            return
        await asyncio.sleep(0.5)


@router.get("/{request_id}/analyses/events")
async def stream_analysis(request_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    purchase = await authorize(session, request_id, actor)
    await readable_analysis(session, purchase, actor)
    user_id = actor.id
    auth_version = actor.auth_version
    await session.commit()
    return StreamingResponse(
        analysis_events(request_id, user_id, auth_version),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/{request_id}/analyses/{analysis_id}/report")
async def download_report(
    request_id: uuid.UUID,
    analysis_id: uuid.UUID,
    actor: CurrentUser,
    session: DatabaseSession,
    app_origin: AnyHttpUrl | None = None,
):
    purchase = await authorize(session, request_id, actor)
    row = await readable_analysis(session, purchase, actor, analysis_id)
    if not row or row.status != "READY" or not row.report:
        raise AppError(409, "REPORT_NOT_READY", "报告尚未生成完成")
    return PlainTextResponse(
        report_markdown(row.report, app_origin=str(app_origin) if app_origin else None),
        headers={
            "Content-Disposition": f'attachment; filename="procurement-report-{analysis_id}.md"',
            "Cache-Control": "no-store",
        },
    )
