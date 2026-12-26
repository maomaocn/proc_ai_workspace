import os
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.web_research.http import PublicFetcher
from tests import test_m4_api
from tests.analysis_helpers import complete_analysis
from tests.test_m4_api import auth, login
from tests.test_web_research import product_html

context = test_m4_api.context
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS", "false").lower() != "true", reason="PostgreSQL required"
)


async def real_resources(client, admin):
    supplier = await client.post(
        "/api/v1/suppliers",
        headers=auth(admin),
        json={"name": f"核对来源测试供应商-{uuid.uuid4().hex[:8]}", "demo_data": False},
    )
    item = await client.post(
        "/api/v1/inventory/items",
        headers=auth(admin),
        json={
            "sku": f"SOURCE-{uuid.uuid4().hex[:8]}",
            "category": "电源适配器",
            "model": "70W电源适配器 SKU-1",
            "available_qty": 20,
            "reference_price": "500.00",
        },
    )
    assert supplier.status_code == item.status_code == 201
    return supplier.json(), item.json()


def quote_body(supplier, item, **changes):
    return {
        "supplier_id": supplier["id"],
        "inventory_item_id": item["id"],
        "unit_price": "449.00",
        "quoted_at": datetime.now(UTC).isoformat(),
        "source_type": "WEB_PUBLIC",
        "source_url": "https://vendor.example/product/SKU-1",
        "specification": "70W电源适配器 SKU-1",
        "terms": "人民币公开零售单价，批量交付与税运须核对",
        "confirmed": True,
        "valid_until": (datetime.now(UTC) + timedelta(hours=12)).isoformat(),
        **changes,
    }


@pytest.mark.asyncio
async def test_real_quotes_require_authorization_source_review_and_valid_price(
    context, monkeypatch
):
    client, _ = context
    admin = await login(client, "admin")
    employee = await login(client, "employee")
    supplier, item = await real_resources(client, admin)
    monkeypatch.setattr(
        PublicFetcher,
        "page",
        AsyncMock(return_value=("https://vendor.example/product/SKU-1", product_html())),
    )
    body = quote_body(supplier, item)
    assert (
        await client.post("/api/v1/supplier-quotes", headers=auth(employee), json=body)
    ).status_code == 403
    unchecked = await client.post(
        "/api/v1/supplier-quotes", headers=auth(admin), json={**body, "confirmed": False}
    )
    assert (
        unchecked.status_code == 422
        and unchecked.json()["error"]["code"] == "QUOTE_REVIEW_REQUIRED"
    )
    wrong_price = await client.post(
        "/api/v1/supplier-quotes", headers=auth(admin), json={**body, "unit_price": "1.00"}
    )
    assert (
        wrong_price.status_code == 422
        and wrong_price.json()["error"]["code"] == "QUOTE_SOURCE_UNVERIFIED"
    )
    expired = await client.post(
        "/api/v1/supplier-quotes",
        headers=auth(admin),
        json={**body, "valid_until": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()},
    )
    assert expired.status_code == 422
    good = await client.post("/api/v1/supplier-quotes", headers=auth(admin), json=body)
    assert good.status_code == 201, good.text
    assert good.json()["source_type"] == "WEB_PUBLIC"
    assert good.json()["evidence"]["offer"]["unit_price"] == "449.00"
    assert good.json()["evidence"]["confirmed_by"] and good.json()["valid_until"]


