import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select, update

from app.analysis.runtime import AnalysisRuntime, analysis_runtime
from app.analysis.specialists import AnalysisOutputError, run_specialist
from app.db.session import get_session
from app.main import app
from app.models.analysis import ProcurementAnalysis
from app.models.approval import AgentEvent, AgentRun
from app.models.identity import User
from app.models.knowledge import KnowledgeACL, KnowledgeCollection
from app.models.procurement import SupplierQuote
from app.schemas.analysis import AGENTS
from tests import test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.knowledge_helpers import upload_ready_document
from tests.test_m4_api import auth, draft_payload, login

context = test_m4_api.context

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


@pytest.mark.asyncio
async def test_analysis_report_required_five_agents_run_and_approval_receives_frozen_report(
    context,
):
    client, session = context
    employee = await login(client, "employee")
    created = await client.post(
        "/api/v1/procurements", headers=auth(employee), json=draft_payload()
    )
    draft = created.json()
    base = f"/api/v1/procurements/{draft['id']}"
    queued = await client.post(
        base + "/analyses", headers=auth(employee), json={"version": draft["version"]}
    )
    again = await client.post(
        base + "/analyses", headers=auth(employee), json={"version": draft["version"]}
    )
    assert queued.status_code == again.status_code == 202
    assert again.json()["id"] == queued.json()["id"]
    assert (
        await client.patch(
            base, headers=auth(employee), json={"version": draft["version"], "purpose": "其他用途"}
        )
    ).status_code == 409
    report = await complete_analysis(client, employee, draft)
    assert len(report["outputs"]) == 5
    assert report["report"]["provider"] == "MOCK"
    assert report["report"]["facts"]["warnings"]
    assert report["report"]["risk_level"] in {"MEDIUM", "HIGH"}
    run = await session.scalar(select(AgentRun).where(AgentRun.id == uuid.UUID(report["run_id"])))
    assert run.run_type == "ANALYSIS" and run.step_count == 5 and run.tool_call_count == 5
    without_report = await client.post(
        base + "/submit", headers=auth(employee, uuid.uuid4()), json={"version": draft["version"]}
    )
    assert without_report.status_code == 422
    assert without_report.json()["error"]["code"] == "ANALYSIS_REPORT_REQUIRED"
    submitted = await client.post(
        base + "/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["id"]},
    )
    assert submitted.status_code == 200, submitted.text
    manager = await login(client, "manager")
    detail = await client.get(
        f"/api/v1/approvals/tasks/{submitted.json()['approval_tasks'][0]['id']}",
        headers=auth(manager),
    )
    assert detail.status_code == 200
    assert detail.json()["procurement"]["submitted_report"] == report["report"]
    download = await client.get(base + f"/analyses/{report['id']}/report", headers=auth(manager))
    assert download.status_code == 200
    assert report["report"]["sha256"] in download.text
    assert "五阶段分析结论" not in download.text
    assert "## 风险评估明细" in download.text
    task_id = submitted.json()["approval_tasks"][0]["id"]
    approval_download = await client.get(
        f"/api/v1/approvals/tasks/{task_id}/report", headers=auth(manager)
    )
    assert approval_download.status_code == 200 and approval_download.text == download.text


