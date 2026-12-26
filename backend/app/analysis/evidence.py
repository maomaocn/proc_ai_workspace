import hashlib
import json
import re
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html import escape
from urllib.parse import quote as url_quote
from urllib.parse import urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.report_claims import SUPPLIER_FIELDS, original_supplier_value
from app.analysis.risk_review import (
    POLICY_CHECK,
    QUOTE_CHECK,
    shortlisted_quotes,
)
from app.analysis.supplier_background import (
    background_fixture_signature,
    capture_supplier_background,
    supplier_operating_status_issue,
)
from app.analysis.supplier_review import report_quote_rows, report_supplier_groups
from app.core.delivery import delivery_issue, quote_delivery_workdays
from app.core.quote_facts import available_quantity
from app.models.knowledge import KnowledgeDocument
from app.models.procurement import PurchaseRequest, Supplier

REQUIREMENT_LABELS = {
    "title": "申请标题",
    "category": "采购品类",
    "item_description": "商品描述",
    "quantity": "采购数量",
    "unit_price_limit": "单价上限",
    "total_budget": "总预算",
    "max_delivery_workdays": "最晚交货（工作日）",
    "purpose": "采购用途",
    "priority": "优先级",
    "notes": "备注",
}
PRIORITY_LABELS = {"LOW": "低", "NORMAL": "普通", "HIGH": "高"}
RISK_LABELS = {"LOW": "低", "MEDIUM": "中", "HIGH": "高", "UNKNOWN": "待核验"}


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def requirement(purchase: PurchaseRequest) -> dict:
    return {
        key: str(value) if isinstance(value, Decimal) else value
        for key in REQUIREMENT_LABELS
        if (value := getattr(purchase, key)) is not None
    }


def confirmed_requirement_summary(value: dict) -> str:
    """Keep confirmed business fields out of model/reference-document paraphrases."""
    delivery = value.get("max_delivery_workdays")
    return (
        f"已确认需求：{value['quantity']} 件{value['category']}；"
        f"商品描述：{value.get('item_description') or '未指定'}；"
        f"单价上限人民币 {value['unit_price_limit']} 元，"
        f"总预算人民币 {value['total_budget']} 元；用途：{value['purpose']}。"
        + (f"交货上限 {delivery} 个工作日。" if delivery is not None else "")
    )


