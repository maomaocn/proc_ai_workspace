import asyncio
import hashlib
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urlsplit

from app.core.config import settings
from app.web_research.extract import parse_page
from app.web_research.http import PublicFetcher, WebFetchError
from app.web_research.search import web_search


async def research(query, *, scope, urls=(), company_name=None):
    observed_at = datetime.now(UTC).isoformat()
    sources = {}
    pages = []
    errors = []
    results = []
    semaphore = asyncio.Semaphore(3)
    async with PublicFetcher() as fetcher:
        try:
            async with asyncio.timeout(settings.web_search_timeout_seconds):
                results = await web_search(query, fetcher)
        except Exception as exc:
            errors.append(
                {
                    "step": "search",
                    "code": str(exc) if isinstance(exc, WebFetchError) else type(exc).__name__,
                }
            )
        for result in results:
            identifier = (
                f"web:{scope}:"
                + hashlib.sha256((result["url"] + ":snippet").encode()).hexdigest()[:20]
            )
            sources[identifier] = {
                "kind": "WEB_SEARCH_SNIPPET",
                "reference": result["title"],
                "url": result["url"],
                "snippet": result["snippet"],
                "observed_at": observed_at,
                "verification": "SEARCH_ONLY",
            }

        async def fetch(url):
            async with semaphore:
                try:
                    async with asyncio.timeout(settings.web_fetch_timeout_seconds + 3):
                        final_url, html = await fetcher.page(url)
                    page = parse_page(html, final_url, observed_at)
                    identifier = (
                        f"web:{scope}:" + hashlib.sha256(final_url.encode()).hexdigest()[:20]
                    )
                    host = urlsplit(final_url).hostname or ""
                    sources[identifier] = {
                        "kind": "PUBLIC_WEB_PAGE",
                        "reference": page["title"],
                        "url": final_url,
                        "observed_at": observed_at,
                        "excerpt": page["text"][:3500],
                        "content_sha256": hashlib.sha256(html.encode()).hexdigest(),
                        "authority": "GOVERNMENT_DOMAIN"
                        if host.endswith(".gov.cn")
                        else "PUBLIC_WEBSITE",
                        "verification": "FETCHED_NOT_LEGALLY_VERIFIED",
                        "entity_match": "NAME_MENTION"
                        if company_name and company_name in page["text"]
                        else "UNCONFIRMED",
                    }
                    for offer in page["offers"]:
                        offer["source"] = identifier
                    pages.append(
                        {
                            "source": identifier,
                            "url": final_url,
                            "title": page["title"],
                            "offers": page["offers"],
                        }
                    )
                except Exception as exc:
                    errors.append(
                        {
                            "step": "fetch",
                            "url": url,
                            "code": str(exc)
                            if isinstance(exc, WebFetchError)
                            else type(exc).__name__,
                        }
                    )

        targets = list(dict.fromkeys([*urls, *[r["url"] for r in results]]))[
            : settings.web_research_max_pages
        ]
        await asyncio.gather(*(fetch(url) for url in targets))
    return {
        "query": query,
        "provider": settings.web_search_provider,
        "observed_at": observed_at,
        "sources": sources,
        "pages": pages,
        "errors": errors,
        "offers": [offer for page in pages for offer in page["offers"]],
        "status": "FETCHED" if pages else "SEARCH_ONLY" if results else "UNAVAILABLE",
    }


async def validate_public_quote(url, expected_price, *, currency="CNY"):
    async with PublicFetcher() as fetcher:
        final_url, body = await fetcher.page(url)
    parsed = parse_page(body, final_url, datetime.now(UTC).isoformat())
    candidates = [
        offer
        for offer in parsed["offers"]
        if offer["price_kind"] == "EXACT"
        and offer["verification"] in {"STRUCTURED_PAGE", "MANUFACTURER_PAGE_DATA", "PRODUCT_META"}
        and offer["currency"] == currency
        and Decimal(offer["unit_price"]) == expected_price
    ]
    if len(candidates) != 1:
        raise WebFetchError("EXACT_PRICE_NOT_VERIFIED")
    end = candidates[0]["conditions"].get("priceValidUntil")
    if end:
        try:
            expiration = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
            if expiration.tzinfo is None:
                expiration = expiration.replace(tzinfo=UTC)
        except ValueError as exc:
            raise WebFetchError("PUBLISHED_PRICE_DATE_INVALID") from exc
        if expiration <= datetime.now(UTC):
            raise WebFetchError("PUBLISHED_PRICE_EXPIRED")
        candidates[0]["published_valid_until"] = expiration.isoformat()
    return candidates[0]
