import hashlib
from copy import deepcopy

from app.analysis.evidence import digest, report_markdown, stage_evidence
from app.analysis.report_claims import apply_evidence_findings, original_supplier_value
from app.analysis.risk_review import POLICY_CHECK, QUOTE_CHECK, build_risk_review
from app.schemas.analysis import AGENTS, AgentAssessment


def report_fixture():
    return {
        "report_version": 2,
        "source_version": 0,
        "provider": "MOCK",
        "model": "mock",
        "generated_at": "2026-11-24T00:00:00Z",
        "sha256": "original-signature",
        "facts": {
            "research_mode": "ONLINE",
            "candidates": [],
            "market_prices": [],
            "requirement": {"purpose": "公司扩建"},
            "sources": {},
            "warnings": [],
            "blockers": ["没有可提交报价"],
        },
        "agents": {
            name: {"summary": "已分析", "findings": [], "concerns": [], "evidence_ids": []}
            for name in reversed(AGENTS)
        },
    }


def test_online_report_explains_empty_quotes_and_blockers_before_requirements():
    report = report_fixture()
    before = digest(report)
    markdown = report_markdown(report)
    assert "真实报价模式（ONLINE）" in markdown
    assert "已登记候选：0 个；符合提交条件：0 个" in markdown
    assert markdown.index("暂不可提交审批") < markdown.index("## 采购需求")
    assert "上传文档不会自动创建库存和供应商报价" in markdown
    assert "暂无已登记报价" in markdown
    assert "|可提交|\n|---|" in markdown
    assert digest(report) == before
    assert "original-signature" in markdown
    assert "| 采购用途 | 公司扩建 |" in markdown


def test_report_exports_confirmed_requirements_as_chinese_table_rows():
    report = report_fixture()
    report["facts"]["requirement"] = {
        "priority": "NORMAL",
        "total_budget": "50000.00",
        "unit_price_limit": "5000.00",
        "notes": "财务 | 行政\r\n<待确认>",
        "purpose": "采购申请",
        "quantity": 10,
        "max_delivery_workdays": 5,
        "title": "打印机采购",
        "category": "打印机",
        "item_description": "双面打印",
    }
    original = deepcopy(report)
    markdown = report_markdown(report)

    start = markdown.index("## 采购需求")
    end = markdown.index("## 已登记报价比较")
    assert markdown[start:end].splitlines()[:14] == [
        "## 采购需求",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
        "| 申请标题 | 打印机采购 |",
        "| 采购品类 | 打印机 |",
        "| 商品描述 | 双面打印 |",
        "| 采购数量 | 10 |",
        "| 单价上限 | ¥5,000.00 |",
        "| 总预算 | ¥50,000.00 |",
        "| 最晚交货（工作日） | 5 |",
        "| 采购用途 | 采购申请 |",
        "| 优先级 | 普通 |",
        "| 备注 | 财务 \\| 行政 &lt;待确认&gt; |",
    ]
    assert report == original


def test_download_omits_agent_conclusions_but_keeps_risk_evidence_links():
    report = report_fixture()
    source_id = "policy:a"
    report["facts"]["sources"][source_id] = {
        "kind": "KNOWLEDGE_CITATION",
        "filename": "制度|附件.md",
        "document_id": "doc-1",
        "chunk_id": "chunk-1",
        "page_number": 3,
        "excerpt_start": 0,
        "excerpt_end": 14,
        "snippet": "审批要求逐条核对。\n报告附原文。",
    }
    report["facts"]["sources"]["agent-only"] = {
        "filename": "仅供阶段分析.md",
        "document_id": "doc-agent",
    }
    report["agents"]["requirements_agent"].update(
        summary="需求阶段内部结论",
        findings=["需求阶段专用发现"],
        concerns=["需求阶段专用问题"],
        evidence_ids=["agent-only"],
    )
    report["risk_review"] = {
        "level": "HIGH",
        "basis": {"detail": "预算依据待确认", "evidence_ids": [source_id]},
        "items": [],
    }
    original = deepcopy(report)
    result = report_markdown(report, app_origin="http://localhost:5173")
    anchor = "evidence-" + hashlib.sha256(source_id.encode()).hexdigest()[:16]

    for omitted in (
        "五阶段分析结论",
        "需求阶段内部结论",
        "需求阶段专用发现",
        "需求阶段专用问题",
        "仅供阶段分析.md",
    ):
        assert omitted not in result
    assert "| 风险事项 | 风险等级 | 判定依据 | 原文引用 |" in result
    assert f"[制度\\|附件.md · 第 3 页](#{anchor})" in result
    assert "| 综合风险评级 | 高 | 预算依据待确认 |" in result
    assert f'<a id="{anchor}"></a>' in result
    assert "> 审批要求逐条核对。\n> 报告附原文。" in result
    assert (
        "[查看原始片段](<http://localhost:5173/knowledge/documents/doc-1"
        "?chunk=chunk-1&page=3&excerptStart=0&excerptEnd=14>)"
    ) in result
    assert report == original


