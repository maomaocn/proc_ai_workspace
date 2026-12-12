"""Exercise five local-Ollama agents, live SSE, report export and two-stage approval."""

import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx


async def run(args):
    report = {"api": args.api, "events": [], "approval": []}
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

        # The script creates its own request; it never advances any pre-existing procurement.
        response = await client.post(
            "/api/v1/procurements",
            headers=auth("employee"),
            json={
                "title": f"多 Agent 验收 {time.time_ns()}",
                "category": "笔记本电脑",
                "item_description": "研发办公笔记本",
                "quantity": 10,
                "unit_price_limit": "6000.00",
                "purpose": "研发设备更换",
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
            json={"version": purchase["version"]},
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
            submission["approval_tasks"], ["manager", "approver"], strict=True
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
                    "comment": "核对五阶段分析报告，完成演示审批。",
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
    print("Five real Ollama agents, report snapshot and approval passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8008")
    parser.add_argument("--output", required=True)
    asyncio.run(run(parser.parse_args()))
