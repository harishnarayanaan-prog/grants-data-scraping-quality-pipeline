"""Polite, safety-hardened HTTP fetcher for GrantPipe."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from grantpipe.fixtures import FIXTURE_DOMAINS
from grantpipe.models import RawPage

logger = logging.getLogger("grantpipe.fetcher")

DEFAULT_USER_AGENT = "GrantPipe/0.1 (+https://example.org/grantpipe-bot; offline-fixture-mode)"
DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB
ALLOWED_HTML_TYPES = ("text/html", "application/xhtml+xml")


class FetchSecurityError(ValueError):
    """Raised when a URL violates domain allowlist or SSRF/private-IP rules."""


class RobotsDisallowedError(PermissionError):
    """Raised when robots.txt disallows fetching the target path."""


class ResponseValidationError(ValueError):
    """Raised when response fails content-type or size limits."""


def _is_private_or_loopback_host(
    hostname: str,
    *,
    allow_test_fixtures: bool = True,
    allow_loopback_test: bool = False,
) -> bool:
    host = hostname.lower().rstrip(".")
    if allow_test_fixtures and host in FIXTURE_DOMAINS:
        return False
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return not (allow_loopback_test and host == "localhost")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if allow_loopback_test and ip.is_loopback:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


class PoliteFetcher:
    """HTTP fetcher enforcing robots.txt, rate limits, retries, ETags, and SSRF guards."""

    def __init__(
        self,
        *,
        allowed_domains: set[str] | tuple[str, ...] = FIXTURE_DOMAINS,
        user_agent: str = DEFAULT_USER_AGENT,
        min_delay_seconds: float = 0.1,
        max_bytes: int = DEFAULT_MAX_BYTES,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        allow_test_fixtures: bool = True,
        allow_loopback_test: bool = False,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.allowed_domains = {d.lower() for d in allowed_domains}
        self.user_agent = user_agent
        self.min_delay_seconds = min_delay_seconds
        self.max_bytes = max_bytes
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.allow_test_fixtures = allow_test_fixtures
        self.allow_loopback_test = allow_loopback_test
        self.clock = clock
        self.sleeper = sleeper
        self.jitter_fn = jitter_fn

        self._robots_cache: dict[str, RobotFileParser] = {}
        self._last_request_at: dict[str, float] = {}
        self._client = httpx.Client(
            transport=transport,
            timeout=timeout_seconds,
            follow_redirects=False,
            headers={"User-Agent": user_agent},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteFetcher:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise FetchSecurityError(f"Unsupported URL scheme: {parsed.scheme!r}")
        if not parsed.hostname:
            raise FetchSecurityError("URL missing hostname")
        host = parsed.hostname.lower()
        if _is_private_or_loopback_host(
            host,
            allow_test_fixtures=self.allow_test_fixtures,
            allow_loopback_test=self.allow_loopback_test,
        ):
            raise FetchSecurityError(f"Refusing private/loopback host: {host}")
        if host not in self.allowed_domains:
            raise FetchSecurityError(f"Domain {host!r} is not in allowlist")
        return host

    def _apply_rate_limit(self, host: str, delay_seconds: float) -> None:
        last = self._last_request_at.get(host)
        if last is not None:
            elapsed = self.clock() - last
            wait = delay_seconds - elapsed
            if wait > 0:
                self.sleeper(wait)
        self._last_request_at[host] = self.clock()

    def _get_robots(self, scheme: str, host: str) -> RobotFileParser:
        origin = f"{scheme}://{host}"
        if origin in self._robots_cache:
            return self._robots_cache[origin]
        parser = RobotFileParser()
        robots_url = f"{origin}/robots.txt"
        self._apply_rate_limit(host, self.min_delay_seconds)
        try:
            resp = self._client.get(robots_url)
            if resp.status_code == 200:
                parser.parse(resp.text.splitlines())
            else:
                parser.allow_all = True
        except httpx.HTTPError:
            parser.allow_all = True
        self._robots_cache[origin] = parser
        return parser

    def _request_with_retry(
        self, url: str, headers: dict[str, str], host: str, delay_seconds: float
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._apply_rate_limit(host, delay_seconds)
            try:
                resp = self._client.get(url, headers=headers)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    backoff = self.backoff_base * (2**attempt) + self.jitter_fn(0.0, 0.25)
                    self.sleeper(backoff)
                    continue
                return resp
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    backoff = self.backoff_base * (2**attempt) + self.jitter_fn(0.0, 0.25)
                    self.sleeper(backoff)
                    continue
                raise
        raise RuntimeError(f"Exhausted retries for {url}") from last_exc

    def fetch(
        self,
        source: str,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> RawPage:
        host = self.validate_url(url)
        parsed = urlparse(url)
        robots = self._get_robots(parsed.scheme, host)
        if not robots.can_fetch(self.user_agent, url):
            raise RobotsDisallowedError(f"robots.txt disallows {url}")

        crawl_delay = robots.crawl_delay(self.user_agent)
        delay_seconds = max(self.min_delay_seconds, float(crawl_delay or 0.0))

        req_headers: dict[str, str] = {}
        if etag:
            req_headers["If-None-Match"] = etag
        if last_modified:
            req_headers["If-Modified-Since"] = last_modified

        resp = self._request_with_retry(url, req_headers, host, delay_seconds)
        now = datetime.now(UTC)

        if resp.status_code == 304:
            return RawPage(
                source=source,
                url=url,
                status_code=304,
                content_type="text/html",
                html="",
                content_hash="",
                fetched_at=now,
                etag=resp.headers.get("ETag", etag),
                last_modified=resp.headers.get("Last-Modified", last_modified),
                not_modified=True,
            )

        resp.raise_for_status()

        content_length = resp.headers.get("Content-Length")
        if content_length is not None and int(content_length) > self.max_bytes:
            raise ResponseValidationError(
                f"Response Content-Length {content_length} exceeds limit {self.max_bytes}"
            )
        raw_bytes = resp.content
        if len(raw_bytes) > self.max_bytes:
            raise ResponseValidationError(
                f"Response body size {len(raw_bytes)} exceeds limit {self.max_bytes}"
            )

        ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype not in ALLOWED_HTML_TYPES:
            raise ResponseValidationError(f"Disallowed content-type: {ctype!r}")

        html = resp.text
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        return RawPage(
            source=source,
            url=url,
            status_code=resp.status_code,
            content_type=ctype,
            html=html,
            content_hash=content_hash,
            fetched_at=now,
            etag=resp.headers.get("ETag"),
            last_modified=resp.headers.get("Last-Modified"),
            not_modified=False,
        )