async def live_signature(
    session: AsyncSession,
    purchase: PurchaseRequest,
    policy_ids: list[str],
    supplier_collection_ids: list[str] | None = None,
    supplier_names: list[str] | None = None,
    *,
    knowledge_approval: bool = False,
) -> str:
    # Include live quote/inventory/supplier data, not just the draft version. A report cannot be
    # silently reused after a manager changes a quote, stock, supplier dossier or cited document.
    candidates = [
        {
            "id": str(c.id),
            "quote_id": str(c.source_quote_id),
            "supplier_id": str(c.supplier_id),
            "quantity": c.quantity,
            "unit_price": str(c.unit_price),
            "total_price": str(c.total_price),
            "quote_price": str(c.source_quote.unit_price),
            "quote_time": str(c.source_quote.quoted_at),
            "stock": c.item.available_qty,
            "item_active": c.item.active,
            "reference_price": str(c.item.reference_price),
            "supplier_active": c.supplier.active,
            "background": c.supplier.background,
            "quote_source": c.source_quote.source_type,
            "quote_evidence": c.source_quote.evidence,
            "quote_valid_until": str(c.source_quote.valid_until),
        }
        for c in (() if knowledge_approval else purchase.candidates)
    ]
    policies = []
    if policy_ids:
        rows = (
            await session.execute(
                select(
                    KnowledgeDocument.id,
                    KnowledgeDocument.status,
                    KnowledgeDocument.updated_at,
                ).where(KnowledgeDocument.id.in_(policy_ids))
            )
        ).all()
        policies = sorted([tuple(map(str, row)) for row in rows])
    supplier_scope = {}
    if supplier_collection_ids is not None:
        documents = (
            await session.execute(
                select(
                    KnowledgeDocument.id,
                    KnowledgeDocument.status,
                    KnowledgeDocument.sha256,
                    KnowledgeDocument.updated_at,
                    KnowledgeDocument.index_version,
                ).where(KnowledgeDocument.collection_id.in_(supplier_collection_ids))
            )
        ).all()
        supplier_scope = {
            "supplier_documents": sorted(tuple(map(str, row)) for row in documents),
            "supplier_scope": sorted(supplier_collection_ids),
        }
        if knowledge_approval:
            supplier_scope["approval_basis"] = "KNOWLEDGE"
            supplier_scope["background_fixture"] = await background_fixture_signature()
        elif supplier_names is None:
            # Reports stored by the previous workflow already include these bindings in their hash.
            from app.models.supplier_dossier import SupplierDossierDraft, SupplierExtraction

            bindings = (
                await session.execute(
                    select(
                        SupplierDossierDraft.id,
                        SupplierDossierDraft.status,
                        SupplierDossierDraft.version,
                        SupplierDossierDraft.updated_at,
                        SupplierDossierDraft.supplier_id,
                        Supplier.name,
                        Supplier.active,
                        Supplier.demo_data,
                        Supplier.credit_code,
                        Supplier.updated_at,
                    )
                    .join(
                        SupplierExtraction,
                        SupplierDossierDraft.extraction_id == SupplierExtraction.id,
                    )
                    .join(KnowledgeDocument, SupplierExtraction.document_id == KnowledgeDocument.id)
                    .outerjoin(Supplier, SupplierDossierDraft.supplier_id == Supplier.id)
                    .where(
                        KnowledgeDocument.collection_id.in_(supplier_collection_ids),
                        SupplierExtraction.source_index_version == KnowledgeDocument.index_version,
                    )
                )
            ).all()
            supplier_scope["supplier_dossier_bindings"] = sorted(
                tuple(map(str, row)) for row in bindings
            )
        else:
            backgrounds = (
                (
                    await session.execute(
                        select(Supplier.id, Supplier.name, Supplier.demo_data, Supplier.background)
                        .where(Supplier.name.in_(supplier_names))
                        .order_by(Supplier.id)
                    )
                ).all()
                if supplier_names
                else []
            )
            supplier_scope["supplier_backgrounds"] = [list(row) for row in backgrounds]
    return digest(
        {
            "requirement": requirement(purchase),
            "candidates": sorted(candidates, key=lambda c: c["id"]),
            "policies": policies,
            **supplier_scope,
            **(
                {"knowledge_collection_ids": purchase.knowledge_collection_ids}
                if purchase.knowledge_collection_ids is not None
                else {}
            ),
            **(
                {"knowledge_quote_confirmations": purchase.knowledge_quote_confirmations}
                if knowledge_approval and purchase.knowledge_quote_confirmations
                else {}
            ),
        }
    )


