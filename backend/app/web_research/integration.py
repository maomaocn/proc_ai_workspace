import asyncio
import uuid

from app.core.config import settings
from app.db.soft_delete import get_live
from app.models.analysis import ProcurementAnalysis
from app.models.approval import AgentRun
from app.web_research.service import research


async def enrich_stage(analysis_id, agent, factory):
    if agent not in {"supplier_agent", "price_agent"}:
        return
    from app.analysis.service import active_actor, append_event, require_report_acl

    async with factory() as session:
        analysis = await get_live(session, ProcurementAnalysis, uuid.UUID(analysis_id))
        options = dict(analysis.research_options)
        if not options.get("enabled", settings.web_research_enabled):
            return
        snapshot = dict(analysis.snapshot)
        if agent in snapshot.get("online_research", {}):
            return
        analysis.live_progress = {
            "agent": agent,
            "phase": "SEARCHING_SUPPLIER" if agent == "supplier_agent" else "FETCHING_MARKET",
            "preview": "",
            "received_chars": 0,
        }
        run = await get_live(session, AgentRun, analysis.run_id)
        actor = await active_actor(session, run.user_id)
        await require_report_acl(session, actor, {"facts": snapshot})
        await append_event(
            session,
            run,
            "tool.started",
            {
                "node": agent,
                "tool_name": "web.supplier_search"
                if agent == "supplier_agent"
                else "web.market_prices",
            },
        )
        await session.commit()
    # All external I/O happens after releasing database transactions/connections.
    collected = {"results": [], "sources": {}, "offers": [], "status": "UNAVAILABLE"}
    try:
        async with asyncio.timeout(settings.web_research_stage_timeout_seconds):
            if agent == "supplier_agent":
                names = list(
                    dict.fromkeys(
                        [
                            *options.get("supplier_names", []),
                            *[
                                s["name"]
                                for s in snapshot["suppliers"]
                                if not s.get("demo_data", True)
                            ],
                        ]
                    )
                )[:3]
                if not names:
                    collected["status"] = "NO_REAL_SUPPLIER_SPECIFIED"
                for name in names:
                    result = await research(
                        f'"{name}" 工商 资质 处罚 司法', scope="supplier", company_name=name
                    )
                    result["company_name"] = name
                    collected["results"].append(result)
                    collected["sources"].update(result["sources"])
            else:
                query = options.get("market_query") or (
                    f"{snapshot['requirement']['category']} "
                    f"{snapshot['requirement']['item_description']} 价格 报价"
                )
                result = await research(
                    query[:200], scope="market", urls=options.get("market_urls", [])
                )
                collected["results"].append(result)
                collected["sources"].update(result["sources"])
                collected["offers"] = result["offers"]
            if collected["sources"]:
                collected["status"] = "EVIDENCE_COLLECTED"
    except TimeoutError:
        collected["status"] = "TIMEOUT"
    async with factory() as session:
        analysis = await get_live(session, ProcurementAnalysis, uuid.UUID(analysis_id))
        run = await get_live(session, AgentRun, analysis.run_id)
        actor = await active_actor(session, run.user_id)
        await require_report_acl(session, actor, {"facts": analysis.snapshot})
        snapshot = dict(analysis.snapshot)
        snapshot["online_research"] = {**snapshot.get("online_research", {}), agent: collected}
        snapshot["sources"] = {**snapshot["sources"], **collected["sources"]}
        warnings = list(snapshot["warnings"])
        if agent == "supplier_agent":
            warnings.append(
                "联网结果是公开资料线索，名称匹配不等于统一社会信用代码核验；未检索到诉讼或处罚不代表不存在风险。"
            )
            if collected["status"] == "NO_REAL_SUPPLIER_SPECIFIED":
                warnings.append("未指定真实供应商全称，示例供应商未用于真实背景调查。")
        else:
            snapshot["market_prices"] = collected["offers"]
            if not collected["offers"]:
                warnings.append(
                    "未获取可核实商品归属及币种的网页标价；搜索摘要和网页零散价格文本没有作为报价。"
                )
            warnings.append(
                "市场标价按抓取时点记录，配置、促销门槛、税运与可供数量需核对；不同币种不自动换算。"
            )
        snapshot["warnings"] = list(dict.fromkeys(warnings))
        analysis.snapshot = snapshot
        analysis.live_progress = {
            "agent": agent,
            "phase": "GENERATING",
            "preview": "",
            "received_chars": 0,
        }
        run.tool_call_count += 1
        await append_event(
            session,
            run,
            "tool.completed",
            {
                "node": agent,
                "tool_name": "web.supplier_search"
                if agent == "supplier_agent"
                else "web.market_prices",
                "status": collected["status"],
            },
        )
        await session.commit()
