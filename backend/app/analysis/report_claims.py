import re
from decimal import Decimal

from app.schemas.analysis import AgentAssessment

from .risk_review import POLICY_CHECK, QUOTE_CHECK

SUPPLIER_FIELDS = {
    "price": ("人民币单价", "元"),
    "stock": ("可供数量", ""),
    "delivery": ("交期", "个工作日"),
    "warranty": ("保修", "年"),
}


def original_supplier_value(supplier: dict, field: str) -> str:
    original = supplier.get("document_facts", {}).get(field)
    if not original:
        return "原文待核对"
    value = original["value"]
    if field == "stock":
        unit = original.get("unit")
        if not unit:
            # Previously stored reports have only the field excerpt.
            match = re.fullmatch(
                rf"(?:可供数量|可供|可用数量|库存|仅有)\s*[：:]?\s*{re.escape(str(value))}\s*(台|件|个|套)",
                original.get("excerpt", "").strip(),
            )
            unit = match[1] if match else ""
        return f"{value} {unit}".rstrip()
    return f"{value} {SUPPLIER_FIELDS[field][1]}"


def apply_evidence_findings(agent: str, assessment: AgentAssessment, context: dict) -> None:
    """Write factual report text from the authorized snapshot, keyed by supplier and field."""
    facts, sources = context["facts"], context["sources"]
    citations = [sid for sid in sources if sid.startswith("request:")]
    assessment.findings = []
    assessment.concerns = []
    if risk_level := facts.get("assessed_risk_level"):
        assessment.risk_level = risk_level
    eligible = [quote for quote in facts.get("candidates", []) if quote["eligible"]]
    eligible_count = facts["eligible_quote_count"]
    knowledge_approval = facts.get("approval_basis") == "KNOWLEDGE"
    if agent == "requirements_agent":
        if not facts["policy"].get("has_sufficient_evidence"):
            assessment.findings.append("采购制度依据待核对。")
        citations.append(POLICY_CHECK)
    elif agent == "supplier_agent":
        review = facts["supplier_review"]
        assessment.concerns.extend(review.get("warnings", [])[:4])
        for supplier in review["ranking"]:
            values = "，".join(
                f"{label} {original_supplier_value(supplier, key)}"
                for key, (label, _) in SUPPLIER_FIELDS.items()
            )
            reviewed = any(
                field.get("text_origin") == "REVIEWED"
                for field in supplier.get("document_facts", {}).values()
            )
            basis = "知识库取值（含人工校准）" if reviewed else "知识库原文"
            assessment.findings.append(f"{supplier['name']}的{basis}：{values}。")
            citations.extend(
                fact["source_id"] for fact in supplier.get("document_facts", {}).values()
            )
        fixture_profiles = [
            row for row in facts.get("suppliers", []) if row["verification"] == "SIMULATED"
        ]
        if fixture_profiles:
            assessment.findings.append(
                f"已从文件挡板读取 {len(fixture_profiles)} 家所列供应商的演练背景资料。"
            )
            citations.extend(
                sid
                for row in fixture_profiles
                for sid in [row["source"], *row["field_sources"].values()]
            )
        research = facts.get("supplier_web_research", {})
        public_sources = [sid for sid in sources if sid.startswith("web:supplier:")]
        if public_sources:
            assessment.findings.append("已收录公开背景资料线索，主体和资质状态待核验。")
            citations.extend(public_sources)
        elif research.get("status"):
            assessment.concerns.append("本次未获取可引用的供应商公开背景资料。")
    elif agent in {"price_agent", "report_agent"}:
        if agent == "price_agent":
            if "knowledge_quotes" in facts:
                quotes = facts["knowledge_quotes"]
                assessment.summary = (
                    f"已按本次采购数量核算 {len(quotes)} 家供应商的知识库报价。"
                    + (
                        f"符合报批条件的正式入围供应商有 {facts['approval_quote_count']} 家。"
                        if knowledge_approval
                        else f"登记报价中符合提交条件的方案有 {eligible_count} 个。"
                    )
                )
                conflicts = facts.get("knowledge_price_conflicts", [])
                if conflicts:
                    assessment.summary += f"另有 {len(conflicts)} 家报价冲突，待确认有效报价。"
                for conflict in conflicts[:5]:
                    amounts = "、".join(
                        f"{amount:,.2f} 元"
                        for amount in sorted(
                            {Decimal(row["unit_price"]) for row in conflict["quotes"]}
                        )
                    )
                    assessment.concerns.append(
                        f"{conflict['supplier']}报价冲突：{amounts}，暂不用于评分和金额核算。"
                    )
                    citations.extend(quote["source_id"] for quote in conflict["quotes"])
                for quote in quotes:
                    days = quote.get("delivery_workdays")
                    delivery = f"{days} 个工作日" if days is not None else "待核对"
                    basis = "知识库报价"
                    score = ""
                    if confirmed := quote.get("price_confirmation"):
                        basis = f"采购员 {confirmed['confirmed_by']} 确认的知识库报价"
                        score = f"，价格项 {quote['price_score']} / 30 分"
                    assessment.findings.append(
                        f"{quote['supplier']}的{basis}：单价 {quote['unit_price']} 元，"
                        f"合计 {quote['total_price']} 元，"
                        f"预算余量 {quote['budget_difference']} 元，"
                        f"交期 {delivery}{score}。"
                    )
                    citations.extend(quote["evidence_ids"])
            else:
                assessment.summary = f"按已登记报价校验，符合提交条件的方案有 {eligible_count} 个。"
            citations.append(QUOTE_CHECK)
            if facts["research_mode"] == "OFFLINE_DEMO":
                assessment.concerns.append("本次为离线演练，演练报价仅用于流程验证。")
        else:
            citations.extend(facts.get("shortlisted_quote_sources", []))
            citations.extend(
                sid
                for quote in facts.get("knowledge_quotes", [])
                if quote["shortlisted"]
                for sid in quote["evidence_ids"]
            )
            eligible = [
                quote for quote in eligible if quote["id"] == assessment.recommended_candidate_id
            ]
        for quote in eligible[:4]:
            days = quote.get("delivery_workdays")
            delivery = f"{days} 个工作日" if days is not None else "待核对"
            assessment.findings.append(
                f"{quote['supplier']}的登记报价：单价 {quote['unit_price']} 元，"
                f"合计 {quote['total_price']} 元，预算余量 {quote['budget_difference']} 元，"
                f"交期 {delivery}。"
            )
            citations.append(quote["source"])
        if agent == "price_agent" and facts["research_mode"] == "ONLINE":
            market = facts.get("market_prices", [])
            if market:
                assessment.findings.append(f"已收录 {len(market)} 条公开网页标价供核对。")
                citations.extend(offer["source_id"] for offer in market if "source_id" in offer)
            else:
                assessment.concerns.append("本次未取得可引用的公开网页标价。")
    elif agent == "risk_agent":
        assessment.summary = (
            f"已核对知识库原文，符合报批条件的正式入围供应商有 {facts['approval_quote_count']} 家。"
            if knowledge_approval
            else f"已核对提交条件，符合的方案有 {eligible_count} 个。"
        )
        risk = facts.get("risk_review", {})
        citations.extend(risk.get("basis", {}).get("evidence_ids", []))
        citations.extend(sid for item in risk.get("items", []) for sid in item["evidence_ids"])

    canonical = list(dict.fromkeys(sid for sid in citations if sid in sources))
    if canonical:
        assessment.evidence_ids = canonical[:40]