async def capture_evidence(
    session, purchase, policy, *, planned_candidates=(), online=False, knowledge_approval=False
) -> dict:
    sources = {
        f"request:{purchase.id}": {"kind": "CONFIRMED_REQUIREMENT", "reference": str(purchase.id)}
    }
    candidates = []
    for c in planned_candidates:
        days = quote_delivery_workdays(c.source_quote.evidence)
        deadline_issue = delivery_issue(days, purchase.max_delivery_workdays)
        eligible = (
            c.stock_sufficient
            and c.within_unit_limit
            and c.within_total_budget
            and not deadline_issue
            and c.item.active
            and c.supplier.active
            and (
                not online
                or (
                    c.source_quote.source_type != "DEMO"
                    and c.source_quote.valid_until is not None
                    and c.source_quote.valid_until > datetime.now(UTC)
                )
            )
        )
        source_id = f"quote:{c.source_quote_id}"
        sources[source_id] = {
            "kind": "DEMO_QUOTE"
            if c.source_quote.source_type == "DEMO"
            else c.source_quote.source_type,
            "reference": (c.source_quote.evidence or {}).get("source_reference")
            or str(c.source_quote_id),
            "url": (c.source_quote.evidence or {}).get("source_url"),
            "evidence": c.source_quote.evidence,
            "observed_at": c.source_quote.quoted_at.isoformat(),
            "supplier_name": c.supplier.name,
            "excerpt": (
                f"{c.supplier.name}，单价 {c.unit_price} 元，"
                f"{c.quantity} 件合计 {c.total_price} 元"
                + (f"，交期 {days} 个工作日。" if days is not None else "，交期待核对。")
            ),
        }
        candidates.append(
            {
                "id": str(c.id),
                "supplier_id": str(c.supplier_id),
                "supplier": c.supplier.name,
                "category": c.item.category,
                "model": c.item.model,
                "sku": c.item.sku,
                "quantity": c.quantity,
                "unit_price": str(c.unit_price),
                "total_price": str(c.total_price),
                "budget_difference": str(purchase.total_budget - c.total_price),
                "reference_difference": str(c.unit_price - c.item.reference_price),
                "stock": available_quantity(c.item.available_qty, c.source_quote.evidence),
                "eligible": eligible,
                "delivery_workdays": days,
                **({"ineligible_reason": deadline_issue} if deadline_issue else {}),
                "source": source_id,
                "quoted_at": c.source_quote.quoted_at.isoformat(),
                "source_type": c.source_quote.source_type,
                "valid_until": c.source_quote.valid_until.isoformat()
                if c.source_quote.valid_until
                else None,
                "quote_evidence": c.source_quote.evidence,
            }
        )
    supplier_ids = {c.supplier_id for c in planned_candidates}
    warnings = [
        "已登记报价须逐项核对凭证、税运、交期、可供数量和有效期；知识库文档不自动登记为库存或报价。"
        if online
        else "报价来自本地 DEMO 数据，不代表实时市场行情；交付时间须人工确认。"
    ]
    supplier_rows = []
    if not knowledge_approval:
        supplier_rows = (
            await session.scalars(
                select(Supplier).where(Supplier.id.in_(supplier_ids)).order_by(Supplier.id)
            )
        ).all()
    else:
        warnings = ["采购审批依据所选知识库的原文报价和正式入围名单。"]
    suppliers, background_sources, background_warnings = await capture_supplier_background(
        supplier_rows, online=online
    )
    sources.update(background_sources)
    warnings.extend(background_warnings)
    profiles = {supplier["id"]: supplier for supplier in suppliers}
    status_blocked = False
    for candidate in candidates:
        if issue := supplier_operating_status_issue(profiles.get(candidate["supplier_id"])):
            status_blocked = True
            candidate["eligible"] = False
            candidate["ineligible_reason"] = "；".join(
                filter(None, [candidate.get("ineligible_reason"), issue])
            )
    policy_ids = [str(h.document_id) for h in policy.hits]
    policy_collections = []
    if policy_ids:
        policy_collections = [
            str(value)
            for value in (
                await session.scalars(
                    select(KnowledgeDocument.collection_id)
                    .where(KnowledgeDocument.id.in_(policy_ids))
                    .distinct()
                )
            ).all()
        ]
    for hit in policy.hits:
        sources[f"policy:{hit.chunk_id}"] = {
            "kind": "KNOWLEDGE_CITATION",
            **hit.model_dump(mode="json"),
        }
    if not policy.has_sufficient_evidence:
        warnings.append(
            "本次未选择知识库，未自动检索默认库；制度依据需要人工核对。"
            if purchase.knowledge_collection_ids == []
            else "未检索到足够制度依据，需人工核对适用制度。"
        )
    blockers = (
        []
        if knowledge_approval or any(c["eligible"] for c in candidates)
        else [
            "没有来源有效、库存充足且预算内的真实报价。请由采购员登记核对后的报价，再重新生成分析报告。"
            if online
            else "没有库存充足、供应商有效且预算内的候选方案。"
        ]
    )
    if blockers and purchase.max_delivery_workdays is not None:
        blockers.append(
            f"暂无同时满足预算、数量及 {purchase.max_delivery_workdays} 个工作日交期上限的报价。"
        )
    if blockers and status_blocked:
        blockers.append("提交审批须有经营状态为存续且满足本次采购条件的供应商报价。")
    return {
        "requirement": requirement(purchase),
        "knowledge_collection_ids": purchase.knowledge_collection_ids,
        **({"approval_basis": "KNOWLEDGE"} if knowledge_approval else {}),
        "research_mode": "ONLINE" if online else "OFFLINE_DEMO",
        "operating_status_required": True,
        "market_prices": [],
        "candidates": candidates,
        "suppliers": suppliers,
        "policy": policy.model_dump(mode="json"),
        "sources": sources,
        "warnings": warnings,
        "blockers": blockers,
        "risk_floor": "HIGH" if blockers else "MEDIUM",
        "policy_document_ids": policy_ids,
        "policy_collection_ids": policy_collections,
        "signature": await live_signature(
            session, purchase, policy_ids, knowledge_approval=knowledge_approval
        ),
    }


