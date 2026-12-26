"""Verify public website prices, five local Ollama agents, SSE and frozen approval evidence.

Creates its own test catalog, supplier and request; does not change earlier requests.
No external purchase is placed.
"""

import argparse
import asyncio
import json
import time
import uuid
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.web_research.service import validate_public_quote
from app.web_research.http import PublicFetcher
from app.web_research.extract import parse_page


async def run(args):
    url = "https://www.apple.com.cn/shop/product/mkfp4ch/a"
    async with PublicFetcher() as fetcher:
        final_url, html = await fetcher.page(url)
    offers = parse_page(html, final_url, datetime.now(UTC).isoformat())["offers"]
    offer = next(
        o for o in offers if o["sku"] == "MKFP4CH/A" and o["currency"] == "CNY"
    )
    price = Decimal(offer["unit_price"])
    await validate_public_quote(url, price)
    report = {"api": args.api, "events": [], "approval": [], "public_offer": offer}
    print(
        json.dumps({"price": str(price), "sku": offer["sku"], "source_url": url}),
        flush=True,
    )
    async with httpx.AsyncClient(
        base_url=args.api, timeout=1000, trust_env=False
    ) as client:
        tokens = {}
        for name in ("admin", "employee", "manager", "approver"):
            response = await client.post(
                "/api/v1/auth/login",
                json={"username": name, "password": "DemoPass123!"},
            )
            response.raise_for_status()
            tokens[name] = response.json()["access_token"]

        def auth(name, write=False):
            headers = {"Authorization": "Bearer " + tokens[name]}
            if write:
                headers["Idempotency-Key"] = str(uuid.uuid4())
            return headers

        supplier_name = f"Apple中国官网·联网验收{time.time_ns()}"
        response = await client.post(
            "/api/v1/suppliers",
            headers=auth("admin"),
            json={"name": supplier_name, "demo_data": False},
        )
        response.raise_for_status()
        supplier = response.json()
        response = await client.post(
            "/api/v1/inventory/items",
            headers=auth("admin"),
            json={
                "sku": f"LIVE-{time.time_ns()}",
                "category": "电源适配器",
                "model": "Apple 70W电源适配器 MKFP4CH/A",
                "available_qty": 20,
                "reference_price": str(price),
            },
        )
        response.raise_for_status()
        item = response.json()
        response = await client.post(
            "/api/v1/supplier-quotes",
            headers=auth("admin"),
            json={
                "supplier_id": supplier["id"],
                "inventory_item_id": item["id"],
                "unit_price": str(price),
                "quoted_at": datetime.now(UTC).isoformat(),
                "source_type": "WEB_PUBLIC",
                "source_url": url,
                "specification": "Apple 70W电源适配器 MKFP4CH/A",
                "terms": "官网公开零售人民币单价；批量供应、含税运及交付须另行核实；仅本地流程验收，不下单。",
                "confirmed": True,
            },
        )
        response.raise_for_status()
        quote = response.json()
        assert quote["source_type"] == "WEB_PUBLIC"
        assert Decimal(quote["unit_price"]) == price
        report["quote_id"] = quote["id"]
        # Only this newly created test request is submitted and approved.
        response = await client.post(
            "/api/v1/procurements",
            headers=auth("employee"),
            json={
                "title": f"真实网页五Agent验收 {time.time_ns()}",
                "category": "电源适配器",
                "item_description": "Apple 70W电源适配器 MKFP4CH/A",
                "quantity": 2,
                "unit_price_limit": str(price + 50),
                "purpose": "内部联网流程验收，不进行真实采购",
                "priority": "NORMAL",
            },
        )
        response.raise_for_status()
        purchase = response.json()
        report["request_id"] = purchase["id"]
        base = f"/api/v1/procurements/{purchase['id']}"
        started = time.perf_counter()
        response = await client.post(
            base + "/analyses",
            headers=auth("employee"),
            json={
                "version": purchase["version"],
                "market_query": "Apple 70W电源适配器 MKFP4CH/A 价格",
                "market_urls": [url],
                "supplier_names": ["苹果电脑贸易（上海）有限公司"],
            },
        )
        response.raise_for_status()
        report["enqueue_s"] = round(time.perf_counter() - started, 4)
        report["analysis_id"] = response.json()["id"]
        while True:
            terminal = False
            async with client.stream(
                "GET", base + "/analyses/events", headers=auth("employee")
            ) as stream:
                stream.raise_for_status()
                assert "text/event-stream" in stream.headers["content-type"]
                async for line in stream.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    value = json.loads(line[6:])
                    assert value and "status" in value, value
                    event = {
                        "arrival_s": round(time.perf_counter() - started, 4),
                        "status": value["status"],
                        "agent": value["current_agent"],
                        "completed": len(value["outputs"]),
                    }
                    if (
                        not report["events"]
                        or event["completed"] != report["events"][-1]["completed"]
                        or event["agent"] != report["events"][-1]["agent"]
                        or event["status"] != report["events"][-1]["status"]
                    ):
                        report["events"].append(event)
                        print(json.dumps(event), flush=True)
                    if value["status"] == "FAILED":
                        raise RuntimeError(
                            f"Analysis failed at {value['current_agent']}: {value['error_code']}"
                        )
                    if value["status"] == "READY":
                        terminal = True
                        analysis = value
            if terminal:
                break
        assert len(analysis["outputs"]) == 5
        assert analysis["report"]["provider"] == "OLLAMA"
        facts = analysis["report"]["facts"]
        assert facts["research_mode"] == "ONLINE"
        assert all(c["source_type"] != "DEMO" for c in facts["candidates"])
        candidate = next(
            c for c in facts["candidates"] if c["source"] == f"quote:{quote['id']}"
        )
        assert candidate["eligible"] and Decimal(candidate["total_price"]) == price * 2
        assert any(
            Decimal(o["unit_price"]) == price and o["sku"] == "MKFP4CH/A"
            for o in facts["market_prices"]
        )
        assert any(s.get("url") == url for s in facts["sources"].values())
        report["market_prices"] = facts["market_prices"]
        report["research_status"] = {
            k: v["status"] for k, v in facts["online_research"].items()
        }
        report["model"] = analysis["report"]["model"]
        report["report_sha256"] = analysis["report"]["sha256"]
        report["risk_level"] = analysis["report"]["risk_level"]
        response = await client.get(
            f"/api/v1/agent-runs/{analysis['run_id']}", headers=auth("employee")
        )
        response.raise_for_status()
        trace = response.json()
        assert trace["step_count"] == 5 and trace["tool_call_count"] >= 5
        report["steps"] = [
            {k: step[k] for k in ("node_name", "status", "duration_ms")}
            for step in trace["steps"]
        ]
        report["tool_call_count"] = trace["tool_call_count"]
        response = await client.get(
            base + f"/analyses/{analysis['id']}/report", headers=auth("employee")
        )
        response.raise_for_status()
        assert analysis["report"]["sha256"] in response.text
        report["export_verified"] = True
        response = await client.post(
            base + "/submit",
            headers=auth("employee", True),
            json={"version": purchase["version"], "report_id": analysis["id"]},
        )
        response.raise_for_status()
        submission = response.json()
        for task, name in zip(
            submission["approval_tasks"],
            ["manager"] * len(submission["approval_tasks"]),
            strict=True,
        ):
            response = await client.get(
                f"/api/v1/approvals/tasks/{task['id']}", headers=auth(name)
            )
            response.raise_for_status()
            assert (
                response.json()["procurement"]["submitted_report"] == analysis["report"]
            )
            response = await client.post(
                f"/api/v1/approvals/tasks/{task['id']}/decision",
                headers=auth(name, True),
                json={
                    "action": "APPROVE",
                    "comment": "已核对官网报价与五阶段报告；本地验收，不进行真实采购。",
                },
            )
            response.raise_for_status()
            report["approval"].append(
                {"stage": task["stage"], "status": response.json()["purchase_status"]}
            )
        assert report["approval"][-1]["status"] == "APPROVED"
        report["total_s"] = round(time.perf_counter() - started, 4)
    Path(args.output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        "Public website prices, five local Ollama agents and frozen approval passed",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8008")
    parser.add_argument("--output", required=True)
    asyncio.run(run(parser.parse_args()))
