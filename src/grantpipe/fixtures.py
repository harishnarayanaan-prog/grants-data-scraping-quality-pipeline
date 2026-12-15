"""Synthetic offline fixture sites for GrantPipe.

All fixture data is 100% synthetic and labelled as such.
No real-world personal contact data is included.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

FIXTURE_DOMAINS = (
    "civic-grants.fixture.local",
    "euro-horizon.fixture.local",
    "nordic-research.fixture.local",
)

# Synthetic HTML pages for 3 distinct site layouts
_CIVIC_ROBOTS = """User-agent: *
Crawl-delay: 1
Disallow: /private/
Disallow: /admin
"""

_EURO_ROBOTS = """User-agent: *
Crawl-delay: 1
Disallow: /internal/
"""

_NORDIC_ROBOTS = """User-agent: *
Disallow: /drafts/
"""

_CIVIC_PAGE_1 = """<!DOCTYPE html>
<html lang="en">
<head><title>Civic Grants Portal (Synthetic Fixture)</title></head>
<body>
  <main>
    <article class="grant-card" data-id="cg-001">
      <h2 class="grant-title"><a href="/grants/urban-canopy-2027?utm_source=home">Urban Canopy &amp; Café Shade Initiative — Montréal</a></h2>
      <span class="funder">Civic Green Foundation</span>
      <p class="summary">Funding for municipal tree planting and urban cooling. <script>window.__xss=1;</script></p>
      <dl class="grant-meta">
        <dt>Award</dt><dd>Up to $50,000</dd>
        <dt>Deadline</dt><dd>2027-06-30</dd>
        <dt>Posted</dt><dd>2026-11-01</dd>
        <dt>Region</dt><dd>North America</dd>
        <dt>Eligibility</dt><dd>Nonprofit, Municipality</dd>
        <dt>Categories</dt><dd>Climate, Urban</dd>
      </dl>
    </article>
    <article class="grant-card" data-id="cg-002">
      <h2 class="grant-title"><a href="grants/clean-water-sensors#top">Rural Clean Water Sensor Network</a></h2>
      <span class="funder">Civic Green Foundation</span>
      <p class="summary">Open hardware water quality monitoring. &lt;img src=x onerror=alert(1)&gt;</p>
      <dl class="grant-meta">
        <dt>Award</dt><dd>$15,000 - $40,000</dd>
        <dt>Deadline</dt><dd>Rolling</dd>
        <dt>Posted</dt><dd>2026-10-15</dd>
        <dt>Region</dt><dd>North America</dd>
        <dt>Eligibility</dt><dd>Research, Nonprofit</dd>
        <dt>Categories</dt><dd>Water, Infrastructure</dd>
      </dl>
    </article>
    <nav class="pagination">
      <a class="next-page" href="/page/2">Next</a>
    </nav>
  </main>
</body>
</html>
"""

_CIVIC_PAGE_2 = """<!DOCTYPE html>
<html lang="en">
<head><title>Civic Grants Portal - Page 2 (Synthetic Fixture)</title></head>
<body>
  <main>
    <article class="grant-card" data-id="cg-003">
      <h2 class="grant-title"><a href="/grants/expired-transit-2020">Legacy Transit Electrification Pilot</a></h2>
      <span class="funder">Metro Mobility Trust</span>
      <p class="summary">Historical expired grant fixture for staleness validation.</p>
      <dl class="grant-meta">
        <dt>Award</dt><dd>Varies</dd>
        <dt>Deadline</dt><dd>2020-01-15</dd>
        <dt>Posted</dt><dd>2019-10-01</dd>
        <dt>Region</dt><dd>US</dd>
        <dt>Eligibility</dt><dd>Municipality</dd>
        <dt>Categories</dt><dd>Transit</dd>
      </dl>
    </article>
  </main>