def stage_evidence(agent: str, snapshot: dict, outputs: dict) -> dict:
    evidence_reporting = "supplier_review" in snapshot
    facts = {
        "warnings": snapshot["warnings"],
        "approval_basis": snapshot.get("approval_basis"),
        "approval_quote_count": snapshot.get("approval_quote_count", 0),
        "risk_floor": snapshot["risk_floor"],
        "blockers": snapshot["blockers"],
        "research_mode": snapshot.get("research_mode", "OFFLINE_DEMO"),
        "eligible_quote_count": sum(bool(row.get("eligible")) for row in snapshot["candidates"]),
    }
    if risk_review := snapshot.get("risk_review"):
        facts["assessed_risk_level"] = risk_review["level"]
        if agent == "risk_agent":
            facts["risk_review"] = risk_review
        if agent == "report_agent":
            facts["shortlisted_quote_sources"] = [
                quote["source"] for _, quote in shortlisted_quotes(snapshot) if quote
            ]
    if agent in {"supplier_agent", "risk_agent", "report_agent"} and "supplier_review" in snapshot:
        review = snapshot["supplier_review"]
        formal, alternates = report_supplier_groups(review)
        ranking_fields = (
            "name",
            "rank",
            "total_score",
            "shortlisted",
            "comparison_status",
            "selection_reason",
            "candidate_ids",
            "facts",
            "notes",
            "evidence_ids",
        )
        if agent == "supplier_agent":
            ranking_fields += ("criteria", "document_facts")
        facts["supplier_review"] = {
            **review,
            "ranking": [
                {key: row[key] for key in ranking_fields if key in row}
                for row in (formal if agent == "risk_agent" else [*formal, *alternates])
            ],
        }
    if agent == "requirements_agent":
        # The individual policy hits already appear as separate citable sources.
        facts.update(
            requirement=snapshot["requirement"],
            policy={key: value for key, value in snapshot["policy"].items() if key != "hits"},
        )
        prefixes = ("request:", "policy:", POLICY_CHECK)
    elif agent == "supplier_agent":
        formal, alternates = report_supplier_groups(snapshot.get("supplier_review", {}))
        listed_ids = {
            row.get("background_profile_id") or row.get("linked_supplier_id")
            for row in [*formal, *alternates]
        }
        facts["suppliers"] = [
            profile for profile in snapshot["suppliers"] if profile["id"] in listed_ids
        ]
        facts["supplier_web_research"] = snapshot.get("online_research", {}).get(
            "supplier_agent", {}
        )
        prefixes = ("request:", "supplier:", "knowledge:", "quote:", "web:supplier:")
    else:
        facts.update(
            requirement=snapshot["requirement"],
            candidates=report_quote_rows(snapshot),
            market_prices=snapshot.get("market_prices", [])[:12],
        )
        facts["candidates"] = [
            {
                **c,
                "quote_evidence": {
                    key: (str(value)[:240] if value is not None else None)
                    for key, value in (c.get("quote_evidence") or {}).items()
                    if key
                    in {
                        "source_url",
                        "source_reference",
                        "specification",
                        "terms",
                        "verification",
                        "confirmed_at",
                    }
                },
            }
            for c in facts["candidates"]
        ]
        if agent in {"price_agent", "report_agent"} and "knowledge_quotes" in snapshot:
            facts["knowledge_quotes"] = snapshot["knowledge_quotes"]
        prefixes = (
            ("request:", "quote:", "knowledge:", "web:market:", QUOTE_CHECK)
            if agent == "price_agent"
            else ("request:", "supplier:", "quote:", "policy:", "knowledge:", "web:", "analysis:")
        )
    sources = {key: value for key, value in snapshot["sources"].items() if key.startswith(prefixes)}
    knowledge_quote_ids = {
        sid for quote in facts.get("knowledge_quotes", []) for sid in quote["evidence_ids"]
    }
    if agent == "price_agent":
        facts["knowledge_price_conflicts"] = snapshot.get("knowledge_price_conflicts", [])
        knowledge_quote_ids.update(
            quote["source_id"]
            for conflict in facts["knowledge_price_conflicts"]
            for quote in conflict["quotes"]
        )
        sources = {
            key: value
            for key, value in sources.items()
            if not key.startswith("knowledge:") or key in knowledge_quote_ids
        }
    quote_ids = {quote["source"] for quote in report_quote_rows(snapshot)}
    sources = {
        key: value
        for key, value in sources.items()
        if not key.startswith("quote:") or key in quote_ids
    }
    if review := facts.get("supplier_review"):
        used_supplier_sources = knowledge_quote_ids | {
            sid for row in review["ranking"] for sid in row["evidence_ids"]
        }
        sources = {
            key: value
            for key, value in sources.items()
            if value["kind"] != "KNOWLEDGE_SUPPLIER" or key in used_supplier_sources
        }
        if agent == "supplier_agent":
            fixture_ids = {
                sid
                for profile in facts["suppliers"]
                for sid in [profile["source"], *profile.get("field_sources", {}).values()]
            }
        else:
            risk = facts.get("risk_review", {})
            fixture_ids = set(risk.get("basis", {}).get("evidence_ids", []))
            fixture_ids.update(
                sid for item in risk.get("items", []) for sid in item["evidence_ids"]
            )
        sources = {
            key: value
            for key, value in sources.items()
            if value["kind"] not in {"SUPPLIER_BACKGROUND_FIXTURE", "LOCAL_SUPPLIER_DOSSIER"}
            or key in fixture_ids
        }
    # Keep prompts bounded; full provenance and original dossiers remain in the saved report.
    web = sorted(
        [(k, v) for k, v in sources.items() if k.startswith("web:")],
        key=lambda kv: kv[1]["kind"] == "WEB_SEARCH_SNIPPET",
    )[:12]
    sources = {k: v for k, v in sources.items() if not k.startswith("web:")}
    sources = {
        k: {field: value for field, value in source.items() if field != "evidence"}
        for k, source in sources.items()
    }
    for source in sources.values():
        if source.get("kind") == "KNOWLEDGE_SUPPLIER":
            source["excerpt"] = source.get("excerpt", "")[:600]
    for key, value in web:
        sources[key] = {
            **value,
            "excerpt": value.get("excerpt", "")[:700],
            "snippet": value.get("snippet", "")[:300],
        }
    if "supplier_web_research" in facts:
        research = facts["supplier_web_research"]
        facts["supplier_web_research"] = {
            "status": research.get("status"),
            "queries": [
                {
                    "company_name": r.get("company_name"),
                    "query": r.get("query"),
                    "status": r.get("status"),
                    "errors": r.get("errors"),
                }
                for r in research.get("results", [])
            ],
        }
    bounded_outputs = {
        name: {
            **value,
            "summary": value["summary"][:400],
            "findings": [s[:140] for s in value["findings"][:4]],
            "concerns": [s[:140] for s in value["concerns"][:4]],
        }
        for name, value in outputs.items()
        if agent != "price_agent"
    }
    return {
        "agent": agent,
        "facts": facts,
        "sources": sources,
        "upstream": bounded_outputs,
        "upstream_text_excerpted": True,
        "evidence_reporting": evidence_reporting,
    }


