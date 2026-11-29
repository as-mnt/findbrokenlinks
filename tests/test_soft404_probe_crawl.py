"""SOFT_404_PROBE end to end: the baseline probe, the home-page comparison and
the one info finding that replaces a warning on every page."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import pytest
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from findbrokenlinks.config import Config
from findbrokenlinks.crawler import crawl
from findbrokenlinks.models import Finding

# example.com, checked with curl on 2026-11-28: "/" (200) and any missing path
# (404) serve byte for byte the same page.
ONE_PAGE = (
    "<html><head><title>Example Domain</title></head><body><h1>Example Domain</h1>"
    "<p>This domain is for use in documentation examples.</p>"
    "<a href='/about'>about</a> <a href='/contact'>contact</a></body></html>"
)
HOME = (
    "<html><head><title>Home</title></head><body><h1>Welcome</h1>"
    "<a href='/ok'>ok</a> <a href='/old'>old</a> <a href='/fake'>fake</a></body></html>"
)
OK = "<html><body><h1>A real page</h1><p>With its own content.</p></body></html>"
NOT_FOUND = "<html><body><h1>Not found</h1><p>Nothing lives at this address.</p></body></html>"


def _app(handler, probes: list[str]) -> Starlette:
    async def endpoint(request):
        if request.url.path.startswith("/__fbl_probe_"):
            probes.append(request.url.path)
        return handler(request.url.path)

    return Starlette(routes=[Route("/{path:path}", endpoint)])


def example_com(path: str):
    return HTMLResponse(ONE_PAGE, status_code=200 if path == "/" else 404)


def single_page_app(path: str):
    return HTMLResponse(ONE_PAGE)


def redirect_home(path: str):
    if path == "/":
        return HTMLResponse(HOME)
    if path == "/ok":
        return HTMLResponse(OK)
    return RedirectResponse("/", status_code=302)


def ordinary(path: str):
    if path == "/":
        return HTMLResponse(HOME)
    if path == "/ok":
        return HTMLResponse(OK)
    if path == "/fake":  # a 200 that is the not-found page: the probe's real catch
        return HTMLResponse(NOT_FOUND)
    return HTMLResponse(NOT_FOUND, status_code=404)


async def _crawl(base: str, **overrides) -> list[Finding]:
    settings = {
        "start_url": base + "/",
        "mode": "internal",
        "rate_limit_rps": 0,
        "concurrency": 2,
        "ignore_robots": True,
        "timeout_s": 5.0,
    }
    return await crawl(Config(**(settings | overrides)))


def _probe_issues(findings: list[Finding]) -> list[tuple[str, str, str]]:
    return [
        (urlsplit(f.link.url).path, i.severity, i.details["reason"])
        for f in findings
        for i in f.issues
        if i.code == "SOFT_404_PROBE"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("handler", [example_com, single_page_app], ids=["example.com", "spa"])
async def test_one_page_for_every_address_gives_one_info(serve_app, handler):
    probes: list[str] = []
    findings = await _crawl(serve_app(_app(handler, probes)))

    # Was a warning on "/" (example.com) or on every page (SPA).
    assert _probe_issues(findings) == [("/", "info", "home_matches_baseline")]
    info = next(f for f in findings if f.link.tag == "probe")
    assert "not compared with it by content" in info.issues[0].message
    assert len(probes) == 1
    if handler is example_com:  # the other checks are not affected
        codes = {urlsplit(f.link.url).path: [i.code for i in f.issues] for f in findings}
        assert codes["/about"] == ["HTTP_ERROR"]


@pytest.mark.asyncio
async def test_redirect_to_home_keeps_the_redirect_comparison(serve_app):
    findings = await _crawl(serve_app(_app(redirect_home, [])))

    issues = _probe_issues(findings)
    # Missing addresses land on "/", so the home page is the not-found page...
    assert ("/", "info", "home_matches_baseline") in issues
    # ...but a link redirected there is still a soft 404, and "/" itself is not.
    assert ("/old", "warning", "final_url_match") in issues
    assert ("/fake", "warning", "final_url_match") in issues
    assert len(issues) == 3


@pytest.mark.asyncio
async def test_ordinary_site_still_compares_bodies(serve_app):
    findings = await _crawl(serve_app(_app(ordinary, [])))

    assert _probe_issues(findings) == [("/fake", "warning", "body_match")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [{"disabled_checks": {"SOFT_404_PROBE"}}, {"soft404_probe_enabled": False}],
    ids=["check-disabled", "no-soft404-probe"],
)
async def test_no_probe_requests_when_the_check_is_off(serve_app, overrides):
    probes: list[str] = []
    findings = await _crawl(serve_app(_app(example_com, probes)), **overrides)

    assert probes == []
    assert _probe_issues(findings) == []


@pytest.mark.asyncio
async def test_workers_wait_for_the_baseline(serve_app):
    # The seed and the sitemap's URLs are queued before the workers start. The
    # host used to be marked as probed before the probe ran, so the other
    # workers fetched and evaluated their URLs without a baseline meanwhile.
    async def endpoint(request):
        path = request.url.path
        if path.startswith("/__fbl_probe_"):
            await asyncio.sleep(0.5)  # a slow not-found page widens the window
            return HTMLResponse(NOT_FOUND, status_code=404)
        if path == "/sitemap.xml":
            base = str(request.base_url).rstrip("/")
            urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in ("/ok", "/fake"))
            return Response(
                f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
                media_type="application/xml",
            )
        return ordinary(path)

    base = serve_app(Starlette(routes=[Route("/{path:path}", endpoint)]))
    findings = await _crawl(base, use_sitemap=True, concurrency=4)

    # Both links to /fake: the sitemap's, evaluated as soon as /fake is fetched,
    # and the home page's, evaluated when "/" is parsed after the probe.
    flagged = {
        f.link.tag
        for f in findings
        if urlsplit(f.link.url).path == "/fake"
        and any(i.code == "SOFT_404_PROBE" for i in f.issues)
    }
    assert flagged == {"sitemap", "a"}


@pytest.mark.asyncio
async def test_an_alias_of_the_home_page_is_not_a_soft_404(serve_app):
    # Unknown addresses go to "/", and localhost is an alias of 127.0.0.1 (one
    # server, two host names). The link to http://localhost:<port>/ lands on the
    # home page, where the probe lands too: 3fecc05 flagged it as a soft 404.
    async def endpoint(request):
        port, path = request.url.port, request.url.path
        if request.url.hostname == "localhost":
            return RedirectResponse(f"http://127.0.0.1:{port}{path}", status_code=301)
        if path == "/":
            return HTMLResponse(
                f"<html><body><h1>Welcome</h1><a href='/ok'>ok</a> <a href='/old'>old</a>"
                f" <a href='http://localhost:{port}/'>home, another name</a></body></html>"
            )
        if path == "/ok":
            return HTMLResponse(OK)
        return RedirectResponse("/", status_code=302)

    base = serve_app(Starlette(routes=[Route("/{path:path}", endpoint)]))
    findings = await _crawl(base, mode="internal+external")

    flagged = {
        f"{urlsplit(f.link.url).hostname}{urlsplit(f.link.url).path}"
        for f in findings
        for i in f.issues
        if i.code == "SOFT_404_PROBE" and i.severity == "warning"
    }
    assert flagged == {"127.0.0.1/old"}  # not "localhost/"
