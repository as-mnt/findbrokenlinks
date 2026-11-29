from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import secrets
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

import httpx

from findbrokenlinks.checks import REGISTRY as CHECK_REGISTRY  # noqa: F401 — registry side effect
from findbrokenlinks.checks.base import Check, CheckContext, active_checks
from findbrokenlinks.checks.soft_404_pattern import load_patterns
from findbrokenlinks.checks.soft_404_probe import (
    Soft404ProbeCheck,
    baseline_from_fetch,
    body_matches,
    content_comparison_off,
)
from findbrokenlinks.config import Config
from findbrokenlinks.extractors.html import HTMLExtractor
from findbrokenlinks.fetcher import Fetcher
from findbrokenlinks.models import FetchResult, Finding, LinkRef
from findbrokenlinks.rate_limiter import NoopLimiter, TokenBucket
from findbrokenlinks.robots import RobotsCache
from findbrokenlinks.scope import Scope, host_of, normalize_url

log = logging.getLogger("findbrokenlinks")

FindingCallback = Callable[[Finding], None]


def _is_html_content_type(ct: str | None) -> bool:
    """True if we should hand the body to HTMLExtractor.

    Three cases get the body parsed:

    - ``text/html`` and ``application/xhtml+xml`` — obvious.
    - Missing/empty content_type — treated as "maybe HTML" so a misconfigured
      server that forgot the header still gets crawled.
    - ``text/plain`` — kept in sync with ``Fetcher._TEXT_TYPES``: some
      sites serve real HTML as plain text, and the body also feeds the
      soft-404 pattern check. For a truly plain-text response bs4 finds
      no tags, so accepting it costs nothing.

    Explicit JavaScript / CSS / JSON / XML responses are refused — bs4
    would happily parse JS string literals like ``'<img src="'+png+'"/>'``
    into fake findings.
    """
    if not ct:
        return True
    ct = ct.lower()
    return ct.startswith(("text/html", "application/xhtml", "text/plain"))


async def crawl(
    config: Config,
    on_finding: FindingCallback | None = None,
    internal_errors: list[str] | None = None,
) -> list[Finding]:
    """Crawl the site and return all findings.

    If ``on_finding`` is provided, it is called for each finding as it is
    produced — enabling incremental report writing during the crawl.

    A bug while processing one URL (or in ``on_finding``) does not stop the
    crawl: it is logged and the crawl goes on. If ``internal_errors`` is given,
    one line per such failure is appended to it, so the caller can tell that
    the findings are incomplete (the CLI exits with code 3).
    """
    seed = normalize_url(config.start_url)
    scope = Scope(seed, config.mode)
    limiter = TokenBucket(config.rate_limit_rps) if config.rate_limit_rps > 0 else NoopLimiter()
    timeout = httpx.Timeout(config.timeout_s)
    limits = httpx.Limits(
        max_connections=max(config.concurrency * 2, 20),
        max_keepalive_connections=config.concurrency,
    )

    async with contextlib.AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx.AsyncClient(
                verify=not config.insecure,
                timeout=timeout,
                limits=limits,
                max_redirects=config.max_redirects,
                http2=True,
            )
        )
        # Verification-disabled fallback for the default incomplete-chain
        # recovery (see Fetcher._fetch). Only needed when the primary client
        # actually verifies — with --insecure it already doesn't, so skip it.
        insecure_client: httpx.AsyncClient | None = None
        if not config.insecure:
            insecure_client = await stack.enter_async_context(
                httpx.AsyncClient(
                    verify=False,
                    timeout=timeout,
                    limits=limits,
                    max_redirects=config.max_redirects,
                    http2=True,
                )
            )
        fetcher = Fetcher(
            client,
            limiter,
            timeout_s=config.timeout_s,
            max_redirects=config.max_redirects,
            user_agent=config.user_agent,
            max_body_bytes=config.max_body_bytes,
            insecure_client=insecure_client,
        )
        robots = (
            None
            if config.ignore_robots
            else RobotsCache(client, config.user_agent)
        )
        ctx = CheckContext(
            config=config,
            base_host=host_of(seed),
            soft404_patterns=load_patterns(config.patterns_path),
        )
        state = _CrawlState(scope, robots, fetcher, ctx, config, on_finding)
        if internal_errors is not None:
            state.internal_errors = internal_errors

        # Synthetic seed LinkRef so seed-page issues surface in findings.
        state.register_link(LinkRef(url=seed, source_page=seed, anchor=None, tag="seed"))

        await state.enqueue(seed, extract=True)

        if config.use_sitemap and config.mode != "page":
            await _seed_from_sitemap(state, seed)

        workers = [
            asyncio.create_task(_worker(state)) for _ in range(max(1, config.concurrency))
        ]
        await state.queue.join()
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

        return state.findings