def test_demo_report_never_presents_fixture_quotes_as_real_market_prices():
    report = deepcopy(report_fixture())
    report["facts"].update(research_mode="OFFLINE_DEMO", blockers=[])
    markdown = report_markdown(report)
    assert "流程演练模式（OFFLINE_DEMO）" in markdown
    assert "不代表真实市场报价；仅用于模拟流程" in markdown
    assert "真实报价模式（ONLINE）" not in markdown
    assert "公开网页市场标价" not in markdown


def test_original_stock_displays_the_unit_supported_by_the_source():
    supplier = {"document_facts": {"stock": {"value": "42", "excerpt": "可供数量: 42台"}}}
    assert original_supplier_value(supplier, "stock") == "42 台"

    stock = supplier["document_facts"]["stock"]
    stock["excerpt"] = "| 供应商甲 | 42 | 5个工作日 |"
    assert original_supplier_value(supplier, "stock") == "42"

    stock["unit"] = "件"
    assert original_supplier_value(supplier, "stock") == "42 件"


def test_price_context_preserves_quote_and_market_evidence_without_supplier_dossiers():
    snapshot = report_fixture()["facts"]
    offer = {
        "source_id": "web:market:price1",
        "currency": "CNY",
        "model": "A4",
        "price_type": "EXACT",
        "observed_at": "2026-12-08T01:00:00Z",
    }
    snapshot.update(
        risk_floor="MEDIUM",
        candidates=[{"source": "quote:1", "unit_price": "3200.00", "quote_evidence": {}}],
        suppliers=[{"name": "供应商", "background": {"registration": "供应商资料"}}],
        supplier_review={"ranking": []},
        market_prices=[offer],
        sources={
            "request:1": {"kind": "CONFIRMED_REQUIREMENT"},
            "quote:1": {"kind": "MANUAL_CONFIRMED"},
            "supplier:1": {"kind": "LOCAL_SUPPLIER_DOSSIER"},
            "web:market:price1": {"kind": "WEB_MARKET_PAGE", "url": "https://example.com/price"},
            "web:supplier:company1": {"kind": "WEB_SUPPLIER_PAGE"},
        },
    )
    before = digest(snapshot)

    context = stage_evidence("price_agent", snapshot, {})

    assert "supplier_review" not in context["facts"]
    assert "suppliers" not in context["facts"]
    assert context["facts"]["market_prices"] == [offer]
    assert context["facts"]["candidates"][0]["unit_price"] == "3200.00"
    assert set(context["sources"]) == {"request:1", "quote:1", "web:market:price1"}
    assert context["sources"]["web:market:price1"]["url"] == "https://example.com/price"
    assert digest(snapshot) == before


