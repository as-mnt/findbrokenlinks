from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from findbrokenlinks.checks.base import Baseline404, Check, CheckContext, register
from findbrokenlinks.models import FetchResult, Issue, LinkRef
from findbrokenlinks.scope import host_of

_WS_RE = re.compile(r"\s+")


def normalize_html_text(body: str) -> str:
    soup = BeautifulSoup(body, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    return _WS_RE.sub(" ", text)


def baseline_from_fetch(fetch: FetchResult) -> Baseline404:
    text = normalize_html_text(fetch.body or "")
    return Baseline404(
        status=fetch.status,
        final_url=fetch.final_url,
        text_len=len(text),
        text_hash=hashlib.sha1(text.encode("utf-8")).hexdigest(),
    )


def body_matches(fetch: FetchResult, baseline: Baseline404) -> bool:
    """Does a 2xx response have the same body as the host's not-found page?"""
    if fetch.status is None or not 200 <= fetch.status < 300 or not fetch.body:
        return False
    if baseline.text_len == 0:
        return False
    text = normalize_html_text(fetch.body)
    if not text:
        return False
    # Compare length within ±10% and hash equality.
    diff = abs(len(text) - baseline.text_len)
    rel = diff / max(baseline.text_len, 1)
    cur_hash = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return rel <= 0.1 and cur_hash == baseline.text_hash


def is_home(url: str) -> bool:
    parts = urlsplit(url)
    return parts.path in ("", "/") and not parts.query


def content_comparison_off(host: str, baseline: Baseline404) -> Issue:
    """The one info finding for a host whose home page is its not-found page."""
    status = "no status" if baseline.status is None else f"HTTP {baseline.status}"
    return Issue(
        code=Soft404ProbeCheck.code,
        severity="info",
        message=(
            f"The home page is the same as the not-found page ({status}), so pages on "
            f"{host} are not compared with it by content"
        ),
        details={
            "reason": "home_matches_baseline",
            "baseline_url": baseline.final_url,
            "baseline_status": baseline.status,
        },
    )


@register
class Soft404ProbeCheck(Check):
    """Compare a 2xx response to a known-404 baseline for the same host."""

    code = "SOFT_404_PROBE"
    severity = "warning"
    title = "Soft 404: same as the site's not-found page"
    description = (
        "The target answers 2xx with the same body as an address that cannot exist on that "
        "host."
    )
    help = (
        "Fix the link or remove it. When a host's home page is the same as its not-found "
        "page, as on a single-page application, the check does not compare content there "
        "and says so once, as info. Turn the check off with --no-soft404-probe."
    )

    def evaluate(self, link: LinkRef, fetch: FetchResult, ctx: CheckContext) -> Issue | None:
        if fetch.status is None or fetch.status >= 300 or fetch.status < 200:
            return None
        if not fetch.body:
            return None
        host = host_of(fetch.final_url)
        baseline = ctx.baselines.get(host)
        if baseline is None or baseline.text_len == 0:
            return None
        # The home page is what the baseline is checked against, never a soft 404
        # itself: on a site that sends both "/" and unknown addresses to /en/, the
        # final_url rule below would flag every link to the home page. A home page
        # of the same host, or of another one that lands where this host's home
        # page does (https://www.example.org/ on a site that sends unknown
        # addresses to "/"). Not https://old.example.org/ that lands on
        # example.org's not-found page: a dead link.
        if is_home(fetch.url) and (
            host_of(fetch.url) == host
            or (baseline.home_final_url is not None and fetch.final_url == baseline.home_final_url)
        ):
            return None
        # Final URL exactly matching baseline final_url is a strong signal (server redirects
        # unknown URLs to a generic page).
        if fetch.final_url == baseline.final_url and fetch.url != baseline.final_url:
            return Issue(
                code=self.code,
                severity=self.severity,
                message=f"Response identical to baseline 404 endpoint ({baseline.final_url})",
                details={"reason": "final_url_match", "baseline_url": baseline.final_url},
            )
        if baseline.compare_body and body_matches(fetch, baseline):
            return Issue(
                code=self.code,
                severity=self.severity,
                message="Response body matches known 404 baseline",
                details={"reason": "body_match", "baseline_len": baseline.text_len},
            )
        return None
