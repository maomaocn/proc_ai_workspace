import uuid

import pytest
from sqlalchemy import func, select

from app.models.identity import User
from app.models.notification import ApprovalReminder
from tests import test_m4_api
from tests.test_m4_api import auth, create_planned_draft, login, submit_draft

context = test_m4_api.context
pytestmark = test_m4_api.pytestmark


async def inbox(client, token, unread=False):
    response = await client.get(
        f"/api/v1/notifications?unread_only={str(unread).lower()}", headers=auth(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


async def decide(client, token, task, action="APPROVE", comment=None, key=None):
    return await client.post(
        f"/api/v1/approvals/tasks/{task['id']}/decision",
        headers=auth(token, key or uuid.uuid4()),
        json={"action": action, "comment": comment},
    )


@pytest.mark.asyncio
async def test_workflow_notifications_follow_stages_are_private_and_idempotent(context):
    client, session = context
    for username, nickname in [("manager", "李主管"), ("approver", "王会计")]:
        user = await session.scalar(select(User).where(User.username == username))
        user.nickname = nickname
    await session.flush()
    employee = await login(client, "employee")
    manager = await login(client, "manager")
    finance = await login(client, "approver")
    procurement = await login(client, "procurement")
    draft = await create_planned_draft(client, employee)
    submitted, submit_key = await submit_draft(client, employee, draft)
    first, second = submitted["approval_tasks"]
    assert (await submit_draft(client, employee, draft, key=submit_key))[0] == submitted
    first_inbox = await inbox(client, manager, unread=True)
    assert first_inbox["total"] == 1
    first_notice = first_inbox["items"][0]
    assert first_notice["kind"] == "APPROVAL_PENDING"
    assert first_notice["task_id"] == first["id"]
    assert "第 1 级" in first_notice["title"]
    assert draft["title"] in first_notice["content"] and draft["id"] in first_notice["content"]
    assert "employee" in first_notice["content"]
    assert (await inbox(client, finance))["total"] == 0
    assert (await inbox(client, procurement))["total"] == 0
    assert (await inbox(client, employee))["total"] == 0
    key = uuid.uuid4()
    approved = await decide(client, manager, first, comment="用途预算已核对", key=key)
    assert approved.status_code == 200, approved.text
    notices = await inbox(client, employee, unread=True)
    assert notices["total"] == 1
    notice = notices["items"][0]
    assert notice["kind"] == "APPROVAL_RESULT"
    assert notice["request_id"] == draft["id"]
    assert notice["task_id"] == first["id"]
    assert notice["read_at"] is None
    assert "第 1 级审批已通过" in notice["title"]
    assert draft["title"] in notice["content"] and draft["id"] in notice["content"]
    assert "李主管（manager）" in notice["content"]
    assert "第 2 级审批（approver）" in notice["content"]
    assert "尚未全部通过" in notice["content"]
    assert "用途预算已核对" in notice["content"]
    assert (await inbox(client, manager))["items"] == [first_notice]
    finance_inbox = await inbox(client, finance, unread=True)
    assert finance_inbox["total"] == 1
    finance_notice = finance_inbox["items"][0]
    assert finance_notice["kind"] == "APPROVAL_PENDING"
    assert finance_notice["task_id"] == second["id"]
    assert "第 2 级" in finance_notice["title"]
    assert draft["title"] in finance_notice["content"]
    assert "李主管（manager）" in finance_notice["content"]
    assert (await inbox(client, procurement))["total"] == 0
    read_url = f"/api/v1/notifications/{notice['id']}/read"
    assert (await client.post(read_url, headers=auth(finance))).status_code == 404
    replay = await decide(client, manager, first, comment="用途预算已核对", key=key)
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert (await decide(client, manager, first)).status_code == 409
    assert (await inbox(client, employee))["total"] == 1
    assert (await inbox(client, finance))["total"] == 1
    final_key = uuid.uuid4()
    approved_final = await decide(client, finance, second, key=final_key)
    assert approved_final.status_code == 200, approved_final.text
    assert (await decide(client, finance, second, key=final_key)).json()["idempotent_replay"]
    notices = await inbox(client, employee, unread=True)
    assert notices["total"] == 2
    final = next(row for row in notices["items"] if row["task_id"] == second["id"])
    assert final["title"] == "采购申请审批已全部通过"
    assert "等待采购执行" in final["content"]
    assert "仍需" not in final["content"]
    assert draft["title"] in final["content"] and "王会计（approver）" in final["content"]
    handoff_inbox = await inbox(client, procurement, unread=True)
    assert handoff_inbox["total"] == 1
    handoff = handoff_inbox["items"][0]
    assert handoff["kind"] == "PROCUREMENT_HANDOFF"
    assert handoff["request_id"] == draft["id"] and handoff["task_id"] == second["id"]
    assert draft["title"] in handoff["content"] and "王会计（approver）" in handoff["content"]
    assert (
        await client.post(f"/api/v1/notifications/{handoff['id']}/read", headers=auth(employee))
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/procurements/{handoff['request_id']}", headers=auth(procurement))
    ).status_code == 200
    copies = await client.get("/api/v1/procurement-copies", headers=auth(procurement))
    assert [copy["request_id"] for copy in copies.json()["items"]] == [draft["id"]]
    assert (
        await client.get(f"/api/v1/procurements/{final['request_id']}", headers=auth(employee))
    ).status_code == 200
    read = await client.post(read_url, headers=auth(employee))
    assert read.status_code == 200, read.text
    assert read.json()["request_id"] == draft["id"]
    assert read.json()["kind"] == "APPROVAL_RESULT"
    assert read.json()["read_at"] is not None
    assert (await client.post(read_url, headers=auth(employee))).json()["read_at"] == read.json()[
        "read_at"
    ]
    assert (await inbox(client, employee, unread=True))["total"] == 1


@pytest.mark.asyncio
async def test_single_stage_approval_notifies_final_success(context):
    client, _ = context
    employee = await login(client, "employee")
    manager = await login(client, "manager")
    draft = await create_planned_draft(client, employee, quantity=1)
    submitted, _ = await submit_draft(client, employee, draft)
    assert len(submitted["approval_tasks"]) == 1
    response = await decide(client, manager, submitted["approval_tasks"][0])
    assert response.status_code == 200, response.text
    notices = await inbox(client, employee)
    assert notices["total"] == 1
    assert notices["items"][0]["title"] == "采购申请审批已全部通过"


@pytest.mark.asyncio
async def test_invalid_decisions_send_nothing_and_rejection_includes_reason(context):
    client, _ = context
    employee = await login(client, "employee")
    manager = await login(client, "manager")
    finance = await login(client, "approver")
    procurement = await login(client, "procurement")
    draft = await create_planned_draft(client, employee)
    submitted, _ = await submit_draft(client, employee, draft)
    first, second = submitted["approval_tasks"]
    assert (await decide(client, finance, first)).status_code == 403
    assert (await decide(client, finance, second)).status_code == 409
    assert (await decide(client, manager, first, "REJECT", "短")).status_code == 400
    assert (await inbox(client, employee))["total"] == 0
    key = uuid.uuid4()
    rejected = await decide(client, manager, first, "REJECT", "预算依据不足，请补充说明", key)
    assert rejected.status_code == 200, rejected.text
    notices = await inbox(client, employee)
    assert notices["total"] == 1
    assert notices["items"][0]["title"] == "采购申请已驳回"
    assert "预算依据不足，请补充说明" in notices["items"][0]["content"]
    assert "审批已全部通过" not in notices["items"][0]["content"]
    assert (
        await decide(client, manager, first, "REJECT", "预算依据不足，请补充说明", key)
    ).status_code == 200
    assert (await inbox(client, employee))["total"] == 1
    assert (await inbox(client, finance))["total"] == 0
    assert (await inbox(client, procurement))["total"] == 0


@pytest.mark.asyncio
async def test_workflow_notifications_roll_back_with_failed_decision(context, monkeypatch):
    client, session = context
    employee = await login(client, "employee")
    manager = await login(client, "manager")
    finance = await login(client, "approver")
    draft = await create_planned_draft(client, employee)
    submitted, _ = await submit_draft(client, employee, draft)

    def fail_after_enqueue(*_):
        raise RuntimeError("simulate failure before commit")

    monkeypatch.setattr("app.services.approval.approval_service._active_run", fail_after_enqueue)
    with pytest.raises(RuntimeError, match="simulate failure before commit"):
        await decide(client, manager, submitted["approval_tasks"][0])
    # The request-scoped session rolls back on failure in production; emulate its cleanup here.
    await session.rollback()
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ApprovalReminder)
            .where(ApprovalReminder.kind == "APPROVAL_RESULT")
        )
        == 0
    )
    assert (await inbox(client, manager))["total"] == 1
    assert (await inbox(client, finance))["total"] == 0
