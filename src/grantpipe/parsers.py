"""Source adapters and HTML parsers with selector fallbacks and failure reporting."""

from __future__ import annotations

from abc import ABC, abstractmethod
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from grantpipe.models import ParsedGrant, ParseFailure, RawPage


def _clean_text(node: Tag | None) -> str | None:
    if node is None:
        return None
    # Remove script/style elements so scripts are never treated as content
    for bad in node.find_all(["script", "style", "noscript"]):
        bad.decompose()
    text = " ".join(node.get_text(" ", strip=True).split())
    return text if text else None


class SourceAdapter(ABC):
    """Interface for a grant listing source."""

    name: str
    seed_urls: list[str]

    @abstractmethod
    def parse_page(self, page: RawPage) -> tuple[list[ParsedGrant], list[ParseFailure], list[str]]:
        """Return (parsed_grants, parse_failures, next_page_urls)."""


class CivicGrantsAdapter(SourceAdapter):
    """Parser for civic-grants.fixture.local (card-based layout)."""

    name = "civic_grants"
    seed_urls = ["https://civic-grants.fixture.local/"]

    def parse_page(self, page: RawPage) -> tuple[list[ParsedGrant], list[ParseFailure], list[str]]:
        soup = BeautifulSoup(page.html, "lxml")
        cards = soup.select("article.grant-card") or soup.select("div.grant-card")
        if not cards:
            return (
                [],
                [
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason="Layout mismatch: no grant-card elements found",
                        selector_tried="article.grant-card, div.grant-card",
                        snippet=page.html[:200],
                    )
                ],
                [],
            )

        grants: list[ParsedGrant] = []
        failures: list[ParseFailure] = []
        for idx, card in enumerate(cards):
            link = card.select_one("h2.grant-title a") or card.select_one("h3 a") or card.find("a")
            if link is None or not link.get("href"):
                failures.append(
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason=f"Card #{idx} missing title link",
                        selector_tried="h2.grant-title a, h3 a, a",
                        snippet=str(card)[:150],
                    )
                )
                continue
            title = _clean_text(link)
            source_url = urljoin(page.url, str(link["href"]))
            funder = _clean_text(card.select_one("span.funder") or card.select_one(".agency"))
            description = _clean_text(card.select_one("p.summary") or card.select_one(".desc"))

            meta: dict[str, str] = {}
            for dt in card.select("dl.grant-meta dt"):
                dd = dt.find_next_sibling("dd")
                key = (_clean_text(dt) or "").lower()
                val = _clean_text(dd) or ""
                if key:
                    meta[key] = val

            elig = [x.strip() for x in meta.get("eligibility", "").split(",") if x.strip()]
            cats = [x.strip() for x in meta.get("categories", "").split(",") if x.strip()]
            grants.append(
                ParsedGrant(
                    source=self.name,
                    source_url=source_url,
                    fetched_at=page.fetched_at,
                    content_hash=page.content_hash,
                    title=title,
                    funder=funder,
                    description=description,
                    amount_raw=meta.get("award"),
                    deadline_raw=meta.get("deadline"),
                    posted_date_raw=meta.get("posted"),
                    eligibility_tags=elig,
                    region=meta.get("region"),
                    categories=cats,
                )
            )

        next_urls: list[str] = []
        next_link = soup.select_one("a.next-page")
        if next_link and next_link.get("href"):
            next_urls.append(urljoin(page.url, str(next_link["href"])))
        return grants, failures, next_urls