@pytest.mark.asyncio
async def test_report_becomes_stale_after_quote_change_and_cross_user_cannot_read(context):
    client, session = context
    employee = await login(client, "employee")
    created = await client.post(
        "/api/v1/procurements", headers=auth(employee), json=draft_payload()
    )
    draft = created.json()
    base = f"/api/v1/procurements/{draft['id']}"
    report = await complete_analysis(client, employee, draft)
    quote_id = report["report"]["facts"]["candidates"][0]["source"].split(":")[1]
    await session.execute(
        update(SupplierQuote)
        .where(SupplierQuote.id == uuid.UUID(quote_id))
        .values(unit_price="5500.00")
    )
    await session.commit()
    response = await client.post(
        base + "/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["id"]},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ANALYSIS_STALE"
    other = await login(client, "approver")
    assert (await client.get(base + "/analyses/latest", headers=auth(other))).status_code == 403
    assert (
        await client.post(
            base + "/analyses", headers=auth(other), json={"version": draft["version"]}
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_failed_regeneration_cannot_fall_back_to_an_older_report(context, monkeypatch):
    client, _ = context
    employee = await login(client, "employee")
    created = await client.post(
        "/api/v1/procurements", headers=auth(employee), json=draft_payload()
    )
    draft = created.json()
    previous = await complete_analysis(client, employee, draft)
    base = f"/api/v1/procurements/{draft['id']}"
    new = (
        await client.post(
            base + "/analyses", headers=auth(employee), json={"version": draft["version"]}
        )
    ).json()

    async def fail(*_, **__):
        raise RuntimeError("simulated local model failure")

    monkeypatch.setattr("app.analysis.runtime.run_specialist", fail)

    @asynccontextmanager
    async def factory():
        async for session in app.dependency_overrides[get_session]():
            yield session

    await analysis_runtime.process(uuid.UUID(new["id"]), factory=factory, saver=InMemorySaver())
    latest = (await client.get(base + "/analyses/latest", headers=auth(employee))).json()
    assert latest["status"] == "FAILED" and latest["report"] is None
    submitted = await client.post(
        base + "/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": previous["id"]},
    )
    assert submitted.status_code == 422
    assert submitted.json()["error"]["code"] == "ANALYSIS_REPORT_REQUIRED"


@pytest.mark.asyncio
@pytest.mark.parametrize("recovers", [True, False])
async def test_analysis_resumes_saved_stage_and_bounds_automatic_retries(
    context, monkeypatch, recovers
):
    client, session = context
    employee = await login(client, "employee")
    created = await client.post(
        "/api/v1/procurements", headers=auth(employee), json=draft_payload()
    )
    draft = created.json()
    base = f"/api/v1/procurements/{draft['id']}/analyses"
    queued = await client.post(base, headers=auth(employee), json={"version": draft["version"]})
    assert queued.status_code == 202
    identifier = uuid.UUID(queued.json()["id"])
    calls = []
    repair_hints = []

    async def specialist(name, *args, **kwargs):
        calls.append(name)
        if name == AGENTS[-1]:
            repair_hints.append(kwargs["repair_output"])
            failures = calls.count(name)
            if failures == 1:
                raise AnalysisOutputError("simulated invalid model assessment")
            if failures == 2:
                raise httpx.ConnectError("temporarily unavailable")
            if not recovers or failures <= 3:
                raise TimeoutError("simulated model timeout")
        return await run_specialist(name, *args, **kwargs)

    monkeypatch.setattr("app.analysis.runtime.run_specialist", specialist)

    @asynccontextmanager
    async def factory():
        yield session

    async def pickup():
        runtime = AnalysisRuntime()
        try:
            await runtime.process(identifier, factory=factory)
        finally:
            await runtime.close()

    for attempt in range(1, 4):
        await pickup()
        result = (await client.get(base + "/latest", headers=auth(employee))).json()
        assert result["status"] == "PENDING"
        assert result["id"] == str(identifier) and result["report_version"] == 1
        assert result["current_agent"] == AGENTS[-1]
        assert set(result["outputs"]) == set(AGENTS[:-1])
        assert result["live_progress"]["phase"] == "WAITING_RETRY"
        assert result["recovery_attempts"] == attempt and result["max_auto_retries"] == 3
        assert result["retry_at"] and result["finished_at"] is None and result["report"] is None
        if attempt == 1:
            assert result["error_code"] == "ANALYSIS_INVALID_OUTPUT"
            same = await client.post(
                base, headers=auth(employee), json={"version": draft["version"]}
            )
            assert same.json()["id"] == str(identifier)
            row = await session.get(ProcurementAnalysis, identifier)
            row.retry_at = datetime.now(UTC) + timedelta(minutes=1)
            await session.commit()
            await pickup()
            assert calls.count(AGENTS[-1]) == 1
        row = await session.get(ProcurementAnalysis, identifier)
        row.retry_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    await pickup()
    result = (await client.get(base + "/latest", headers=auth(employee))).json()
    assert result["status"] == ("READY" if recovers else "FAILED")
    assert calls == [*AGENTS[:-1], *([AGENTS[-1]] * 4)]
    assert repair_hints == [False, True, False, False]
    assert result["recovery_attempts"] == 3 and result["retry_at"] is None
    assert result["error_code"] == (None if recovers else "ANALYSIS_TIMEOUT")
    assert bool(result["report"]) == recovers
    events = (
        await session.scalars(
            select(AgentEvent)
            .where(
                AgentEvent.run_id == uuid.UUID(result["run_id"]),
                AgentEvent.event_type == "run.retry_scheduled",
            )
            .order_by(AgentEvent.seq)
        )
    ).all()
    assert [event.data_json["retry_attempt"] for event in events] == [1, 2, 3]
    assert [event.data_json["error_code"] for event in events] == [
        "ANALYSIS_INVALID_OUTPUT",
        "ANALYSIS_PROVIDER_UNAVAILABLE",
        "ANALYSIS_TIMEOUT",
    ]


@pytest.mark.asyncio
async def test_assignee_can_review_submitted_snapshot_without_private_library_access(context):
    client, session = context
    admin = await login(client, "admin")
    employee = await login(client, "employee")
    await session.execute(
        update(KnowledgeCollection)
        .where(KnowledgeCollection.name == "企业采购制度")
        .values(name="原验收制度")
    )
    await session.commit()
    created = await client.post(
        "/api/v1/knowledge/collections",
        headers=auth(admin),
        json={"name": "企业采购制度", "visibility": "PRIVATE", "readable_by_roles": []},
    )
    assert created.status_code == 201
    collection_id = uuid.UUID(created.json()["id"])
    employee_id = await session.scalar(select(User.id).where(User.username == "employee"))
    session.add(
        KnowledgeACL(
            collection_id=collection_id,
            principal_type="USER",
            principal_id=str(employee_id),
            permission="READ",
        )
    )
    await session.commit()
    uploaded = await upload_ready_document(
        client,
        auth(admin),
        collection_id,
        (
            "私有制度.md",
            "笔记本电脑采购预算与审批要求：研发采购必须先核验报价，预算超过一万元须财务审批。".encode(),
            "text/markdown",
        ),
    )
    draft = (
        await client.post("/api/v1/procurements", headers=auth(employee), json=draft_payload())
    ).json()
    report = await complete_analysis(client, employee, draft)
    assert str(collection_id) in report["report"]["facts"]["policy_collection_ids"]
    base = f"/api/v1/procurements/{draft['id']}"
    submitted = await client.post(
        base + "/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": report["id"]},
    )
    assert submitted.status_code == 200, submitted.text
    task_id = submitted.json()["approval_tasks"][0]["id"]
    manager = await login(client, "manager")
    task_url = f"/api/v1/approvals/tasks/{task_id}"
    detail = await client.get(task_url, headers=auth(manager))
    assert detail.status_code == 200, detail.text
    assert detail.json()["procurement"]["submitted_report"] == report["report"]
    # The assigned application carries its reviewed report, without granting library/source access.
    assert (
        await client.get(base + f"/analyses/{report['id']}/report", headers=auth(manager))
    ).status_code == 403
    document_url = f"/api/v1/knowledge/documents/{uploaded['id']}"
    assert (await client.get(document_url, headers=auth(manager))).status_code == 403
    assert (await client.get(document_url + "/file", headers=auth(manager))).status_code == 403
    other = await login(client, "approver")
    assert (await client.get(task_url, headers=auth(other))).status_code == 403
    assert (await client.get(task_url + "/report", headers=auth(other))).status_code == 403
    assert (
        await client.post(
            task_url + "/decision", headers=auth(other, uuid.uuid4()), json={"action": "APPROVE"}
        )
    ).status_code == 403
    # Later changes to source permissions or analysis rows cannot rewrite the submitted artifact.
    await session.execute(
        update(KnowledgeACL)
        .where(
            KnowledgeACL.collection_id == collection_id,
            KnowledgeACL.principal_id == str(employee_id),
        )
        .values(is_delete=True)
    )
    await session.execute(
        update(ProcurementAnalysis)
        .where(
            ProcurementAnalysis.id == uuid.UUID(report["id"]),
        )
        .values(report={**report["report"], "summary": "UNSUBMITTED_PRIVATE_ANALYSIS_CHANGE"})
    )
    await session.commit()
    download = await client.get(task_url + "/report", headers=auth(manager))
    assert download.status_code == 200, download.text
    assert download.headers["cache-control"] == "no-store"
    assert report["report"]["sha256"] in download.text
    assert "UNSUBMITTED_PRIVATE_ANALYSIS_CHANGE" not in download.text
    assert (await client.get(task_url, headers=auth(manager))).json()["procurement"][
        "submitted_report"
    ] == report["report"]
    decision = await client.post(
        task_url + "/decision",
        headers=auth(manager, uuid.uuid4()),
        json={"action": "APPROVE"},
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["purchase_status"] == "PENDING_APPROVAL"
    assert (await client.get(task_url + "/report", headers=auth(manager))).status_code == 200
    finance_task = submitted.json()["approval_tasks"][1]["id"]
    finance_url = f"/api/v1/approvals/tasks/{finance_task}"
    assert (await client.get(finance_url + "/report", headers=auth(other))).status_code == 200
    approved = await client.post(
        finance_url + "/decision", headers=auth(other, uuid.uuid4()), json={"action": "APPROVE"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["purchase_status"] == "APPROVED"
