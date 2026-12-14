# Scraping Ethics & Safety Policy

## Offline-First Default
- **Default mode never touches the real internet.** All default runs, tests, and evaluations use 100% synthetic local HTML fixture sites (`civic-grants.fixture.local`, `euro-horizon.fixture.local`, `nordic-research.fixture.local`) served via `httpx.MockTransport`.
- Live scraping is **disabled by default** (`Not verified`). Any future live adapter may be added **only** for a source whose `robots.txt` and Terms of Use explicitly permit automated access (preferring official public APIs or open-data downloads over HTML scraping).

## Fetcher Safety Controls (`grantpipe/fetcher.py`)
1. **Descriptive User-Agent**: Identifies itself via `GrantPipe/0.1 (+https://example.org/grantpipe-bot; offline-fixture-mode)`.
2. **`robots.txt` Compliance**: Parses `robots.txt` per origin and enforces both `Disallow` rules and `Crawl-delay`.
3. **Rate Limiting & Retries**: Per-host rate limiting (using injectable clock/sleeper so tests never sleep) and exponential backoff with jitter on `429` and `5xx` responses.
4. **Conditional Requests**: Sends `If-None-Match` (ETag) and `If-Modified-Since` on incremental runs to avoid re-downloading unchanged pages.
5. **Size, Timeout & Content-Type Limits**: Rejects responses exceeding `max_bytes` (default 2 MiB), enforces request timeouts, and accepts only `text/html` or `application/xhtml+xml` for listing pages.
6. **Domain Allowlist & SSRF Protection**: Refuses non-allowlisted domains and private/loopback/link-local/reserved IP addresses (except the explicit test-mode allowance for synthetic `*.fixture.local` domains).
7. **Untrusted Content Handling**: HTML is parsed strictly as data using `BeautifulSoup` (`lxml`); `<script>`, `<style>`, and `<noscript>` tags are decomposed and never executed.
8. **Privacy & Secrets**: No personal contact data (personal emails or individual phone numbers) is stored; only organisation-level grant fields are extracted. Secrets and cookies are never logged.
9. **No Circumvention**: Never scrapes login-walled or paywalled content, and never bypasses CAPTCHAs or anti-bot blocks.