def make_report(analysis, provider: str, model: str) -> dict:
    body = {
        "analysis_id": str(analysis.id),
        "request_id": str(analysis.request_id),
        "report_version": analysis.report_version,
        "source_version": analysis.source_version,
        "provider": provider.upper(),
        "model": model,
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": analysis.outputs["report_agent"]["summary"],
        "risk_level": max(
            [
                analysis.snapshot["risk_floor"],
                *[o["risk_level"] for o in analysis.outputs.values()],
            ],
            key=lambda value: {"LOW": 0, "UNKNOWN": 1, "MEDIUM": 2, "HIGH": 3}[value],
        ),
        "facts": analysis.snapshot,
        "agents": analysis.outputs,
        "recommended_candidate_id": analysis.outputs["report_agent"].get(
            "recommended_candidate_id"
        ),
    }
    if risk_review := analysis.snapshot.get("risk_review"):
        body["risk_level"] = risk_review["level"]
        body["risk_review"] = risk_review
    body["sha256"] = digest(body)
    return body


def report_markdown(report: dict, *, app_origin: str | None = None) -> str:
    facts = report["facts"]
    online = facts.get("research_mode") == "ONLINE"
    eligible = sum(bool(c["eligible"]) for c in facts["candidates"])
    knowledge_approval = facts.get("approval_basis") == "KNOWLEDGE"
    risk_review = report.get("risk_review")
    quotes = report_quote_rows(facts)
    listed_quote_sources = (
        {}
        if knowledge_approval
        else {quote["source"]: quote for quote in quotes if "source" in quote}
    )
    origin = urlsplit(app_origin or "")
    app_base = (
        f"{origin.scheme}://{origin.netloc}"
        if origin.scheme in {"http", "https"}
        and origin.hostname
        and not (origin.username or origin.password)
        else ""
    )

    cited_sources = set()

    def anchor(source_id):
        return "evidence-" + hashlib.sha256(source_id.encode()).hexdigest()[:16]

    def plain_markdown(value, newline=" "):
        text = escape(str(value), quote=False).replace("\r\n", "\n").replace("\r", "\n")
        return re.sub(r"([\\`*_[\]|])", r"\\\1", text).replace("\n", newline)

    def source_label(source_id, source):
        if source.get("kind") == "CONFIRMED_REQUIREMENT":
            return "已确认需求"
        if quote := listed_quote_sources.get(source_id):
            return f"{quote['supplier']} · 登记报价"
        label = (
            " · ".join(
                filter(
                    None,
                    [
                        source.get("supplier_name"),
                        source.get("filename") or source.get("reference"),
                    ],
                )
            )
            or source_id
        )
        if source.get("page_number"):
            label += f" · 第 {source['page_number']} 页"
        if source.get("page_review_id"):
            label += " · 人工校准"
        return label

    def sources_for(ids):
        links = []
        for source_id in ids:
            source = facts["sources"].get(source_id)
            if source is None:
                links.append(plain_markdown(source_label(source_id, {})))
                continue
            cited_sources.add(source_id)
            label = plain_markdown(source_label(source_id, source))
            links.append(f"[{label}](#{anchor(source_id)})")
        return "、".join(links)

    def document_link(source):
        if not app_base or not (document_id := source.get("document_id")):
            return ""
        query = {
            name: source[key]
            for name, key in (
                ("chunk", "chunk_id"),
                ("page", "page_number"),
                ("excerptStart", "excerpt_start"),
                ("excerptEnd", "excerpt_end"),
            )
            if source.get(key) is not None
        }
        path = url_quote(str(document_id), safe="")
        return f"{app_base}/knowledge/documents/{path}" + (f"?{urlencode(query)}" if query else "")

    def cell(value):
        if value is None:
            return "待核对"
        if isinstance(value, bool):
            return "是" if value else "否"
        return str(value).replace("|", "\\|").replace("\n", " ")

    requirement_rows = []
    for field, label in REQUIREMENT_LABELS.items():
        value = facts["requirement"].get(field)
        if value is None or value == "":
            continue
        if field == "priority":
            value = PRIORITY_LABELS.get(value, "未知")
        elif field in {"unit_price_limit", "total_budget"}:
            with suppress(InvalidOperation):
                value = f"¥{Decimal(str(value)):,.2f}"
        text = (
            escape(str(value), quote=False)
            .replace("\\", "\\\\")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )
        requirement_rows.append(f"| {label} | {cell(text)} |")

    rows = [
        "# 采购分析报告",
        "**真实报价模式（ONLINE）：测试文档和 DEMO 报价不能作为真实采购依据。**"
        if online
        else (
            "**流程演练模式（OFFLINE_DEMO）：包含历史 / 测试 DEMO 数据，"
            "不代表真实市场报价；仅用于模拟流程。**"
        ),
        (
            f"符合报批条件的正式入围供应商：{facts['approval_quote_count']} 家（依据知识库原文）。"
            if knowledge_approval
            else f"已登记候选：{len(facts['candidates'])} 个；符合提交条件：{eligible} 个。"
        )
        + (
            "存在阻断项，暂不可提交审批。"
            if facts["blockers"]
            else "无报价阻断项，仍须核对报告后提交审批。"
        ),
        *[f"- 阻断：{issue}" for issue in facts["blockers"]],
        "知识库用于检索资料；上传文档不会自动创建库存和供应商报价。"
        if online and not facts["candidates"] and not knowledge_approval
        else "",
        f"版本：{report['report_version']} | 需求版本：{report['source_version']} | "
        f"来源：{report['provider']} / {report['model']}",
        f"生成时间：{report['generated_at']}",
        f"报告 SHA-256：{report['sha256']}",
        "",
        '<a id="report-requirements"></a>',
        "",
        "## 采购需求",
        "",
    ]
    if requirement_rows:
        rows += ["| 项目 | 内容 |", "| --- | --- |", *requirement_rows, ""]
    else:
        rows += ["暂无采购需求信息。", ""]
    if "knowledge_quotes" in facts:
        rows += [
            "",
            "## 知识库报价比较",
            "按知识库原文报价和本次采购数量计算，报价有效期与实际供货需核对。",
            "",
            "|供应商|单价（元）|合计（元）|预算余量（元）|可供量|交期（工作日）|出处|",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for quote in facts["knowledge_quotes"]:
            name = quote["supplier"].replace("|", "\\|")
            rows.append(
                f"|{name}|{quote['unit_price']}|{quote['total_price']}|{quote['budget_difference']}|"
                f"{cell(quote['stock'])}|{quote['delivery_workdays'] or '待核对'}|"
                f"{sources_for(quote['evidence_ids'])}|"
            )
        if not facts["knowledge_quotes"]:
            rows += ["", "暂无符合筛选条件的知识库报价。"]
    confirmed_quotes = [
        quote for quote in facts.get("knowledge_quotes", []) if quote.get("price_confirmation")
    ]
    if confirmed_quotes:
        rows += [
            "",
            "## 采购员确认的报价",
            "|供应商|已确认单价（元）|合计（元）|价格项（30分）|核价人|出处|",
            "|---|---:|---:|---:|---|---|",
        ]
        for quote in confirmed_quotes:
            rows.append(
                f"|{plain_markdown(quote['supplier'])}|{quote['unit_price']}|{quote['total_price']}|"
                f"{cell(quote['price_score'])}|{plain_markdown(quote['price_confirmation']['confirmed_by'])}|"
                f"{sources_for([quote['source']])}|"
            )
    if conflicts := facts.get("knowledge_price_conflicts"):
        rows += [
            "",
            "## 报价冲突待核对",
            "以下单价待确认有效报价，暂不用于价格评分、金额核算或报批。",
            "",
            "|供应商|原文单价（元）|出处|",
            "|---|---:|---|",
        ]
        for conflict in conflicts:
            for quote in conflict["quotes"]:
                rows.append(
                    f"|{plain_markdown(conflict['supplier'])}|{quote['unit_price']}|"
                    f"{sources_for([quote['source_id']])}|"
                )
    review = facts.get("supplier_review")
    if review:
        formal, alternates = report_supplier_groups(review)
        rows += [
            "",
            "## 三家供应商入围比较与评分",
            "",
            f"扫描范围：{review['document_count']} 份文档、{review['chunk_count']} 个片段；"
            f"识别 {review['supplier_count']} 家，"
            f"正式入围 {len(formal)} 家，备选 {len(alternates)} 家。",
        ]
        if len(formal) < (target := review.get("target_count", 3)):
            rows.append(f"距离三家正式入围还差 {target - len(formal)} 家。")
        if review.get("knowledge_match_count") is not None:
            rows.append(f"知识库初筛符合 {review['knowledge_match_count']} 家。")
        rows.append("评分口径（满分100）：" + review["rules"])
        for heading, suppliers in (("正式入围供应商", formal), ("备选供应商", alternates)):
            rows.extend(["", f"### {heading}（{len(suppliers)} 家）"])
            if not suppliers:
                continue
            rows += [
                "",
                "|排名|供应商|价格/30|供货/25|交期/20|保修/15|凭证/10|总分/100|条件状态|",
                "|---:|---|---:|---:|---:|---:|---:|---:|---|",
            ]
            for supplier in suppliers:
                scores = [
                    c["score"] if c["score"] is not None else "待核实(计0)"
                    for c in supplier["criteria"]
                ]
                rows.append(
                    "|"
                    + "|".join(
                        [
                            str(supplier["rank"]),
                            supplier["name"].replace("|", "\\|"),
                            *scores,
                            supplier["total_score"],
                            supplier["comparison_status"],
                        ]
                    )
                    + "|"
                )
            for supplier in suppliers:
                rows += [
                    "",
                    f"#### {supplier['name']}",
                    supplier["selection_reason"],
                    *[
                        f"- 原文{label}：{original_supplier_value(supplier, field)}"
                        + (f"（{sources_for([fact['source_id']])}）" if fact else "")
                        for field, (label, _) in SUPPLIER_FIELDS.items()
                        if "document_facts" in supplier
                        for fact in [supplier["document_facts"].get(field)]
                    ],
                    *[f"- {reason}" for reason in supplier["reasons"]],
                    "- 资料出处：" + sources_for(supplier["evidence_ids"]),
                ]
        rows += [*[f"- 名单核对：{w}" for w in review.get("warnings", [])], ""]
    if not knowledge_approval:
        rows += [
            "",
            "## 已登记报价比较（后端计算，来源逐项列明）",
            "|型号|供应商|需求数量|可用库存|单价|合计|预算差额|交期（工作日）|来源|可提交|",
            "|---|---|---:|---:|---:|---:|---:|---:|---|---|",
        ]

    rows += [
        "|"
        + "|".join(
            cell(c.get(k))
            for k in (
                "model",
                "supplier",
                "quantity",
                "stock",
                "unit_price",
                "total_price",
                "budget_difference",
                "delivery_workdays",
                "source_type",
                "eligible",
            )
        )
        + "|"
        for c in quotes
    ]
    cited_sources.update(quote["source"] for quote in quotes if "source" in quote)
    if not quotes and not knowledge_approval:
        rows.append("暂无可列出的关联报价。" if facts["candidates"] else "暂无已登记报价。")
    if facts.get("research_mode") == "ONLINE":
        rows += [
            "",
            "## 公开网页市场标价（配置与交易条件待核对）",
            "|商品|标价|币种|类型|抓取时间|原网页|",
            "|---|---:|---|---|---|---|",
        ]
        rows += [
            "|"
            + "|".join(
                cell(o[k])
                for k in (
                    "product_name",
                    "unit_price",
                    "currency",
                    "price_kind",
                    "observed_at",
                    "source_url",
                )
            )
            + "|"
            for o in facts.get("market_prices", [])
        ]
        if not facts.get("market_prices"):
            rows += ["没有可验证的具体商品标价，未用搜索摘要或示例价补齐。"]
    if risk_review:
        rows += [
            "",
            "## 风险评估明细",
            "",
            "| 风险事项 | 风险等级 | 判定依据 | 原文引用 |",
            "| --- | --- | --- | --- |",
        ]
        items = [
            {"title": "综合风险评级", "level": risk_review["level"], **risk_review["basis"]},
            *risk_review["items"],
        ]
        for item in items:
            title = plain_markdown(item["title"])
            level = RISK_LABELS.get(item["level"], "待核验")
            detail = plain_markdown(item["detail"], "<br>")
            sources = sources_for(item["evidence_ids"]) or "暂无可引用依据"
            rows.append(f"| {title} | {level} | {detail} | {sources} |")
    rows += [
        "",
        *(
            ["## 核验事项", *[f"- {s}" for s in [*facts["warnings"], *facts["blockers"]]]]
            if not risk_review
            else []
        ),
        "",
        "## 证据索引",
    ]
    for source_id, source in facts["sources"].items():
        if source_id not in cited_sources:
            continue
        label = plain_markdown(source_label(source_id, source))
        rows += ["", f'<a id="{anchor(source_id)}"></a>', "", f"### {label}"]
        if source.get("kind") == "CONFIRMED_REQUIREMENT":
            rows += ["", "[查看已确认需求](#report-requirements)"]
        if excerpt := source.get("excerpt") or source.get("snippet"):
            rows += ["", *(f"> {plain_markdown(line)}" for line in excerpt.splitlines())]
        url = document_link(source)
        link_label = "查看原始片段" if url else "查看原网页"
        if url := url or source.get("url"):
            with suppress(ValueError):
                parsed = urlsplit(url)
                if (
                    parsed.scheme in {"http", "https"}
                    and parsed.hostname
                    and not (parsed.username or parsed.password)
                ):
                    safe_url = url_quote(url, safe=":/?#[]@!$&'()*+,;=%")
                    rows += ["", f"[{link_label}](<{safe_url}>)"]
    return "\n".join(rows)