@pytest.mark.asyncio
async def test_online_agents_keep_real_market_evidence_and_real_quote_in_approval(
    context, monkeypatch
):
    client, _ = context
    monkeypatch.setattr(settings, "web_research_enabled", True)
    admin = await login(client, "admin")
    employee = await login(client, "employee")
    supplier, item = await real_resources(client, admin)
    monkeypatch.setattr(
        PublicFetcher,
        "page",
        AsyncMock(return_value=("https://vendor.example/product/SKU-1", product_html())),
    )
    quote = await client.post(
        "/api/v1/supplier-quotes", headers=auth(admin), json=quote_body(supplier, item)
    )
    assert quote.status_code == 201, quote.text
    calls = []

    async def fake_research(query, **kwargs):
        calls.append((query, kwargs))
        return {
            "query": query,
            "provider": "TEST_FIXTURE",
            "status": "FETCHED",
            "observed_at": datetime.now(UTC).isoformat(),
            "sources": {
                "web:market:fixture": {
                    "kind": "PUBLIC_WEB_PAGE",
                    "reference": "fixture price source",
                    "url": "https://vendor.example/product/SKU-1",
                    "excerpt": "测试商品页面",
                }
            },
            "offers": [
                {
                    "id": "market:fixture",
                    "product_name": "70W电源适配器",
                    "sku": "SKU-1",
                    "unit_price": "449.00",
                    "currency": "CNY",
                    "price_kind": "EXACT",
                    "source_url": "https://vendor.example/product/SKU-1",
                    "observed_at": datetime.now(UTC).isoformat(),
                }
            ],
            "pages": [],
            "errors": [],
        }

    monkeypatch.setattr("app.web_research.integration.research", fake_research)
    created = await client.post(
        "/api/v1/procurements",
        headers=auth(employee),
        json={
            "title": "真实报价流程测试",
            "category": "电源适配器",
            "item_description": "70W电源适配器 SKU-1",
            "quantity": 2,
            "unit_price_limit": "500.00",
            "purpose": "内部用途不应作为搜索参数",
            "notes": "内部备注不应作为搜索参数",
        },
    )
    draft = created.json()
    unchecked = await complete_analysis(client, employee, draft)
    assert not unchecked["report"]["facts"]["candidates"][0]["eligible"]
    assert "经营状态待核验" in unchecked["report"]["facts"]["candidates"][0]["ineligible_reason"]
    await client.patch(
        f"/api/v1/suppliers/{supplier['id']}",
        headers=auth(admin),
        json={
            "background": {
                "registration": "测试工商登记凭证",
                "operating_status": "存续",
                "checked_at": datetime.now(UTC).isoformat(),
                "manually_verified": True,
                "source_reference": "TEST-REGISTRATION-01",
            }
        },
    )
    analysis = await complete_analysis(client, employee, draft)
    facts = analysis["report"]["facts"]
    assert facts["research_mode"] == "ONLINE"
    assert facts["market_prices"][0]["currency"] == "CNY"
    assert facts["candidates"][0]["source_type"] == "WEB_PUBLIC"
    assert facts["candidates"][0]["total_price"] == "898.00"
    assert facts["candidates"][0]["eligible"]
    assert calls and all("内部用途" not in q and "内部备注" not in q for q, _ in calls)
    submitted = await client.post(
        f"/api/v1/procurements/{draft['id']}/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": analysis["id"]},
    )
    assert submitted.status_code == 200, submitted.text
    manager = await login(client, "manager")
    task_id = submitted.json()["approval_tasks"][0]["id"]
    detail = await client.get(f"/api/v1/approvals/tasks/{task_id}", headers=auth(manager))
    assert detail.json()["procurement"]["submitted_report"] == analysis["report"]
    assert detail.json()["procurement"]["candidates"][0]["source_type"] == "WEB_PUBLIC"


@pytest.mark.asyncio
async def test_online_mode_does_not_fall_back_to_demo_quotes(context, monkeypatch):
    client, _ = context
    monkeypatch.setattr(settings, "web_research_enabled", True)
    monkeypatch.setattr(
        "app.web_research.integration.research",
        AsyncMock(
            return_value={
                "query": "测试",
                "status": "UNAVAILABLE",
                "sources": {},
                "offers": [],
                "pages": [],
                "errors": [{"code": "SEARCH_UNAVAILABLE"}],
            }
        ),
    )
    employee = await login(client, "employee")
    draft = (
        await client.post(
            "/api/v1/procurements", headers=auth(employee), json=test_m4_api.draft_payload()
        )
    ).json()
    analysis = await complete_analysis(client, employee, draft)
    assert analysis["report"]["facts"]["candidates"] == []
    assert analysis["report"]["facts"]["blockers"]
    response = await client.post(
        f"/api/v1/procurements/{draft['id']}/submit",
        headers=auth(employee, uuid.uuid4()),
        json={"version": draft["version"], "report_id": analysis["id"]},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_published_price_expiration_caps_local_validity_and_expired_page_is_rejected(
    context, monkeypatch
):
    client, _ = context
    admin = await login(client, "admin")
    supplier, item = await real_resources(client, admin)
    expires = datetime.now(UTC) + timedelta(minutes=30)
    page = AsyncMock(
        return_value=(
            "https://vendor.example/product/SKU-1",
            product_html(valid_until=expires.isoformat()),
        )
    )
    monkeypatch.setattr(PublicFetcher, "page", page)
    response = await client.post(
        "/api/v1/supplier-quotes", headers=auth(admin), json=quote_body(supplier, item)
    )
    assert response.status_code == 201, response.text
    assert datetime.fromisoformat(response.json()["valid_until"]) == expires
    page.return_value = (
        "https://vendor.example/product/SKU-1",
        product_html(valid_until=(datetime.now(UTC) - timedelta(minutes=1)).isoformat()),
    )
    response = await client.post(
        "/api/v1/supplier-quotes", headers=auth(admin), json=quote_body(supplier, item)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "QUOTE_SOURCE_UNVERIFIED"
