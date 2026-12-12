import json
import socket
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings
from app.web_research.extract import parse_page
from app.web_research.http import (
    MAX_BYTES,
    PublicFetcher,
    PublicNetworkBackend,
    WebFetchError,
    public_url,
)
from app.web_research.search import web_search
from app.web_research.service import validate_public_quote


def product_html(price="449.00", currency="CNY", offer_type="Offer", valid_until=None):
    return (
        '<title>测试商品</title><script type="application/ld+json">'
        + json.dumps(
            {
                "@type": "Product",
                "name": "70W电源适配器",
                "sku": "SKU-1",
                "offers": {
                    "@type": offer_type,
                    "price": price,
                    "lowPrice": price,
                    "priceCurrency": currency,
                    "availability": "https://schema.org/InStock",
                    "itemCondition": "https://schema.org/NewCondition",
                    **({"priceValidUntil": valid_until} if valid_until else {}),
                },
            }
        )
        + "</script>"
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a",
        "http://127.0.0.1/a",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1",
        "http://[::1]/",
        "http://localhost/",
        "https://db.local/",
        "https://user:password@example.com/",
        "https://example.com:5432/",
    ],
)
def test_research_urls_reject_private_or_privileged_targets(url):
    with pytest.raises(WebFetchError):
        public_url(url)


@pytest.mark.asyncio
async def test_dns_is_pinned_and_private_or_rebound_addresses_never_connect(monkeypatch):
    loop = __import__("asyncio").get_running_loop()
    backend = PublicNetworkBackend()
    backend.backend = AsyncMock()
    monkeypatch.setattr(
        loop,
        "getaddrinfo",
        AsyncMock(return_value=[(socket.AF_INET, 1, 6, "", ("127.0.0.1", 443))]),
    )
    with pytest.raises(WebFetchError):
        await backend.connect_tcp("public-looking.example", 443)
    backend.backend.connect_tcp.assert_not_called()
    monkeypatch.setattr(
        loop,
        "getaddrinfo",
        AsyncMock(return_value=[(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))]),
    )
    await backend.connect_tcp("public-looking.example", 443)
    assert backend.backend.connect_tcp.call_args.args[0] == "93.184.216.34"


@pytest.mark.asyncio
async def test_public_redirect_cannot_access_private_metadata():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    async with PublicFetcher(httpx.MockTransport(handler)) as fetcher:
        with pytest.raises(WebFetchError):
            await fetcher.response("https://vendor.example/product")
    assert calls == ["https://vendor.example/product"]


@pytest.mark.asyncio
async def test_robots_disallow_is_respected_and_oversized_pages_stop():
    calls = []

    def robots(request):
        calls.append(str(request.url))
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, text="User-agent: *\nDisallow: /private/"
        )

    async with PublicFetcher(httpx.MockTransport(robots)) as fetcher:
        with pytest.raises(WebFetchError, match="ROBOTS_DISALLOWED"):
            await fetcher.page("https://vendor.example/private/item")
    assert calls == ["https://vendor.example/robots.txt"]
    async with PublicFetcher(
        httpx.MockTransport(
            lambda _: httpx.Response(
                200, headers={"content-type": "text/html"}, content=b"a" * (MAX_BYTES + 1)
            )
        )
    ) as fetcher:
        with pytest.raises(WebFetchError, match="PAGE_TOO_LARGE"):
            await fetcher.response("https://vendor.example/item")


def test_structured_product_prices_preserve_currency_conditions_and_provenance():
    result = parse_page(product_html(), "https://vendor.example/item", "2026-11-21T00:00:00Z")
    offer = result["offers"][0]
    assert (offer["unit_price"], offer["currency"], offer["sku"]) == ("449.00", "CNY", "SKU-1")
    assert offer["price_kind"] == "EXACT" and offer["conditions"]["itemCondition"].endswith(
        "NewCondition"
    )
    assert offer["content_sha256"] and offer["source_url"] == "https://vendor.example/item"
    foreign = parse_page(product_html(currency="USD"), "https://vendor.example/usd", "now")[
        "offers"
    ][0]
    assert foreign["currency"] == "USD" and foreign["unit_price"] == "449.00"
    aggregate = parse_page(
        product_html(offer_type="AggregateOffer"), "https://vendor.example/range", "now"
    )["offers"][0]
    assert aggregate["price_kind"] == "RANGE"


@pytest.mark.parametrize("price", ["0", "-1", "NaN", "Infinity", "每月19元", "1,2"])
def test_invalid_or_ambiguous_values_are_not_prices(price):
    assert not parse_page(product_html(price=price), "https://vendor.example/item", "now")["offers"]


def test_accessory_and_installment_text_are_not_attributed_to_the_main_product():
    page = parse_page(
        "<title>购买电脑</title><h1>Mac mini</h1><p>配件 RMB 45</p><p>每月 RMB 199 起</p>",
        "https://vendor.example/mac",
        "now",
    )
    assert page["offers"] == [] and len(page["unverified_price_mentions"]) == 2


def test_manufacturer_bootstrap_requires_official_host_and_exact_part_number():
    data = {
        "pricing": {
            "partNumber": "MKFP4CH/A",
            "priceCurrency": "CNY",
            "currentPrice": {"raw_amount": "449.00"},
            "financing": "每月19元",
        }
    }
    html = (
        "<h1>70W 电源适配器</h1><script>window.pageLevelData.PDPContent = "
        + json.dumps(data)
        + ";</script>"
    )
    offer = parse_page(html, "https://www.apple.com.cn/shop/product/mkfp4ch/a", "now")["offers"][0]
    assert offer["unit_price"] == "449.00" and offer["verification"] == "MANUFACTURER_PAGE_DATA"
    assert not parse_page(
        html, "https://www.apple.com.cn.evil.example/shop/product/mkfp4ch/a", "now"
    )["offers"]
    assert not parse_page(html, "https://www.apple.com.cn/shop/product/other/a", "now")["offers"]


@pytest.mark.asyncio
async def test_search_snippet_prices_are_not_verified_and_xml_entities_are_rejected(monkeypatch):
    monkeypatch.setattr(settings, "web_search_provider", "bing_rss")
    fetcher = AsyncMock()
    fetcher.response.return_value = (
        "https://www.bing.com",
        "<rss><channel><item><title>商品</title><link>https://vendor.example/product</link><description>特价1元</description></item></channel></rss>",
    )
    rows = await web_search("商品价格", fetcher)
    assert rows[0]["snippet"] == "特价1元" and "unit_price" not in rows[0]
    fetcher.response.return_value = (
        "https://www.bing.com",
        '<!DOCTYPE rss [<!ENTITY secret SYSTEM "file:///etc/passwd">]><rss/>',
    )
    with pytest.raises(WebFetchError):
        await web_search("商品", fetcher)


@pytest.mark.asyncio
async def test_registering_public_quote_requires_matching_exact_cny_price(monkeypatch):
    monkeypatch.setattr(
        PublicFetcher,
        "page",
        AsyncMock(return_value=("https://vendor.example/item", product_html())),
    )
    offer = await validate_public_quote("https://vendor.example/item", Decimal("449"))
    assert offer["unit_price"] == "449.00"
    with pytest.raises(WebFetchError):
        await validate_public_quote("https://vendor.example/item", Decimal("1"))
    monkeypatch.setattr(
        PublicFetcher,
        "page",
        AsyncMock(return_value=("https://vendor.example/item", product_html(currency="USD"))),
    )
    with pytest.raises(WebFetchError):
        await validate_public_quote("https://vendor.example/item", Decimal("449"))
