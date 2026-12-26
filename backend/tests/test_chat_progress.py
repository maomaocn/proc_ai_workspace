# ruff: noqa: F811
# Pytest fixtures are imported for discovery and injected by parameter name.
import uuid
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import func, select, update

from app.db.session import get_session
from app.llm import get_llm_provider
from app.main import app
from app.models.approval import ApprovalTask
from app.models.identity import User
from app.models.notification import ApprovalReminder
from app.models.procurement import PurchaseRequest
from app.services.chat_progress import is_progress_query
from tests.test_m1_api import client, headers, login  # noqa: F401


@pytest.mark.parametrize(
    "text",
    [
        "你好,我的采购申请进度到哪了？",
        "查询我所有采购申请",
        "采购申请是谁审批？",
        "审批通过了吗",
        "催一下我的采购申请",
        "purchase request status",
        "帮我看看我的采购申请",
        "我的采购申请进展如何",
    ],
)
def test_progress_query_routes(text):
    assert is_progress_query(text)


@pytest.mark.parametrize(
    "text",
    [
        "采购10台笔记本，每台6000元，用于研发办公",
        "采购审批制度是什么",
        "查询采购审批制度",
        "查询采购供应商",
        "你好",
    ],
)
def test_purchase_creation_and_policy_are_not_progress_queries(text):
    assert not is_progress_query(text)


DB_TEST = pytest.mark.skipif(
    __import__("os").getenv("RUN_DB_TESTS", "false").lower() != "true",
    reason="requires isolated PostgreSQL",
)