class _CrawlState:
    def __init__(
        self,
        scope: Scope,
        robots: RobotsCache | None,
        fetcher: Fetcher,
        ctx: CheckContext,
        config: Config,
        on_finding: FindingCallback | None,
    ) -> None:
        self.scope = scope
        self.robots = robots
        self.fetcher = fetcher
        self.ctx = ctx
        self.config = config
        self.on_finding = on_finding
        self.extractor = HTMLExtractor()
        self.checks: list[Check] = active_checks(ctx)
        # The baseline-404 probe only feeds SOFT_404_PROBE: with the check off it
        # makes no requests.
        self.probe_wanted = config.soft404_probe_enabled and any(
            c.code == Soft404ProbeCheck.code for c in self.checks
        )

        self.queue: asyncio.Queue[tuple[str, bool, int]] = asyncio.Queue()
        self.enqueued: set[str] = set()
        self.fetched: dict[str, FetchResult] = {}
        self.extracted_from: set[str] = set()
        self.probed_hosts: set[str] = set()
        self.probe_locks: dict[str, asyncio.Lock] = {}

        # Links discovered but waiting for their target URL's fetch to complete.
        self.pending_links: dict[str, list[LinkRef]] = {}
        # Accumulated findings (also surfaced via on_finding as they're produced).
        self.findings: list[Finding] = []
        # Failures swallowed so the crawl can go on: "<url>: <ExcType>: <msg>".
        self.internal_errors: list[str] = []
        # Has the max_pages-reached message already been logged? Log it once.
        self._cap_logged = False

    async def enqueue(self, url: str, *, extract: bool, depth: int = 0) -> None:
        if url in self.enqueued:
            return
        if self.config.depth and depth > self.config.depth:
            return
        if self.config.max_pages and len(self.enqueued) >= self.config.max_pages:
            if not self._cap_logged:
                log.info(
                    "max_pages=%d reached — further URLs will be skipped",
                    self.config.max_pages,
                )
                self._cap_logged = True
            return
        self.enqueued.add(url)
        await self.queue.put((url, extract, depth))

    def register_link(self, link: LinkRef) -> None:
        """Index a LinkRef; if its target is already fetched, evaluate immediately."""
        target = normalize_url(link.url)
        fetch = self.fetched.get(target)
        if fetch is not None:
            self._evaluate(link, fetch)
        else:
            self.pending_links.setdefault(target, []).append(link)

    def register_fetch(self, url: str, fetch: FetchResult) -> None:
        """Cache the fetch and flush any pending links targeting it."""
        self.fetched[url] = fetch
        for link in self.pending_links.pop(url, []):
            self._evaluate(link, fetch)

    def _evaluate(self, link: LinkRef, fetch: FetchResult) -> None:
        issues = []
        for check in self.checks:
            issue = check.evaluate(link, fetch, self.ctx)
            if issue is not None:
                issues.append(issue)
        if not issues:
            return
        self.emit(Finding(link=link, fetch=fetch, issues=issues))

    def emit(self, finding: Finding) -> None:
        self.findings.append(finding)
        if self.on_finding is not None:
            try:
                self.on_finding(finding)
            except Exception as e:  # noqa: BLE001 — callback must not break the crawl
                url = finding.link.url
                log.exception("on_finding callback failed for %s", url)
                self.internal_errors.append(f"{url}: report write: {type(e).__name__}: {e}")


async def _worker(state: _CrawlState) -> None:
    while True:
        url, extract, depth = await state.queue.get()
        try:
            await _process(state, url, extract=extract, depth=depth)
        except Exception as e:  # noqa: BLE001 — worker must not die on a single URL
            log.exception("error processing %s", url)
            state.internal_errors.append(f"{url}: {type(e).__name__}: {e}")
        finally:
            state.queue.task_done()


