"""Exact leader routing, isolated department rules and transactional procurement receipts."""

import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.approval import ApprovalRule, AuditEvent
from app.models.identity import Department, User
from app.models.procurement import ProcurementCopy, PurchaseRequest
from tests import test_m4_api
from tests.test_access_management import catalogs, member, new_user
from tests.test_account_security import login
from tests.test_group_permissions import direct_group

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def configure(context):
    client, db = context
    owner = await db.scalar(select(User).where(User.username == "employee"))
    manager = await db.scalar(select(User).where(User.username == "manager"))
    finance = await db.scalar(select(User).where(User.username == "approver"))
    dept = Department(name="演示专属" + uuid.uuid4().hex[:8])
    db.add(dept)
    await db.flush()
    owner.department_id = dept.id
    owner.manager_id = manager.id
    for stage, actor in [(1, manager), (2, finance)]:
        db.add(
            ApprovalRule(
                department_id=dept.id,
                assignee_id=actor.id,
                min_amount=Decimal("0"),
                stage=stage,
                approver_role="APPROVER",
            )
        )
    await db.commit()
    return owner, manager, finance


@pytest.mark.asyncio
async def test_full_approval_copies_only_after_finance_and_read_is_idempotent(context):
    client, db = context
    await configure(context)
    employee = await test_m4_api.login(client, "employee")
    draft = await test_m4_api.create_planned_draft(client, employee)
    preview = (
        await client.get(
            f"/api/v1/procurements/{draft['id']}/approval-preview",
            headers=test_m4_api.auth(employee),
        )
    ).json()
    assert [row["assignee_username"] for row in preview["stages"]] == ["manager", "approver"]
    submitted, _ = await test_m4_api.submit_draft(client, employee, draft)
    tasks = submitted["approval_tasks"]
    count = (
        select(func.count())
        .select_from(ProcurementCopy)
        .where(ProcurementCopy.request_id == uuid.UUID(draft["id"]))
    )
    assert await db.scalar(count) == 0
    manager = await login(client, "manager")
    response = await client.post(
        f"/api/v1/approvals/tasks/{tasks[0]['id']}/decision",
        headers={**manager, "Idempotency-Key": str(uuid.uuid4())},
        json={"action": "APPROVE", "comment": "直属领导核对用途通过"},
    )
    assert response.status_code == 200, response.text
    assert await db.scalar(count) == 0
    finance = await login(client, "approver")
    key = str(uuid.uuid4())
    endpoint = f"/api/v1/approvals/tasks/{tasks[1]['id']}/decision"
    body = {"action": "APPROVE", "comment": "财务核对预算通过"}
    response = await client.post(endpoint, headers={**finance, "Idempotency-Key": key}, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["purchase_status"] == "APPROVED"
    assert await db.scalar(count) == 1
    assert (
        await client.post(endpoint, headers={**finance, "Idempotency-Key": key}, json=body)
    ).status_code == 200
    assert await db.scalar(count) == 1
    buyer = await login(client, "procurement")
    inbox = (await client.get("/api/v1/procurement-copies", headers=buyer)).json()
    copy = next(row for row in inbox["items"] if row["request_id"] == draft["id"])
    assert copy["read_at"] is None
    assert (
        await client.post("/api/v1/procurement-copies/" + copy["id"] + "/read", headers=manager)
    ).status_code == 403
    read = await client.post("/api/v1/procurement-copies/" + copy["id"] + "/read", headers=buyer)
    assert read.status_code == 200, read.text
    repeated = await client.post(
        "/api/v1/procurement-copies/" + copy["id"] + "/read", headers=buyer
    )
    assert repeated.json()["read_at"] == read.json()["read_at"]
    assert (
        await db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.resource_id == uuid.UUID(draft["id"]),
                AuditEvent.action == "PROCUREMENT_COPY_READ",
            )
        )
        == 1
    )


@pytest.mark.asyncio
async def test_disabled_designated_leader_never_falls_back_to_some_other_approver(context):
    client, db = context
    owner, manager, _ = await configure(context)
    manager.is_active = False
    await db.commit()
    token = await test_m4_api.login(client, "employee")
    draft = await test_m4_api.create_planned_draft(client, token)
    response = await client.get(
        f"/api/v1/procurements/{draft['id']}/approval-preview", headers=test_m4_api.auth(token)
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "APPROVER_CONFIGURATION_MISSING"
    assert str(owner.id) != str(manager.id)


@pytest.mark.asyncio
async def test_copy_only_reader_can_read_only_actual_receipts_and_cannot_fulfill(context):
    client, db = context
    root = await login(client, "superadmin")
    p, _ = await catalogs(client, root)
    reader = await new_user(client, root)
    group = await direct_group(client, root, [p["procurement:use"], p["procurement:copy:view"]])
    await member(client, root, group, reader)
    user = await login(client, reader["username"], password="TestOnlyPassword123!")
    employee = await test_m4_api.login(client, "employee")
    draft = await test_m4_api.create_planned_draft(client, employee)
    purchase = await db.get(PurchaseRequest, uuid.UUID(draft["id"]))
    purchase.status = "APPROVED"
    db.add(ProcurementCopy(request_id=purchase.id, recipient_id=uuid.UUID(reader["id"])))
    await db.commit()
    assert (
        await client.get("/api/v1/procurements/" + draft["id"], headers=user)
    ).status_code == 200
    other = await test_m4_api.create_planned_draft(client, employee)
    assert (
        await client.get("/api/v1/procurements/" + other["id"], headers=user)
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/procurements/" + draft["id"] + "/fulfillment-transition",
            headers={**user, "Idempotency-Key": str(uuid.uuid4())},
            json={"target_status": "ORDERED", "version": 0},
        )
    ).status_code == 403
