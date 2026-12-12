import uuid

import pytest
from sqlalchemy import select, update

from app.agent import workflow_runtime
from app.models.approval import AuditEvent
from app.models.identity import User
from app.models.procurement import PurchaseRequest
from tests import test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.test_m4_api import auth, create_planned_draft, draft_payload, login, submit_draft

context = test_m4_api.context
pytestmark = test_m4_api.pytestmark


async def read(client, token, identifier):
    result = await client.get(f"/api/v1/procurements/{identifier}", headers=auth(token))
    assert result.status_code == 200, result.text
    return result.json()


async def decision(client, token, task_id, action="APPROVE"):
    return await client.post(
        f"/api/v1/approvals/tasks/{task_id}/decision",
        headers=auth(token, uuid.uuid4()),
        json={
            "action": action,
            "comment": "采购需求取消，不再需要" if action == "REJECT" else None,
        },
    )


@pytest.mark.parametrize(
    "status",
    [
        "DRAFT",
        "CLOSED",
        "CANCELLED",
        "VOIDED",
        "SUBMITTED",
        "PENDING_APPROVAL",
        "APPROVED",
        "REJECTED",
        "ORDERED",
        "RECEIVED",
        "VOID_PENDING",
    ],
)
async def test_delete_only_allowed_owner_states_and_retain_audit(context, status):
    client, db = context
    token = await login(client, "employee")
    draft = (
        await client.post("/api/v1/procurements", headers=auth(token), json=draft_payload())
    ).json()
    await db.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(draft["id"]))
        .values(status=status)
    )
    await db.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/procurements/{draft['id']}",
        headers=auth(token),
        json={"version": draft["version"]},
    )
    allowed = status in {"DRAFT", "CLOSED", "CANCELLED", "REJECTED", "VOIDED"}
    assert response.status_code == (200 if allowed else 409), response.text
    row = await db.scalar(
        select(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(draft["id"]))
        .execution_options(include_deleted=True, populate_existing=True)
    )
    assert row.is_delete == allowed
    if allowed:
        assert (
            await client.get(f"/api/v1/procurements/{draft['id']}", headers=auth(token))
        ).status_code == 404
        audit = await db.scalar(
            select(AuditEvent).where(
                AuditEvent.resource_id == row.id, AuditEvent.action == "PROCUREMENT_DELETED"
            )
        )
        assert audit is not None


async def test_batch_delete_is_atomic_with_ownership_and_version_checks(context):
    client, db = context
    employee = await login(client, "employee")
    manager = await login(client, "manager")

    async def create(token):
        return (
            await client.post("/api/v1/procurements", headers=auth(token), json=draft_payload())
        ).json()

    first, second, foreign = await create(employee), await create(employee), await create(manager)

    def item(row, extra=0):
        return {"id": row["id"], "version": row["version"] + extra}

    url = "/api/v1/procurements/batch-delete"
    for invalid, expected in [(item(second, 1), 409), (item(foreign), 403)]:
        response = await client.post(
            url, headers=auth(employee), json={"items": [item(first), invalid]}
        )
        assert response.status_code == expected, response.text
        assert (
            await client.get(f"/api/v1/procurements/{first['id']}", headers=auth(employee))
        ).status_code == 200
    await db.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(second["id"]))
        .values(status="APPROVED")
    )
    await db.commit()
    assert (
        await client.post(url, headers=auth(employee), json={"items": [item(first), item(second)]})
    ).status_code == 409
    await db.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == uuid.UUID(second["id"]))
        .values(status="REJECTED")
    )
    await db.commit()
    result = await client.post(
        url, headers=auth(employee), json={"items": [item(first), item(second)]}
    )
    assert result.status_code == 200, result.text
    assert set(result.json()["deleted_ids"]) == {first["id"], second["id"]}
    assert (
        await client.get(f"/api/v1/procurements/{foreign['id']}", headers=auth(manager))
    ).status_code == 200