async def setup_flow(client, count=1):
    token = await login(client, "employee")
    auth = headers(token)
    async for db in app.dependency_overrides[get_session]():
        owner = await db.scalar(select(User).where(User.username == "employee"))
        approver = await db.scalar(select(User).where(User.username == "approver"))
        other = await db.scalar(select(User).where(User.username == "admin"))
        purchases = []
        for index in range(count):
            purchase = PurchaseRequest(
                requester_id=owner.id,
                title=f"手动申请{index}",
                category="显示器",
                item_description="办公显示器",
                quantity=2,
                unit_price_limit=1000,
                total_budget=2000,
                purpose="办公",
                status="PENDING_APPROVAL",
                version=1,
            )
            db.add(purchase)
            await db.flush()
            task = ApprovalTask(
                request_id=purchase.id,
                stage=1,
                approver_role="APPROVER",
                assignee_id=approver.id,
                status="PENDING",
            )
            db.add(task)
            purchases.append((str(purchase.id), task))
        db.add(
            PurchaseRequest(
                requester_id=other.id,
                title="他人私有申请",
                category="显示器",
                item_description="私有",
                quantity=1,
                unit_price_limit=100,
                total_budget=100,
                purpose="私有",
                status="DRAFT",
            )
        )
        await db.commit()
        ids = [item[0] for item in purchases]
    chat = (await client.post("/api/v1/chat/sessions", headers=auth, json={})).json()
    # Query must succeed even when the LLM is offline, and never search knowledge.
    provider = AsyncMock()
    provider.extract_purchase_intent.side_effect = AssertionError("progress called extraction")
    app.dependency_overrides[get_llm_provider] = lambda: provider
    response = await client.post(
        f"/api/v1/chat/sessions/{chat['id']}/messages",
        headers=auth,
        json={"content": "你好,我的采购申请进度到哪了？"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["parse_result"] is None
    listing = body["assistant_message"]["payload_json"]["progress"]["selection"]
    assert listing["total"] == count
    assert all(row["title"] != "他人私有申请" for row in listing["items"])
    assert "请补充" not in body["assistant_message"]["content"]
    return auth, body["assistant_message"]["id"], ids, purchases


@DB_TEST
async def test_progress_confirmation_and_inbox_idempotency(client: httpx.AsyncClient):
    auth, source, ids, purchases = await setup_flow(client, 12)
    second = await client.get(
        f"/api/v1/chat/messages/{source}/progress-candidates?page=2", headers=auth
    )
    assert second.status_code == 200
    assert len(second.json()["items"]) == 2
    report_response = await client.post(
        f"/api/v1/chat/messages/{source}/confirm-progress",
        headers=auth,
        json={"purchase_request_ids": [ids[0], ids[-1]]},
    )
    assert report_response.status_code == 200, report_response.text
    assert report_response.json()["source_message"]["status"] == "CONFIRMED"
    message = report_response.json()["assistant_message"]
    progress = message["payload_json"]["progress"]
    assert len(progress["reports"]) == 2
    assert len(progress["reminders"]) == 2
    assert all(row["tasks"][0]["status"] == "PENDING" for row in progress["reports"])
    async for db in app.dependency_overrides[get_session]():
        assert await db.scalar(select(func.count()).select_from(ApprovalReminder)) == 0
    url = f"/api/v1/chat/messages/{message['id']}/reminder-decision"
    for _ in range(2):
        sent = await client.post(url, headers=auth, json={"action": "SEND"})
        assert sent.status_code == 200, sent.text
        assert sent.json()["payload_json"]["progress"]["reminder_decision"] == "SEND"
    actor_inbox = await client.get("/api/v1/notifications", headers=auth)
    assert actor_inbox.json()["total"] == 0
    recipient = headers(await login(client, "approver"))
    inbox = await client.get("/api/v1/notifications", headers=recipient)
    assert inbox.json()["total"] == 2
    notification = inbox.json()["items"][0]
    assert notification["read_at"] is None
    assert (
        await client.post(f"/api/v1/notifications/{notification['id']}/read", headers=auth)
    ).status_code == 404
    read = await client.post(f"/api/v1/notifications/{notification['id']}/read", headers=recipient)
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    assert (await client.get("/api/v1/notifications?unread_only=true", headers=recipient)).json()[
        "total"
    ] == 1
    assert (await client.post(url, headers=recipient, json={"action": "SEND"})).status_code == 403
    assert (
        await client.get(f"/api/v1/chat/messages/{source}/progress-candidates", headers=recipient)
    ).status_code == 403
    # A progress card cannot be turned into a new purchase intent by calling the old endpoint.
    invalid = await client.post(
        f"/api/v1/chat/messages/{source}/confirm-intent",
        headers=auth,
        json={
            "intent": {
                "category": "显示器",
                "quantity": 1,
                "unit_price_limit": "100",
                "purpose": "办公",
            }
        },
    )
    assert invalid.status_code == 409


@DB_TEST
async def test_skip_stale_progress_and_selection_isolation(client: httpx.AsyncClient):
    auth, source, ids, purchases = await setup_flow(client)
    unknown = await client.post(
        f"/api/v1/chat/messages/{source}/confirm-progress",
        headers=auth,
        json={"purchase_request_ids": [str(uuid.uuid4())]},
    )
    assert unknown.status_code == 404
    async for db in app.dependency_overrides[get_session]():
        other_id = await db.scalar(
            select(PurchaseRequest.id).where(PurchaseRequest.title == "他人私有申请")
        )
    forbidden = await client.post(
        f"/api/v1/chat/messages/{source}/confirm-progress",
        headers=auth,
        json={"purchase_request_ids": [str(other_id)]},
    )
    assert forbidden.status_code == 404

    async def report():
        chats = (await client.get("/api/v1/chat/sessions", headers=auth)).json()["items"]
        lookup = await client.post(
            f"/api/v1/chat/sessions/{chats[0]['id']}/messages",
            headers=auth,
            json={"content": "再次查询我的采购申请进度"},
        )
        fresh_source = lookup.json()["assistant_message"]["id"]
        response = await client.post(
            f"/api/v1/chat/messages/{fresh_source}/confirm-progress",
            headers=auth,
            json={"purchase_request_ids": ids},
        )
        assert response.status_code == 200, response.text
        return response.json()["assistant_message"]

    skipped = await report()
    skip_url = f"/api/v1/chat/messages/{skipped['id']}/reminder-decision"
    assert (await client.post(skip_url, headers=auth, json={"action": "SKIP"})).status_code == 200
    assert (await client.post(skip_url, headers=auth, json={"action": "SEND"})).status_code == 409
    stale = await report()
    async for db in app.dependency_overrides[get_session]():
        await db.execute(
            update(PurchaseRequest)
            .where(PurchaseRequest.id == uuid.UUID(ids[0]))
            .values(status="APPROVED", version=2)
        )
        await db.execute(
            update(ApprovalTask)
            .where(ApprovalTask.id == purchases[0][1].id)
            .values(status="APPROVED")
        )
        await db.commit()
    send = await client.post(
        f"/api/v1/chat/messages/{stale['id']}/reminder-decision",
        headers=auth,
        json={"action": "SEND"},
    )
    assert send.status_code == 409
    assert send.json()["error"]["code"] == "PROGRESS_CHANGED"
    refreshed = await report()
    assert refreshed["payload_json"]["progress"]["reports"][0]["status"] == "APPROVED"
    assert refreshed["payload_json"]["progress"]["reminders"] == []
    async for db in app.dependency_overrides[get_session]():
        assert await db.scalar(select(func.count()).select_from(ApprovalReminder)) == 0


@DB_TEST
async def test_empty_lookup_and_archived_chat_do_not_send(client: httpx.AsyncClient):
    auth, source, _, _ = await setup_flow(client, 0)
    listing = await client.get(f"/api/v1/chat/messages/{source}/progress-candidates", headers=auth)
    assert listing.json()["total"] == 0
    assert (await client.get("/api/v1/notifications")).status_code == 401
    messages = await client.get("/api/v1/chat/sessions", headers=auth)
    chat_id = messages.json()["items"][0]["id"]
    archived = await client.patch(
        f"/api/v1/chat/sessions/{chat_id}", headers=auth, json={"archived": True}
    )
    assert archived.status_code == 200
    result = await client.get(f"/api/v1/chat/messages/{source}/progress-candidates", headers=auth)
    assert result.status_code == 409


@DB_TEST
async def test_selection_is_consumed_persistently_and_only_new_lookup_allows_reselection(client):
    auth, source, ids, _ = await setup_flow(client, 2)
    url = f"/api/v1/chat/messages/{source}/confirm-progress"
    response = await client.post(url, headers=auth, json={"purchase_request_ids": [ids[0]]})
    assert response.status_code == 200, response.text
    body = response.json()
    locked = body["source_message"]
    assert locked["id"] == source
    assert locked["status"] == "CONFIRMED"
    assert [row["id"] for row in locked["payload_json"]["progress"]["selected_requests"]] == [
        ids[0]
    ]
    assert locked["payload_json"]["progress"]["selection_confirmed_at"]
    for chosen in ([ids[0]], [ids[1]]):
        repeated = await client.post(url, headers=auth, json={"purchase_request_ids": chosen})
        assert repeated.status_code == 409
        assert repeated.json()["error"]["code"] == "PROGRESS_SELECTION_CONFIRMED"
    assert (
        await client.get(f"/api/v1/chat/messages/{source}/progress-candidates?page=2", headers=auth)
    ).status_code == 409
    chat_id = body["assistant_message"]["session_id"]
    history = (await client.get(f"/api/v1/chat/sessions/{chat_id}/messages", headers=auth)).json()[
        "items"
    ]
    restored = next(row for row in history if row["id"] == source)
    assert restored["status"] == "CONFIRMED"
    assert restored["payload_json"] == locked["payload_json"]
    assert (
        len(
            [
                row
                for row in history
                if (row["payload_json"] or {}).get("progress", {}).get("phase") == "REPORT"
            ]
        )
        == 1
    )
    fresh = await client.post(
        f"/api/v1/chat/sessions/{chat_id}/messages",
        headers=auth,
        json={"content": "再查一下我的采购申请进度"},
    )
    fresh_source = fresh.json()["assistant_message"]
    assert fresh_source["id"] != source and fresh_source["status"] == "COMPLETED"
    again = await client.post(
        f"/api/v1/chat/messages/{fresh_source['id']}/confirm-progress",
        headers=auth,
        json={"purchase_request_ids": [ids[1]]},
    )
    assert again.status_code == 200, again.text
    assert again.json()["source_message"]["status"] == "CONFIRMED"


@DB_TEST
async def test_migration_locks_legacy_selections_using_first_same_session_report(client):
    import importlib.util
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.models.chat import ChatMessage, ChatSession

    await login(client, "employee")
    async for db in app.dependency_overrides[get_session]():
        owner = await db.scalar(select(User).where(User.username == "employee"))
        chat = ChatSession(owner_id=owner.id, title="历史进度查询")
        other = ChatSession(owner_id=owner.id, title="其他会话")
        db.add_all([chat, other])
        await db.flush()
        now = datetime.now(UTC)
        sources = [
            ChatMessage(
                session_id=chat.id,
                sender="ASSISTANT",
                content="查询",
                status="COMPLETED",
                payload_json={"kind": "PROCUREMENT_PROGRESS", "progress": {"phase": "SELECT"}},
            )
            for _ in range(2)
        ]
        db.add_all(sources)
        await db.flush()

        def report(source, session_id, created_at, selected_id):
            return ChatMessage(
                session_id=session_id,
                sender="ASSISTANT",
                content="结果",
                status="COMPLETED",
                created_at=created_at,
                payload_json={
                    "kind": "PROCUREMENT_PROGRESS",
                    "progress": {
                        "phase": "REPORT",
                        "source_message_id": str(source.id),
                        "reports": [{"id": selected_id}],
                    },
                },
            )

        db.add_all(
            [
                report(sources[0], chat.id, now, "original"),
                report(sources[0], chat.id, now + timedelta(seconds=1), "later"),
                report(sources[1], other.id, now, "different-session"),
            ]
        )
        await db.flush()
        path = (
            Path(__file__).parents[1]
            / "alembic/versions/20261130_0024_consumed_progress_selections.py"
        )
        spec = importlib.util.spec_from_file_location("consumed_progress_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)

        def upgrade(sync_session, migration=migration):
            with Operations.context(MigrationContext.configure(sync_session.connection())):
                migration.upgrade()

        await db.run_sync(upgrade)
        for source in sources:
            await db.refresh(source)
        assert sources[0].status == "CONFIRMED"
        assert sources[0].payload_json["progress"]["selected_requests"] == [{"id": "original"}]
        assert sources[1].status == "COMPLETED"


@DB_TEST
async def test_concurrent_confirmations_generate_only_one_report():
    import asyncio

    from sqlalchemy import delete

    from app.db.seed import seed_demo_data
    from app.db.session import SessionFactory
    from app.models.chat import ChatMessage, ChatSession
    from tests.test_m4_api import draft_payload

    await seed_demo_data()
    app.dependency_overrides.clear()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as browser:
        auth = headers(await login(browser, "employee"))
        draft = (
            await browser.post("/api/v1/procurements", headers=auth, json=draft_payload())
        ).json()
        chat = (await browser.post("/api/v1/chat/sessions", headers=auth, json={})).json()
        try:
            lookup = await browser.post(
                f"/api/v1/chat/sessions/{chat['id']}/messages",
                headers=auth,
                json={"content": "查询我的采购申请进度"},
            )
            assert lookup.status_code == 200, lookup.text
            source = lookup.json()["assistant_message"]["id"]

            async def confirm():
                return await browser.post(
                    f"/api/v1/chat/messages/{source}/confirm-progress",
                    headers=auth,
                    json={"purchase_request_ids": [draft["id"]]},
                )

            responses = await asyncio.gather(confirm(), confirm())
            assert sorted(row.status_code for row in responses) == [200, 409]
            history = (
                await browser.get(f"/api/v1/chat/sessions/{chat['id']}/messages", headers=auth)
            ).json()["items"]
            assert (
                len(
                    [
                        row
                        for row in history
                        if (row["payload_json"] or {}).get("progress", {}).get("phase") == "REPORT"
                    ]
                )
                == 1
            )
        finally:
            async with SessionFactory() as db:
                await db.execute(
                    delete(ChatMessage).where(ChatMessage.session_id == uuid.UUID(chat["id"]))
                )
                await db.execute(delete(ChatSession).where(ChatSession.id == uuid.UUID(chat["id"])))
                await db.execute(
                    delete(PurchaseRequest).where(PurchaseRequest.id == uuid.UUID(draft["id"]))
                )
                await db.commit()
