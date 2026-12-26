import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx

from app.core.config import settings

USER_AGENT = "ProcurementEvidenceBot/1.0"
MAX_BYTES = 2 * 1024 * 1024


class WebFetchError(ValueError):
    pass


def public_url(value: str) -> str:
    try:
        parts = urlsplit(value.strip())
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.port not in {None, 80, 443}
        ):
            raise WebFetchError("UNSAFE_URL")
        host = parts.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise WebFetchError("PRIVATE_ADDRESS")
        try:
            address = ipaddress.ip_address(host)
            if not address.is_global or (
                address.version == 6 and address.ipv4_mapped and not address.ipv4_mapped.is_global
            ):
                raise WebFetchError("PRIVATE_ADDRESS")
        except ValueError as exc:
            if isinstance(exc, WebFetchError):
                raise
        return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))
    except (ValueError, UnicodeError) as exc:
        raise WebFetchError("UNSAFE_URL") from exc


class PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    """Resolve once, validate every address, then connect to a pinned public IP.

    HTTPCore still upgrades TLS with the original hostname. Rebinding and redirecting a public
    search URL to loopback, link-local metadata or private database endpoints cannot bypass this.
    """

    def __init__(self):
        self.backend = httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # noqa: ASYNC109
        async with asyncio.timeout(min(timeout or 5, 5)):
            records = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        addresses = list(dict.fromkeys(row[4][0] for row in records))
        if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
            raise WebFetchError("PRIVATE_DNS_ADDRESS")
        error = None
        for address in sorted(addresses, key=lambda a: ":" in a):
            try:
                return await self.backend.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except (httpcore.NetworkError, httpcore.TimeoutException) as exc:
                error = exc
        raise error or WebFetchError("NETWORK_UNAVAILABLE")

    async def connect_unix_socket(self, *args, **kwargs):
        raise WebFetchError("UNIX_SOCKET_FORBIDDEN")

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


class CoreStream(httpx.AsyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    async def __aiter__(self):
        async for chunk in self.stream:
            yield chunk

    async def aclose(self):
        await self.stream.aclose()


class PublicTransport(httpx.AsyncBaseTransport):
    def __init__(self):
        self.pool = httpcore.AsyncConnectionPool(
            network_backend=PublicNetworkBackend(), max_connections=4
        )

    async def handle_async_request(self, request):
        response = await self.pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
        )
        return httpx.Response(
            response.status,
            headers=response.headers,
            stream=CoreStream(response.stream),
            extensions=response.extensions,
        )

    async def aclose(self):
        await self.pool.aclose()


class PublicFetcher:
    def __init__(self, transport=None):
        self.client = httpx.AsyncClient(
            transport=transport or PublicTransport(),
            timeout=settings.web_fetch_timeout_seconds,
            trust_env=False,
            follow_redirects=False,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain",
            },
        )
        self.robots = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.client.aclose()

    async def response(self, url):
        url = public_url(url)
        for _ in range(4):
            async with self.client.stream("GET", url) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    url = public_url(urljoin(url, response.headers.get("location", "")))
                    continue
                if response.status_code != 200:
                    raise WebFetchError(f"HTTP_{response.status_code}")
                mime = response.headers.get("content-type", "").split(";")[0].lower()
                if mime not in {
                    "text/html",
                    "application/xhtml+xml",
                    "text/plain",
                    "application/json",
                    "text/xml",
                    "application/xml",
                }:
                    raise WebFetchError("UNSUPPORTED_CONTENT")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise WebFetchError("PAGE_TOO_LARGE")
                encoding = response.charset_encoding or "utf-8"
                return url, data.decode(encoding, errors="replace")
        raise WebFetchError("TOO_MANY_REDIRECTS")

    async def page(self, url):
        url = public_url(url)
        parts = urlsplit(url)
        origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        if origin not in self.robots:
            try:
                _, body = await self.response(origin + "/robots.txt")
                parser = RobotFileParser()
                parser.parse(body.splitlines())
                self.robots[origin] = parser
            except WebFetchError as exc:
                if str(exc) in {"HTTP_401", "HTTP_403"}:
                    raise WebFetchError("ROBOTS_DENIED") from exc
                if str(exc) not in {"HTTP_404", "HTTP_410"}:
                    raise
                self.robots[origin] = None
        parser = self.robots[origin]
        if parser and not parser.can_fetch(USER_AGENT, url):
            raise WebFetchError("ROBOTS_DISALLOWED")
        return await self.response(url)
