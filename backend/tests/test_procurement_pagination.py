import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models.identity import User
from app.schemas.procurement import PurchaseRequestCreate
from app.services.procurement import procurement_service
from tests import test_m3_api, test_m4_api

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def prepare(db):
    users = {user.username: user for user in (await db.scalars(select(User))).all()}
    rows = []
    groups = (
        ("employee", 23, "DRAFT"),
        ("manager", 8, "DRAFT"),
        ("manager", 7, "APPROVED"),
        ("procurement", 5, "DRAFT"),
    )
    for username, count, status in groups:
        for index in range(count):
            payload = test_m3_api.draft_payload()
            payload["title"] = f"{username} 分页验收 {index + 1}"
            payload["category"] = "办公电脑" if index < 12 else "办公耗材"
            row = procurement_service.new_draft(users[username], PurchaseRequestCreate(**payload))
            row.id = uuid.UUID(int=len(rows) + 1)
            row.status = status
            row.created_at = row.updated_at = datetime(2026, 11, 24, tzinfo=UTC)
            db.add(row)
            rows.append(row)
    await db.commit()
    return users, rows


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "username, total", [("employee", 23), ("manager", 15), ("procurement", 12), ("admin", 43)]
)
async def test_pagination_totals_and_same_timestamp_order_respect_visibility(
    context, username, total
):
    client, db = context
    users, rows = await prepare(db)
    headers = test_m4_api.auth(await test_m4_api.login(client, username))
    visible = [
        row
        for row in rows
        if username == "admin"
        or row.requester_id == users[username].id
        or (username == "procurement" and row.status == "APPROVED")
    ]
    expected = [str(row.id) for row in sorted(visible, key=lambda row: row.id, reverse=True)]
    collected = []
    for page in range(1, (total + 4) // 5 + 1):
        response = await client.get(
            "/api/v1/procurements", headers=headers, params={"page": page, "page_size": 5}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == total and data["page"] == page and data["page_size"] == 5
        assert len(data["items"]) == min(5, total - (page - 1) * 5)
        collected.extend(row["id"] for row in data["items"])
    assert collected == expected
    assert len(set(collected)) == total


@pytest.mark.asyncio
async def test_filtered_total_is_counted_before_offset_and_limit(context):
    client, db = context
    await prepare(db)
    headers = test_m4_api.auth(await test_m4_api.login(client, "admin"))
    response = await client.get(
        "/api/v1/procurements",
        headers=headers,
        params={"page": 2, "page_size": 3, "query": "manager", "status": "APPROVED"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 7 and len(data["items"]) == 3
    assert all(
        item["status"] == "APPROVED" and "manager" in item["title"] for item in data["items"]
    )
    employee = test_m4_api.auth(await test_m4_api.login(client, "employee"))
    response = await client.get(
        "/api/v1/procurements",
        headers=employee,
        params={"page": 2, "page_size": 10, "query": "办公电脑"},
    )
    assert response.json()["total"] == 12 and len(response.json()["items"]) == 2


@pytest.mark.asyncio
async def test_empty_and_out_of_range_pages_keep_correct_total(context):
    client, db = context
    await prepare(db)
    headers = test_m4_api.auth(await test_m4_api.login(client, "employee"))
    response = await client.get(
        "/api/v1/procurements", headers=headers, params={"page": 99, "page_size": 10}
    )
    assert response.json() == {"items": [], "page": 99, "page_size": 10, "total": 23}
    response = await client.get(
        "/api/v1/procurements",
        headers=headers,
        params={"page": 1, "page_size": 10, "query": "不存在"},
    )
    assert response.json() == {"items": [], "page": 1, "page_size": 10, "total": 0}
    for params in (
        {"page": 0},
        {"page": -1},
        {"page": "1.5"},
        {"page_size": 0},
        {"page_size": 101},
    ):
        assert (
            await client.get("/api/v1/procurements", headers=headers, params=params)
        ).status_code == 400