class EuroHorizonAdapter(SourceAdapter):
    """Parser for euro-horizon.fixture.local (table-based layout)."""

    name = "euro_horizon"
    seed_urls = ["https://euro-horizon.fixture.local/"]

    def parse_page(self, page: RawPage) -> tuple[list[ParsedGrant], list[ParseFailure], list[str]]:
        soup = BeautifulSoup(page.html, "lxml")
        rows = soup.select("table#funding-table tbody tr") or soup.select("tr[data-grant-row]")
        if not rows:
            return (
                [],
                [
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason="Layout mismatch: no funding-table rows found",
                        selector_tried="table#funding-table tbody tr, tr[data-grant-row]",
                        snippet=page.html[:200],
                    )
                ],
                [],
            )

        grants: list[ParsedGrant] = []
        failures: list[ParseFailure] = []
        for idx, row in enumerate(rows):
            cells = row.find_all("td")
            if len(cells) < 5:
                failures.append(
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason=f"Row #{idx} has insufficient columns ({len(cells)})",
                        selector_tried="td",
                        snippet=str(row)[:150],
                    )
                )
                continue
            link = cells[0].find("a")
            if link is None or not link.get("href"):
                failures.append(
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason=f"Row #{idx} missing link in first cell",
                        selector_tried="td:first-child a",
                        snippet=str(cells[0])[:150],
                    )
                )
                continue

            title = _clean_text(link)
            source_url = urljoin(page.url, str(link["href"]))
            funder = _clean_text(row.select_one("td.agency") or cells[1])
            amount_raw = _clean_text(row.select_one("td.budget") or cells[2])
            deadline_raw = _clean_text(row.select_one("td.deadline") or cells[3])
            posted_raw = _clean_text(row.select_one("td.posted") or cells[4])
            region = _clean_text(
                row.select_one("td.region") or (cells[5] if len(cells) > 5 else None)
            )
            cats_raw = _clean_text(
                row.select_one("td.categories") or (cells[6] if len(cells) > 6 else None)
            )
            cats = [x.strip() for x in (cats_raw or "").split(",") if x.strip()]

            grants.append(
                ParsedGrant(
                    source=self.name,
                    source_url=source_url,
                    fetched_at=page.fetched_at,
                    content_hash=page.content_hash,
                    title=title,
                    funder=funder,
                    description="",
                    amount_raw=amount_raw,
                    deadline_raw=deadline_raw,
                    posted_date_raw=posted_raw,
                    region=region,
                    categories=cats,
                )
            )
        return grants, failures, []


class NordicResearchAdapter(SourceAdapter):
    """Parser for nordic-research.fixture.local (semantic section + data-* layout)."""

    name = "nordic_research"
    seed_urls = ["https://nordic-research.fixture.local/calls/index.html"]

    def parse_page(self, page: RawPage) -> tuple[list[ParsedGrant], list[ParseFailure], list[str]]:
        soup = BeautifulSoup(page.html, "lxml")
        items = soup.select("section.opportunity-item") or soup.select("div.opportunity-item")
        if not items:
            return (
                [],
                [
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason="Layout mismatch: no opportunity-item sections found",
                        selector_tried="section.opportunity-item, div.opportunity-item",
                        snippet=page.html[:200],
                    )
                ],
                [],
            )

        grants: list[ParsedGrant] = []
        failures: list[ParseFailure] = []
        for idx, item in enumerate(items):
            link = item.select_one("h3 a") or item.select_one("h2 a") or item.find("a")
            if link is None or not link.get("href"):
                failures.append(
                    ParseFailure(
                        source=self.name,
                        url=page.url,
                        reason=f"Opportunity #{idx} missing link",
                        selector_tried="h3 a, h2 a, a",
                        snippet=str(item)[:150],
                    )
                )
                continue
            title = _clean_text(link)
            source_url = urljoin(page.url, str(link["href"]))
            funder = str(item.get("data-funder") or "").strip() or _clean_text(
                item.select_one(".funder")
            )
            currency_hint = str(item.get("data-currency") or "").strip() or None
            description = _clean_text(item.select_one("div.desc") or item.select_one("p"))
            amount_raw = _clean_text(item.select_one("div.funding-range"))
            posted_raw = _clean_text(item.select_one("span.posted-at"))
            deadline_raw = _clean_text(item.select_one("span.closes-at"))
            region = _clean_text(item.select_one("div.geo"))
            elig = [t for li in item.select("ul.tags li") if (t := _clean_text(li))]
            cats = [t for li in item.select("ul.topics li") if (t := _clean_text(li))]

            grants.append(
                ParsedGrant(
                    source=self.name,
                    source_url=source_url,
                    fetched_at=page.fetched_at,
                    content_hash=page.content_hash,
                    title=title,
                    funder=funder,
                    description=description,
                    amount_raw=amount_raw,
                    currency_hint=currency_hint,
                    deadline_raw=deadline_raw,
                    posted_date_raw=posted_raw,
                    eligibility_tags=elig,
                    region=region,
                    categories=cats,
                )
            )
        return grants, failures, []


def get_default_adapters() -> dict[str, SourceAdapter]:
    adapters: list[SourceAdapter] = [
        CivicGrantsAdapter(),
        EuroHorizonAdapter(),
        NordicResearchAdapter(),
    ]
    return {a.name: a for a in adapters}
