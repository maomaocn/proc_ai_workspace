import xml.etree.ElementTree as ET

import httpx

from app.core.config import settings
from app.web_research.http import PublicFetcher, WebFetchError, public_url


async def web_search(query, fetcher: PublicFetcher):
    limit = settings.web_research_max_results
    provider = settings.web_search_provider
    if provider == "bing_rss":
        url = str(httpx.URL("https://www.bing.com/search", params={"q": query, "format": "rss"}))
        _, data = await fetcher.response(url)
        # No external entity expansion and a bounded transport response.
        if "<!DOCTYPE" in data.upper() or "<!ENTITY" in data.upper():
            raise WebFetchError("UNSAFE_SEARCH_XML")
        root = ET.fromstring(data)
        results = [
            {
                "title": i.findtext("title", "")[:300],
                "url": i.findtext("link", ""),
                "snippet": i.findtext("description", "")[:1200],
            }
            for i in root.findall("./channel/item")[:limit]
        ]
    else:
        # These endpoints are operator-configured services, never URLs supplied by model output.
        async with httpx.AsyncClient(
            timeout=settings.web_search_timeout_seconds, trust_env=False
        ) as client:
            if provider == "searxng":
                response = await client.get(
                    settings.searxng_base_url.rstrip("/") + "/search",
                    params={"q": query, "format": "json", "categories": "general"},
                )
            else:
                if not settings.tavily_api_key:
                    raise WebFetchError("SEARCH_CREDENTIAL_MISSING")
                response = await client.post(
                    "https://api.tavily.com/search",
                    headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
                    json={
                        "query": query,
                        "max_results": limit,
                        "include_answer": False,
                        "include_raw_content": False,
                    },
                )
            response.raise_for_status()
            data = response.json()
            results = [
                {
                    "title": str(r.get("title", ""))[:300],
                    "url": r.get("url", ""),
                    "snippet": str(r.get("content", ""))[:1200],
                }
                for r in data.get("results", [])[:limit]
            ]
    accepted = []
    for result in results:
        try:
            result["url"] = public_url(result["url"])
            accepted.append(result)
        except (ValueError, TypeError):
            continue
    return accepted