</body>
</html>
"""

_EURO_PAGE_1 = """<!DOCTYPE html>
<html lang="en">
<head><title>Euro Horizon Funding Table (Synthetic Fixture)</title></head>
<body>
  <table id="funding-table">
    <thead>
      <tr><th>Title</th><th>Agency</th><th>Budget</th><th>Deadline</th><th>Posted</th><th>Region</th><th>Categories</th></tr>
    </thead>
    <tbody>
      <tr data-grant-row="eh-001">
        <td><a href="/calls/eu-battery-recycling">Circular Battery Recycling &amp; Storage</a></td>
        <td class="agency">Euro Horizon Directorate</td>
        <td class="budget">10k-25k EUR</td>
        <td class="deadline">15/03/2027</td>
        <td class="posted">01/11/2026</td>
        <td class="region">EU</td>
        <td class="categories">Energy, Circular Economy</td>
      </tr>
      <tr data-grant-row="eh-002">
        <td><a href="https://civic-grants.fixture.local/grants/urban-canopy-2027?fbclid=123">Urban Canopy and Cafe Shade Initiative - Montreal</a></td>
        <td class="agency">Civic Green Foundation</td>
        <td class="budget">Up to $50,000</td>
        <td class="deadline">2027-06-30</td>
        <td class="posted">2026-11-01</td>
        <td class="region">North America</td>
        <td class="categories">Climate</td>
      </tr>
      <tr data-grant-row="eh-003-malformed">
        <td><a href="/calls/malformed-entry">Malformed Entry Missing Budget<td>
        <td class="agency">Euro Horizon Directorate</td>
        <td class="budget"></td>
        <td class="deadline">March 30, 2027</td>
        <td class="posted">2026-11-10</td>
        <td class="region">EU</td>
        <td class="categories">Digital</td>
      </tr>
    </tbody>
  </table>
</body>
</html>
"""

_NORDIC_PAGE_1 = """<!DOCTYPE html>
<html lang="en">
<head><title>Nordic Research Calls (Synthetic Fixture)</title></head>
<body>
  <div class="calls-container">
    <section class="opportunity-item" data-funder="Nordic Science Council" data-currency="USD">
      <h3><a href="../grants/nordic-marine-2027">Århus Marine Biodiversity Observatory</a></h3>
      <div class="desc">Cross-border Baltic &amp; North Sea ecological monitoring.</div>
      <div class="funding-range">25,000 - 100,000 USD</div>
      <div class="dates">
        <span class="posted-at">2026-11-05</span>
        <span class="closes-at">2027-09-01</span>
      </div>
      <div class="geo">Nordics</div>
      <ul class="tags"><li>University</li><li>Research</li></ul>
      <ul class="topics"><li>Marine</li><li>Biodiversity</li></ul>
    </section>
    <section class="opportunity-item" data-funder="Nordic Science Council" data-currency="EUR">
      <h3><a href="/grants/invalid-bounds-2027">Invalid Amount Bounds Test Grant</a></h3>
      <div class="desc">Synthetic invalid record where min exceeds max for quarantine testing.</div>
      <div class="funding-range">80,000 - 20,000 EUR</div>
      <div class="dates">
        <span class="posted-at">2026-11-05</span>
        <span class="closes-at">2027-08-01</span>
      </div>
      <div class="geo">Nordics</div>
      <ul class="tags"><li>Research</li></ul>
      <ul class="topics"><li>Testing</li></ul>
    </section>
  </div>
