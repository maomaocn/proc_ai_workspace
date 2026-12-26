import os
import uuid

import pytest
from sqlalchemy import func, select

from app.models.approval import AuditEvent
from app.models.chat import ChatMessage, ChatSession
from app.models.procurement import PurchaseRequest
from tests import test_m1_api, test_m4_api

client = test_m1_api.client
context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def account(client, username="employee"):
    return test_m1_api.headers(await test_m1_api.login(client, username))


async def create(client, headers, title):
    response = await client.post("/api/v1/chat/sessions", headers=headers, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


async def history(client, headers, **params):
    response = await client.get(
        "/api/v1/chat/sessions", headers=headers, params={"page_size": 100, **params}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def move(client, headers, identifiers, action):
    return await client.post(
        "/api/v1/chat/sessions/reorder",
        headers=headers,
        json={"session_ids": identifiers, "action": action},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action, selected, expected",
    [
        ("UP", [1, 2], [1, 2, 0, 3]),
        ("DOWN", [1, 2], [0, 3, 1, 2]),
        ("TOP", [1, 3], [1, 3, 0, 2]),
        ("BOTTOM", [0, 2], [1, 3, 0, 2]),
        ("UP", [0], [0, 1, 2, 3]),
        ("DOWN", [3], [0, 1, 2, 3]),
        ("TOP", [0, 1, 2, 3], [0, 1, 2, 3]),
    ],
)
async def test_moves_preserve_selection_order_dates_and_refresh(client, action, selected, expected):
    headers = await account(client)
    rows = [await create(client, headers, str(i)) for i in reversed(range(4))]
    rows.reverse()
    identifiers = [row["id"] for row in rows]
    original_dates = {row["id"]: row["updated_at"] for row in rows}
    response = await move(client, headers, [identifiers[i] for i in reversed(selected)], action)
    assert response.status_code == 200, response.text
    result = response.json()
    assert [row["id"] for row in result] == [identifiers[i] for i in expected]
    assert all(row["updated_at"] == original_dates[row["id"]] for row in result)
    assert (await history(client, headers))["items"] == result
    changed = await client.patch(
        f"/api/v1/chat/sessions/{identifiers[0]}",
        headers=headers,
        json={"title": "修改名称仍保持手动顺序"},
    )
    assert changed.status_code == 200
    assert [row["id"] for row in (await history(client, headers))["items"]] == [
        identifiers[i] for i in expected
    ]
    newest = await create(client, headers, "新会话位于首行")
    assert (await history(client, headers))["items"][0]["id"] == newest["id"]


@pytest.mark.asyncio
async def test_batch_operations_reject_foreign_missing_or_archived_targets_atomically(client):
    headers, other = await account(client), await account(client, "manager")
    own = await create(client, headers, "自己的会话")
    foreign = await create(client, other, "他人的会话")
    for action in ("UP", "DOWN", "TOP", "BOTTOM"):
        assert (await move(client, headers, [own["id"], foreign["id"]], action)).status_code == 403
    assert (
        await client.post(
            "/api/v1/chat/sessions/batch-delete",
            headers=headers,
            json={"session_ids": [own["id"], foreign["id"]]},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/chat/sessions/batch-delete",
            headers=headers,
            json={"session_ids": [own["id"], str(uuid.uuid4())]},
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/chat/sessions/{own['id']}", headers=headers)
    ).status_code == 200
    archived = await client.patch(
        f"/api/v1/chat/sessions/{own['id']}", headers=headers, json={"archived": True}
    )
    assert archived.status_code == 200
    assert (await move(client, headers, [own["id"]], "TOP")).status_code == 409


@pytest.mark.asyncio
async def test_deleted_session_is_unreadable_and_cannot_resume_or_confirm_but_preserves_procurement(
    context,
):
    client, db = context
    headers = await account(client)
    row = await create(client, headers, "采购关联会话")
    turn = await client.post(
        f"/api/v1/chat/sessions/{row['id']}/messages",
        headers=headers,
        json={"content": "采购10台笔记本，每台6000元，用于研发办公"},
    )
    assert turn.status_code == 200, turn.text
    message = turn.json()["assistant_message"]
    intent = turn.json()["parse_result"]["intent"]
    confirmed = await client.post(
        f"/api/v1/chat/messages/{message['id']}/confirm-intent",
        headers=headers,
        json={"intent": intent},
    )
    assert confirmed.status_code == 200, confirmed.text
    purchase_id = confirmed.json()["purchase_request_id"]
    response = await client.post(
        "/api/v1/chat/sessions/batch-delete",
        headers=headers,
        json={"session_ids": [row["id"], row["id"]]},
    )
    assert response.status_code == 200 and response.json()["deleted_ids"] == [row["id"]]
    repeated = await client.post(
        "/api/v1/chat/sessions/batch-delete", headers=headers, json={"session_ids": [row["id"]]}
    )
    assert repeated.json() == response.json()
    assert not (await history(client, headers, include_archived=True))["items"]
    for suffix in ("", "/messages", "/procurements"):
        assert (
            await client.get(f"/api/v1/chat/sessions/{row['id']}{suffix}", headers=headers)
        ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/chat/sessions/{row['id']}", headers=headers, json={"archived": False}
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/chat/sessions/{row['id']}/messages",
            headers=headers,
            json={"content": "继续采购"},
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/chat/messages/{message['id']}/confirm-intent",
            headers=headers,
            json={"intent": intent},
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/procurements/{purchase_id}", headers=headers)
    ).status_code == 200
    assert await db.get(PurchaseRequest, uuid.UUID(purchase_id))
    assert (
        await db.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.session_id == uuid.UUID(row["id"]))
            .execution_options(include_deleted=True)
        )
        == 2
    )
    assert (
        await db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.resource_id == uuid.UUID(row["id"]),
                AuditEvent.action == "chat.session_deleted",
            )
        )
        == 1
    )


@pytest.mark.asyncio
async def test_validation_and_single_delete(client):
    headers = await account(client)
    row = await create(client, headers, "单条删除")
    for payload in (
        {"session_ids": [], "action": "UP"},
        {"session_ids": [row["id"]], "action": "INVALID"},
    ):
        assert (
            await client.post("/api/v1/chat/sessions/reorder", headers=headers, json=payload)
        ).status_code == 400
    assert (
        await client.delete(f"/api/v1/chat/sessions/{row['id']}", headers=headers)
    ).status_code == 204
    assert (await move(client, headers, [row["id"]], "TOP")).status_code == 409


@pytest.mark.asyncio
async def test_reordering_is_global_across_pages(context):
    from app.models.identity import User

    client, db = context
    headers = await account(client)
    user = await db.scalar(select(User).where(User.username == "employee"))
    rows = [ChatSession(owner_id=user.id, title=f"历史{i}", sort_position=i) for i in range(105)]
    db.add_all(rows)
    await db.commit()
    last_id = str(rows[-1].id)
    response = await move(client, headers, [last_id], "TOP")
    assert response.status_code == 200 and len(response.json()) == 105
    assert (await history(client, headers))["items"][0]["id"] == last_id
    assert len((await history(client, headers, page=2))["items"]) == 5