def test_risk_review_prioritizes_shortlist_and_every_reference_has_evidence():
    report = report_fixture()
    facts = report["facts"]
    facts.update(
        research_mode="OFFLINE_DEMO",
        policy={"hits": [], "has_sufficient_evidence": False},
        risk_floor="MEDIUM",
        blockers=[],
        warnings=["旧版通用提醒"],
        suppliers=[],
        sources={"request:1": {"kind": "CONFIRMED_REQUIREMENT"}},
    )
    ranking = []
    for index in (4, 1, 2, 3):
        supplier, quote = f"supplier:{index}", f"quote:{index}"
        shortlisted = index <= 3
        facts["sources"].update(
            {
                supplier: {"kind": "LOCAL_SUPPLIER_DOSSIER", "supplier_name": f"公司{index}"},
                quote: {"kind": "DEMO_QUOTE", "supplier_name": f"公司{index}"},
            }
        )
        facts["suppliers"].append(
            {
                "id": str(index),
                "name": f"公司{index}",
                "missing_fields": ["registration"],
                "verification": "PENDING_VERIFICATION",
                "stale": False,
                "source": supplier,
            }
        )
        facts["candidates"].append(
            {
                "id": str(index),
                "eligible": shortlisted,
                "supplier": f"公司{index}",
                "source": quote,
                "unit_price": "2500.00",
                "total_price": "5000.00",
                "budget_difference": "2000.00",
                "delivery_workdays": 4,
            }
        )
        ranking.append(
            {
                "name": f"公司{index}",
                "shortlisted": shortlisted,
                "linked_supplier_id": str(index),
                "candidate_ids": [str(index)],
                "evidence_ids": [supplier, quote],
                "rank": index,
                "total_score": "100.00",
                "criteria": [{"score": score} for score in ("30", "25", "20", "15", "10")],
                "comparison_status": "符合记载条件",
                "selection_reason": "测试来源对应",
                "reasons": [],
            }
        )
    facts["supplier_review"] = {
        "ranking": ranking,
        "document_count": 1,
        "chunk_count": 4,
        "supplier_count": 4,
        "shortlisted_count": 3,
        "rules": "评分依据",
        "note": "排序结果",
    }
    risks = facts["risk_review"] = report["risk_review"] = build_risk_review(facts)
    assert risks["level"] == "MEDIUM"
    assert [item["title"] for item in risks["items"]] == [
        f"公司{i} · 背景待核验" for i in (1, 2, 3)
    ]
    assert all("缺少工商登记" in item["detail"] for item in risks["items"])
    assert {QUOTE_CHECK, POLICY_CHECK, "supplier:1", "quote:1"} <= set(
        risks["basis"]["evidence_ids"]
    )
    assert [item["evidence_ids"] for item in risks["items"]] == [
        [f"supplier:{i}", f"quote:{i}"] for i in (1, 2, 3)
    ]

    for name in AGENTS:
        context = stage_evidence(name, facts, {})
        assessment = AgentAssessment(
            summary="旧结论",
            findings=[],
            concerns=["旧版通用提醒"],
            evidence_ids=["request:1"],
            risk_level="LOW",
            recommended_candidate_id="1",
        )
        apply_evidence_findings(name, assessment, context)
        report["agents"][name] = assessment.model_dump()
        assert assessment.risk_level == "MEDIUM"
        assert "旧版通用提醒" not in assessment.concerns
    assert report["agents"]["report_agent"]["evidence_ids"] == [
        "request:1",
        "quote:1",
        "quote:2",
        "quote:3",
    ]
    concerns = [entry for agent in report["agents"].values() for entry in agent["concerns"]]
    assert len(concerns) == len(set(concerns))
    markdown = report_markdown(report)
    assert "| 综合风险评级 | 中 |" in markdown
    assert "| 风险事项 | 风险等级 | 判定依据 | 原文引用 |" in markdown
    assert "公司1 · 背景待核验" in markdown and "公司4 · 背景待核验" not in markdown
    assert "[公司2 · 登记报价](#evidence-" in markdown

    facts["blockers"] = ["暂无满足交期要求的有效报价"]
    high = build_risk_review(facts)
    assert high["level"] == "HIGH"
    assert high["basis"]["evidence_ids"] == [QUOTE_CHECK]
    assert high["items"][-1]["evidence_ids"] == [QUOTE_CHECK]