</body>
</html>
"""


@dataclass
class FixtureSiteRoute:
    status_code: int = 200
    body: str = ""
    content_type: str = "text/html; charset=utf-8"
    etag: str | None = None
    last_modified: str | None = None

    def computed_etag(self) -> str:
        if self.etag:
            return self.etag
        digest = hashlib.sha256(self.body.encode("utf-8")).hexdigest()[:16]
        return f'"{digest}"'


@dataclass
class FixtureRegistry:
    """In-memory synthetic HTTP fixture server backed by httpx.MockTransport."""

    routes: dict[str, FixtureSiteRoute] = field(default_factory=dict)
    request_counts: dict[str, int] = field(default_factory=dict)
    on_request: Callable[[httpx.Request], httpx.Response | None] | None = None

    @classmethod
    def default(cls) -> FixtureRegistry:
        routes = {
            "https://civic-grants.fixture.local/robots.txt": FixtureSiteRoute(
                body=_CIVIC_ROBOTS, content_type="text/plain; charset=utf-8"
            ),
            "https://civic-grants.fixture.local/": FixtureSiteRoute(body=_CIVIC_PAGE_1),
            "https://civic-grants.fixture.local/page/2": FixtureSiteRoute(body=_CIVIC_PAGE_2),
            "https://civic-grants.fixture.local/private/secret": FixtureSiteRoute(
                body="<html><body>Restricted</body></html>"
            ),
            "https://euro-horizon.fixture.local/robots.txt": FixtureSiteRoute(
                body=_EURO_ROBOTS, content_type="text/plain; charset=utf-8"
            ),
            "https://euro-horizon.fixture.local/": FixtureSiteRoute(body=_EURO_PAGE_1),
            "https://nordic-research.fixture.local/robots.txt": FixtureSiteRoute(
                body=_NORDIC_ROBOTS, content_type="text/plain; charset=utf-8"
            ),
            "https://nordic-research.fixture.local/calls/index.html": FixtureSiteRoute(
                body=_NORDIC_PAGE_1
            ),
        }
        return cls(routes=routes)

    def build_transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.request_counts[url] = self.request_counts.get(url, 0) + 1
            if self.on_request is not None:
                custom = self.on_request(request)
                if custom is not None:
                    return custom
            route = self.routes.get(url)
            if route is None:
                return httpx.Response(
                    404,
                    text="Not Found",
                    headers={"Content-Type": "text/plain; charset=utf-8"},
                )
            etag = route.computed_etag()
            if_none_match = request.headers.get("If-None-Match")
            if if_none_match and if_none_match == etag:
                return httpx.Response(304, headers={"ETag": etag})
            headers = {
                "Content-Type": route.content_type,
                "ETag": etag,
            }
            if route.last_modified:
                headers["Last-Modified"] = route.last_modified
            return httpx.Response(route.status_code, text=route.body, headers=headers)

        return httpx.MockTransport(handler)


TRICKY_FIXTURE_PAGES: dict[str, str] = {
    "https://tricky-nested.fixture.local/page/1": """<!DOCTYPE html>
<html><body>
  <table class="outer-grants">
    <tr class="grant-row">
      <td>
        <a href="/grants/coastal-resilience">Coastal Resilience Fund</a>
        <table class="inner-meta">
          <tr><th>Funder</th><td>Oceanic Trust</td></tr>
          <tr><th>Award</th><td>$75,000</td></tr>
          <tr><th>Deadline</th><td>2027-03-15</td></tr>
        </table>
      </td>
    </tr>
    <tr class="grant-row">
      <td>
        <a href="/grants/unlabeled-grid">Microgrid Unlabeled Grant</a>
        <table class="inner-meta">
          <tr><td>Energy Foundation</td><td>EUR 40,000</td><td>2027-05-01</td></tr>
        </table>
      </td>
    </tr>
  </table>
  <nav><a rel="next" href="/page/2">Next</a></nav>
</body></html>
""",
    "https://tricky-jsonld.fixture.local/calls": """<!DOCTYPE html>
<html><head>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "MonetaryGrant", "name": "JSON-LD Clean Air Fellowship", "url": "/grants/clean-air", "funder": {"@type": "Organization", "name": "Nordic Air Council"}, "amount": {"value": 60000, "currency": "EUR"}, "applicationDeadline": "2027-08-20"}
</script>
</head><body>
  <div class="fallback-card">
    <a href="/grants/fallback-solar">Solar Storage Fallback</a>
    <span class="funder">Solar Alliance</span>
  </div>
</body></html>
""",
    "https://tricky-missing.fixture.local/list": """<!DOCTYPE html>
<html><body>
  <div class="card">
    <a href="/grants/bio-data">Open Bio Data Grant</a>
    <span>Bio Trust</span>
    <span class="deadline">2027-09-10</span>
  </div>
  <div class="card">
    <span class="title-no-link">Broken Card Without Link</span>
    <span class="funder">Unknown Funder</span>
  </div>
</body></html>
""",
}
