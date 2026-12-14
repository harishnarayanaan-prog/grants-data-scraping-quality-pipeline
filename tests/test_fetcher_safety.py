"""Safety and politeness tests for PoliteFetcher (offline MockTransport + fake clock/sleeper)."""

from __future__ import annotations

import logging

import httpx
import pytest

from grantpipe.fetcher import (
    FetchSecurityError,
    PoliteFetcher,
    ResponseValidationError,
    RobotsDisallowedError,
)
from grantpipe.fixtures import FixtureRegistry


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("https://evil.example.org/grants", id="non_allowlisted_domain"),
        pytest.param("https://127.0.0.1/grants", id="loopback_ipv4"),
        pytest.param("https://10.0.0.5/grants", id="private_10_net"),
        pytest.param("https://192.168.1.10/grants", id="private_192_168"),
        pytest.param("https://169.254.169.254/latest/meta-data", id="link_local_metadata"),
        pytest.param("https://[::1]/grants", id="loopback_ipv6"),
        pytest.param("https://localhost/grants", id="localhost"),
        pytest.param("file:///etc/passwd", id="file_scheme"),
    ],
)
def test_refuses_non_allowlisted_and_private_urls(url: str) -> None:
    reg = FixtureRegistry.default()
    with PoliteFetcher(transport=reg.build_transport()) as fetcher:
        with pytest.raises(FetchSecurityError):
            fetcher.fetch("test", url)


def test_robots_disallow_respected() -> None:
    reg = FixtureRegistry.default()
    clock = FakeClock()
    with PoliteFetcher(
        transport=reg.build_transport(), clock=clock, sleeper=clock.sleep
    ) as fetcher:
        with pytest.raises(RobotsDisallowedError):
            fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/private/secret")


def test_crawl_delay_respected_with_fake_clock() -> None:
    reg = FixtureRegistry.default()
    clock = FakeClock()
    with PoliteFetcher(
        transport=reg.build_transport(),
        min_delay_seconds=0.1,
        clock=clock,
        sleeper=clock.sleep,
    ) as fetcher:
        fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/")
        fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/page/2")
    # civic-grants robots.txt specifies Crawl-delay: 0.5
    assert any(s >= 0.5 for s in clock.sleeps)


def test_retry_exponential_backoff_with_fake_sleeper() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nAllow: /", headers={"Content-Type": "text/plain"}
            )
        attempts += 1
        if attempts < 3:
            return httpx.Response(
                503, text="Service Unavailable", headers={"Content-Type": "text/html"}
            )
        return httpx.Response(
            200, text="<html><body>OK</body></html>", headers={"Content-Type": "text/html"}
        )

    clock = FakeClock()
    with PoliteFetcher(
        transport=httpx.MockTransport(handler),
        min_delay_seconds=0.0,
        max_retries=2,
        backoff_base=0.5,
        clock=clock,
        sleeper=clock.sleep,
        jitter_fn=lambda a, b: 0.0,
    ) as fetcher:
        page = fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/")
    assert attempts == 3
    assert page.status_code == 200
    assert clock.sleeps == [0.5, 1.0]


@pytest.mark.parametrize(
    "headers,body",
    [
        pytest.param(
            {"Content-Type": "application/json"},
            '{"ok": true}',
            id="wrong_content_type_json",
        ),
        pytest.param(
            {"Content-Type": "text/html", "Content-Length": "9999999"},
            "<html></html>",
            id="oversized_content_length",
        ),
        pytest.param(
            {"Content-Type": "text/html"},
            "x" * 2048,
            id="oversized_body",
        ),
    ],
)
def test_rejects_oversized_or_wrong_content_type(headers: dict[str, str], body: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nAllow: /", headers={"Content-Type": "text/plain"}
            )
        return httpx.Response(200, text=body, headers=headers)

    clock = FakeClock()
    with PoliteFetcher(
        transport=httpx.MockTransport(handler),
        max_bytes=512,
        min_delay_seconds=0.0,
        clock=clock,
        sleeper=clock.sleep,
    ) as fetcher:
        with pytest.raises(ResponseValidationError):
            fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/")


def test_conditional_etag_304_and_no_secret_logs(caplog: pytest.LogCaptureFixture) -> None:
    reg = FixtureRegistry.default()
    clock = FakeClock()
    with caplog.at_level(logging.DEBUG):
        with PoliteFetcher(
            transport=reg.build_transport(),
            min_delay_seconds=0.0,
            clock=clock,
            sleeper=clock.sleep,
        ) as fetcher:
            first = fetcher.fetch("civic_grants", "https://civic-grants.fixture.local/")
            assert not first.not_modified
            assert first.etag is not None
            second = fetcher.fetch(
                "civic_grants", "https://civic-grants.fixture.local/", etag=first.etag
            )
            assert second.not_modified
            assert second.status_code == 304
    for rec in caplog.records:
        assert "Cookie" not in rec.getMessage()
        assert "Authorization" not in rec.getMessage()