async def _process(state: _CrawlState, url: str, *, extract: bool, depth: int) -> None:
    if url in state.fetched:
        return

    if state.robots is not None:
        try:
            allowed = await state.robots.can_fetch(url)
        except Exception:
            allowed = True
        if not allowed:
            log.info("robots.txt disallows %s", url)
            return

    await _ensure_probe(state, url)
    fetch = await state.fetcher.fetch(url)
    state.register_fetch(url, fetch)

    if not extract or not fetch.body:
        return

    # Don't try to parse non-HTML responses (JavaScript, CSS, JSON, etc.) as
    # HTML. The Fetcher already declines to read those bodies, but if some
    # path ever changes that we still don't want HTMLExtractor turning
    # JavaScript string literals into "broken link" findings.
    if not _is_html_content_type(fetch.content_type):
        return

    # extract=True was decided from the request URL, but after redirects the body
    # actually belongs to fetch.final_url. In internal / internal+external modes the
    # redirect may have left the seed domain — refuse to parse foreign content to
    # avoid misattributed findings and pending_links bloat. Page mode is exempt:
    # the user pointed at this single URL, so following its redirect destination
    # is the documented behavior.
    if state.config.mode != "page" and not state.scope.is_internal(fetch.final_url):
        log.info(
            "skipping extraction: %s redirected to external host %s",
            url,
            fetch.final_url,
        )
        return

    final_norm = normalize_url(fetch.final_url)
    if final_norm in state.extracted_from:
        return
    state.extracted_from.add(final_norm)
    source = fetch.final_url

    for link in state.extractor.extract(fetch.body, source_page=source):
        state.register_link(link)
        target = normalize_url(link.url)
        if not state.scope.should_fetch(target):
            continue
        will_extract = state.scope.should_recurse(target)
        await state.enqueue(target, extract=will_extract, depth=depth + 1)


async def _ensure_probe(state: _CrawlState, url: str) -> None:
    """Lazy per-host baseline-404 probe for the soft_404_probe check.

    Requests an address that cannot exist and, if it has a body, the host's home
    page. A home page with the same body as the missing address means the body
    tells nothing on this host (example.com; a single-page application): the
    body comparison is turned off for it and one info finding says so, instead
    of a warning on every page.
    """
    if not state.probe_wanted:
        return
    host = host_of(url)
    if not host or host in state.probed_hosts:
        return
    if not state.scope.is_internal(url):
        return
    lock = state.probe_locks.setdefault(host, asyncio.Lock())
    async with lock:
        if host in state.probed_hosts:
            return
        try:
            await _probe_host(state, host, url)
        finally:
            # Only now, not before the probe: a worker that gets a URL of this
            # host meanwhile must wait on the lock for the baseline, not fetch
            # and evaluate the URL without one.
            state.probed_hosts.add(host)


async def _probe_host(state: _CrawlState, host: str, url: str) -> None:
    parts = urlsplit(url)
    probe_path = f"/__fbl_probe_{secrets.token_hex(8)}__"
    probe_url = f"{parts.scheme}://{parts.netloc}{probe_path}"
    try:
        probe = await state.fetcher.fetch(probe_url)
    except Exception:  # noqa: BLE001
        return
    if not probe.body:
        return
    baseline = baseline_from_fetch(probe)
    if baseline.text_len:
        home_url = f"{parts.scheme}://{parts.netloc}/"
        try:
            home = await state.fetcher.fetch(home_url)
        except Exception:  # noqa: BLE001
            home = None
        if home is not None and home.status is not None:
            baseline = dataclasses.replace(baseline, home_final_url=home.final_url)
        if home is not None and body_matches(home, baseline):
            baseline = dataclasses.replace(baseline, compare_body=False)
            link = LinkRef(url=home_url, source_page=home_url, anchor=None, tag="probe")
            issue = content_comparison_off(host, baseline)
            state.emit(Finding(link=link, fetch=home, issues=[issue]))
    state.ctx.baselines[host] = baseline


async def _seed_from_sitemap(state: _CrawlState, seed: str) -> None:
    """Fetch /sitemap.xml through the Fetcher so it shares the same headers,
    rate limiter, timeout and body cap as every other request — otherwise
    the sitemap path silently bypasses the polite/well-formed/streaming
    network policy.
    """
    parts = urlsplit(seed)
    sitemap_url = f"{parts.scheme}://{parts.netloc}/sitemap.xml"
    result = await state.fetcher.fetch_text(sitemap_url)
    if result.status != 200 or not result.body:
        return
    try:
        urls = _parse_sitemap(result.body)
    except Exception:
        return
    for u in urls:
        norm = normalize_url(u)
        if not state.scope.is_internal(norm):
            continue
        # Register a synthetic LinkRef so any HTTP issue on the sitemap-discovered
        # URL surfaces in findings — without this the URL gets fetched but no
        # finding is emitted because no LinkRef ever points at it.
        state.register_link(
            LinkRef(url=norm, source_page=sitemap_url, anchor=None, tag="sitemap")
        )
        await state.enqueue(norm, extract=True)


def _parse_sitemap(xml: str) -> Iterable[str]:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    for loc in root.findall(f".//{ns}loc"):
        if loc.text:
            yield loc.text.strip()