async def test_withdraw_edit_and_resubmit_keep_old_tasks_and_reports_frozen(context):
    client, _ = context
    employee, manager = await login(client, "employee"), await login(client, "manager")
    draft = await create_planned_draft(client, employee, quantity=1)
    submitted, _ = await submit_draft(client, employee, draft)
    old_task = submitted["approval_tasks"][0]["id"]
    old_detail = (
        await client.get(f"/api/v1/approvals/tasks/{old_task}", headers=auth(manager))
    ).json()
    base = f"/api/v1/procurements/{draft['id']}"
    cancelled = await client.post(
        base + "/cancel",
        headers=auth(employee, uuid.uuid4()),
        json={"version": submitted["version"]},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["purchase_status"] == "CANCELLED"
    checkpoint = await workflow_runtime.snapshot(submitted["run"]["graph_thread_id"])
    assert checkpoint["values"]["status"] == "CANCELLED" and not checkpoint["next"]
    assert (await decision(client, manager, old_task)).status_code == 409
    reopened = await client.post(
        base + "/reopen", headers=auth(employee), json={"version": cancelled.json()["version"]}
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["candidates"] == [] and reopened.json()["submitted_report"] is None
    assert reopened.json()["approval_tasks"] == []
    assert reopened.json()["previous_approval_tasks"][0]["status"] == "SKIPPED"
    edited = await client.patch(
        base,
        headers=auth(employee),
        json={"version": reopened.json()["version"], "title": "重新报批的新需求"},
    )
    assert edited.status_code == 200, edited.text
    report = await complete_analysis(client, employee, edited.json())
    again = await client.post(
        base + "/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": edited.json()["version"], "report_id": report["id"]},
    )
    assert again.status_code == 200, again.text
    new_task = again.json()["approval_tasks"][0]["id"]
    assert new_task != old_task
    assert (await decision(client, manager, new_task)).status_code == 200
    restored = (
        await client.get(f"/api/v1/approvals/tasks/{old_task}", headers=auth(manager))
    ).json()
    assert restored["historical"] is True
    assert restored["procurement"]["title"] == old_detail["procurement"]["title"]
    assert (
        restored["procurement"]["submitted_report"] == old_detail["procurement"]["submitted_report"]
    )
    assert len(restored["approval_chain"]) == 1 and restored["task"]["status"] == "SKIPPED"
    assert (await decision(client, manager, old_task)).status_code == 409


async def approved_purchase(client):
    employee, manager = await login(client, "employee"), await login(client, "manager")
    draft = await create_planned_draft(client, employee, quantity=1)
    submitted, _ = await submit_draft(client, employee, draft)
    assert (
        await decision(client, manager, submitted["approval_tasks"][0]["id"])
    ).status_code == 200
    return employee, manager, await read(client, employee, draft["id"])


@pytest.mark.parametrize("action", ["APPROVE", "REJECT"])
async def test_void_needs_leader_review_blocks_fulfillment_and_notifies_owner(context, action):
    client, _ = context
    employee, manager, purchase = await approved_purchase(client)
    base = f"/api/v1/procurements/{purchase['id']}"
    key = uuid.uuid4()
    payload = {"version": purchase["version"], "reason": "需求已经取消，申请作废"}
    submitted = await client.post(base + "/void-request", headers=auth(employee, key), json=payload)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["purchase_status"] == "VOID_PENDING"
    task = submitted.json()["approval_tasks"][0]
    assert task["kind"] == "VOID" and task["assignee"]["username"] == "manager"
    assert (
        await client.post(base + "/void-request", headers=auth(employee, key), json=payload)
    ).json() == submitted.json()
    assert (
        await client.post(
            base + "/void-request", headers=auth(employee, uuid.uuid4()), json=payload
        )
    ).status_code == 409
    current = await read(client, employee, purchase["id"])
    procurement = await login(client, "procurement")
    blocked = await client.post(
        base + "/fulfillment-transition",
        headers=auth(procurement, uuid.uuid4()),
        json={"version": current["version"], "target_status": "ORDERED"},
    )
    assert blocked.status_code == 409
    assert (
        await client.request(
            "DELETE", base, headers=auth(employee), json={"version": current["version"]}
        )
    ).status_code == 409
    assert (
        await client.post(
            base + "/reopen", headers=auth(employee), json={"version": current["version"]}
        )
    ).status_code == 409
    finance = await login(client, "approver")
    assert (await decision(client, finance, task["id"])).status_code == 403
    assert (await decision(client, employee, task["id"])).status_code == 403
    detail = await client.get(f"/api/v1/approvals/tasks/{task['id']}", headers=auth(manager))
    assert detail.json()["void_reason"] == payload["reason"]
    decided = await decision(client, manager, task["id"], action)
    assert decided.status_code == 200, decided.text
    expected = "VOIDED" if action == "APPROVE" else "APPROVED"
    assert decided.json()["purchase_status"] == expected
    notices = (await client.get("/api/v1/notifications", headers=auth(employee))).json()["items"]
    result = next(row for row in notices if row["task_id"] == task["id"])
    assert result["title"] == ("采购申请已作废" if action == "APPROVE" else "采购作废申请未通过")
    current = await read(client, employee, purchase["id"])
    if action == "APPROVE":
        assert (
            await client.request(
                "DELETE", base, headers=auth(employee), json={"version": current["version"]}
            )
        ).status_code == 200
    else:
        ordered = await client.post(
            base + "/fulfillment-transition",
            headers=auth(procurement, uuid.uuid4()),
            json={"version": current["version"], "target_status": "ORDERED"},
        )
        assert ordered.status_code == 200, ordered.text
        assert (
            await client.post(
                base + "/void-request",
                headers=auth(employee, uuid.uuid4()),
                json={**payload, "version": ordered.json()["version"]},
            )
        ).status_code == 409


async def test_void_requires_valid_manager_and_meaningful_reason(context):
    client, db = context
    employee, _, purchase = await approved_purchase(client)
    url = f"/api/v1/procurements/{purchase['id']}/void-request"
    assert (
        await client.post(
            url,
            headers=auth(employee, uuid.uuid4()),
            json={"version": purchase["version"], "reason": "    "},
        )
    ).status_code == 400
    await db.execute(
        update(User).where(User.id == uuid.UUID(purchase["requester_id"])).values(manager_id=None)
    )
    await db.commit()
    await db.execute(update(User).where(User.username == "manager").values(is_active=False))
    await db.commit()
    response = await client.post(
        url,
        headers=auth(employee, uuid.uuid4()),
        json={"version": purchase["version"], "reason": "需求已经取消，需要作废"},
    )
    assert response.status_code == 422, response.text
    assert (await read(client, employee, purchase["id"]))["status"] == "APPROVED"


async def test_cancel_retry_replays_failed_workflow_cancellation(context, monkeypatch):
    client, _ = context
    employee = await login(client, "employee")
    draft = await create_planned_draft(client, employee, quantity=1)
    submitted, _ = await submit_draft(client, employee, draft)
    original_resume = workflow_runtime.resume

    async def fail(*_):
        raise RuntimeError("temporary checkpoint failure")

    monkeypatch.setattr(workflow_runtime, "resume", fail)
    url, key = f"/api/v1/procurements/{draft['id']}/cancel", uuid.uuid4()
    response = await client.post(
        url, headers=auth(employee, key), json={"version": submitted["version"]}
    )
    assert response.status_code == 503
    assert (await read(client, employee, draft["id"]))["status"] == "CANCELLED"
    monkeypatch.setattr(workflow_runtime, "resume", original_resume)
    replay = await client.post(
        url, headers=auth(employee, key), json={"version": submitted["version"]}
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert (await workflow_runtime.snapshot(submitted["run"]["graph_thread_id"]))["values"][
        "status"
    ] == "CANCELLED"


@pytest.mark.parametrize("race", ["withdraw_vs_approve", "void_vs_order"])
async def test_lifecycle_races_commit_one_compatible_outcome(race):
    import asyncio

    import httpx
    from sqlalchemy import delete

    from app.db.seed import seed_demo_data
    from app.db.session import SessionFactory
    from app.main import app
    from app.models.analysis import ProcurementAnalysis
    from app.models.approval import AgentRun, ApprovalTask
    from app.models.notification import ApprovalReminder
    from app.models.procurement import ProcurementCopy, PurchaseCandidate

    await seed_demo_data()
    app.dependency_overrides.clear()
    identifier = None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as browser:
        employee = await login(browser, "employee")
        manager = await login(browser, "manager")
        draft = await create_planned_draft(browser, employee, quantity=1)
        identifier = uuid.UUID(draft["id"])
        try:
            submitted, _ = await submit_draft(browser, employee, draft)
            base = f"/api/v1/procurements/{identifier}"
            if race == "withdraw_vs_approve":
                results = await asyncio.gather(
                    browser.post(
                        base + "/cancel",
                        headers=auth(employee, uuid.uuid4()),
                        json={"version": submitted["version"]},
                    ),
                    decision(browser, manager, submitted["approval_tasks"][0]["id"]),
                )
                allowed = {"CANCELLED", "APPROVED"}
            else:
                assert (
                    await decision(browser, manager, submitted["approval_tasks"][0]["id"])
                ).status_code == 200
                current = await read(browser, employee, str(identifier))
                procurement = await login(browser, "procurement")
                results = await asyncio.gather(
                    browser.post(
                        base + "/void-request",
                        headers=auth(employee, uuid.uuid4()),
                        json={"version": current["version"], "reason": "需求取消，申请作废"},
                    ),
                    browser.post(
                        base + "/fulfillment-transition",
                        headers=auth(procurement, uuid.uuid4()),
                        json={"version": current["version"], "target_status": "ORDERED"},
                    ),
                )
                allowed = {"VOID_PENDING", "ORDERED"}
            assert sorted(result.status_code for result in results) == [200, 409], [
                result.text for result in results
            ]
            assert (await read(browser, employee, str(identifier)))["status"] in allowed
        finally:
            async with SessionFactory() as db:
                tasks = list(
                    (
                        await db.scalars(
                            select(ApprovalTask.id).where(ApprovalTask.request_id == identifier)
                        )
                    ).all()
                )
                threads = list(
                    (
                        await db.scalars(
                            select(AgentRun.graph_thread_id).where(
                                AgentRun.request_id == identifier
                            )
                        )
                    ).all()
                )
                await db.execute(
                    delete(ApprovalReminder).where(ApprovalReminder.task_id.in_(tasks))
                )
                await db.execute(
                    delete(ProcurementCopy).where(ProcurementCopy.request_id == identifier)
                )
                await db.execute(delete(ApprovalTask).where(ApprovalTask.request_id == identifier))
                await db.execute(
                    delete(ProcurementAnalysis).where(ProcurementAnalysis.request_id == identifier)
                )
                await db.execute(delete(AgentRun).where(AgentRun.request_id == identifier))
                await db.execute(
                    delete(PurchaseCandidate).where(PurchaseCandidate.request_id == identifier)
                )
                await db.execute(delete(PurchaseRequest).where(PurchaseRequest.id == identifier))
                await db.commit()
            for thread in threads:
                if thread:
                    await workflow_runtime.delete_thread(thread)
