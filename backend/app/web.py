"""Outbound web access for web_search and http_post, always through the egress proxy."""
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import httpx

from .config import settings

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MiniMuse/1.0"
MAX_RESPONSE_BYTES = 256_000
_CONTENT_TYPE = re.compile(r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+(?:\s*;\s*[A-Za-z0-9-]+=[^;\r\n]+)?$")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=30,
        proxy=settings.egress_proxy or None,
        trust_env=False,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )


async def read_capped(response: httpx.Response, limit: int = MAX_RESPONSE_BYTES) -> tuple[str, bool]:
    """Read at most `limit` bytes from a streamed response; never buffer an unbounded body."""
    chunks: list[bytes] = []
    total = 0
    truncated = False
    async for chunk in response.aiter_bytes():
        remaining = limit - total
        if remaining <= 0:
            truncated = True
            break
        if len(chunk) > remaining:
            chunks.append(chunk[:remaining])
            truncated = True
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks).decode(errors="replace"), truncated


class _Results(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict] = []
        self._field = ""
        self._tag = ""

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            href = attributes.get("href") or ""
            target = parse_qs(urlparse(href).query).get("uddg", [href])[0]
            self.results.append({"title": "", "url": target, "snippet": ""})
            self._field, self._tag = "title", tag
        elif "result__snippet" in classes and self.results:
            self._field, self._tag = "snippet", tag

    def handle_endtag(self, tag):
        if tag == self._tag:
            self._field = self._tag = ""

    def handle_data(self, data):
        if self._field:
            self.results[-1][self._field] += data


def parse_results(html: str) -> list[dict]:
    parser = _Results()
    parser.feed(html)
    return parser.results[:8]


async def search(query: str) -> str:
    async with _client() as client:
        async with client.stream(
            "POST", "https://html.duckduckgo.com/html/", data={"q": query}
        ) as response:
            text, _ = await read_capped(response)
            status = response.status_code
    results = parse_results(text) if status == 200 else []
    if not results:
        return (
            f"No results parsed (HTTP {status}). The search page may be rate limiting; "
            "try browse_read on a specific site instead."
        )
    return "\n\n".join(f"{r['title']}\n{r['url']}\n{r['snippet']}" for r in results)


async def post(url: str, body: str, content_type: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username:
        raise ValueError("Only plain public http and https URLs are allowed")
    if not _CONTENT_TYPE.fullmatch(content_type.strip()):
        raise ValueError("Invalid Content-Type header")
    async with _client() as client:
        async with client.stream(
            "POST", url, content=body.encode(), headers={"Content-Type": content_type.strip()}
        ) as response:
            text, truncated = await read_capped(response)
            status = response.status_code
    suffix = "\n[response truncated]" if truncated else ""
    return f"HTTP {status}\n{text[:8000]}{suffix}"
