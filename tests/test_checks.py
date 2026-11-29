from __future__ import annotations

import dataclasses

import pytest

from findbrokenlinks.checks.base import CheckContext
from findbrokenlinks.checks.http_status import HttpStatusCheck
from findbrokenlinks.checks.network_error import NetworkErrorCheck
from findbrokenlinks.checks.redirect_chain import RedirectChainCheck
from findbrokenlinks.checks.redirect_to_home import RedirectToHomeCheck
from findbrokenlinks.checks.soft_404_pattern import Soft404PatternCheck, load_patterns
from findbrokenlinks.checks.soft_404_probe import Soft404ProbeCheck, baseline_from_fetch
from findbrokenlinks.config import Config
from findbrokenlinks.models import FetchResult, LinkRef


def _ctx(**overrides) -> CheckContext:
    config = Config(start_url="https://example.com/")
    ctx = CheckContext(config=config, base_host="example.com")
    for k, v in overrides.items():
        setattr(ctx, k, v)
    return ctx


def _link(url="https://example.com/x") -> LinkRef:
    return LinkRef(url=url, source_page="https://example.com/", anchor="x", tag="a")


def _fetch(**kw) -> FetchResult:
    defaults = dict(
        url="https://example.com/x",
        final_url="https://example.com/x",
        status=200,
        redirect_chain=["https://example.com/x"],
        headers={},
        body=None,
        elapsed_ms=10.0,
        error=None,
    )
    defaults.update(kw)
    return FetchResult(**defaults)


# ----- HttpStatusCheck ----- #

def test_http_status_404_triggers():
    issue = HttpStatusCheck().evaluate(_link(), _fetch(status=404), _ctx())
    assert issue and issue.code == "HTTP_ERROR"


def test_http_status_200_clean():
    assert HttpStatusCheck().evaluate(_link(), _fetch(status=200), _ctx()) is None


def test_http_status_ignores_network_error():
    assert HttpStatusCheck().evaluate(_link(), _fetch(status=None, error="dns"), _ctx()) is None


# ----- NetworkErrorCheck ----- #

def test_network_error_triggers():
    issue = NetworkErrorCheck().evaluate(_link(), _fetch(status=None, error="timeout"), _ctx())
    assert issue and issue.code == "NETWORK_ERROR"
    # Message uses the friendly mapping rather than echoing the raw code.
    assert "timed out" in issue.message.lower()


def test_network_error_no_error():
    assert NetworkErrorCheck().evaluate(_link(), _fetch(status=200), _ctx()) is None


def test_network_error_ssl_chain_has_actionable_message():
    """ssl_chain message must explicitly point at the server-side fix."""
    issue = NetworkErrorCheck().evaluate(
        _link(), _fetch(status=None, error="ssl_chain"), _ctx()
    )
    assert issue is not None
    msg = issue.message.lower()
    assert "intermediate" in msg
    assert "fullchain" in msg


def test_network_error_unknown_error_code_falls_back():
    """An error code that hasn't been mapped should still produce a message."""
    issue = NetworkErrorCheck().evaluate(
        _link(), _fetch(status=None, error="newfangled-error"), _ctx()
    )
    assert issue is not None
    assert "newfangled-error" in issue.message


def test_network_error_ssl_chain_tls_warning_is_warning_not_error():
    """A page crawled over a relaxed chain (status 200, tls_warning set) is a
    warning, not an error — the request succeeded, the operator just needs to
    know the chain is incomplete."""
    issue = NetworkErrorCheck().evaluate(
        _link(), _fetch(status=200, error=None, tls_warning="ssl_chain"), _ctx()
    )
    assert issue is not None
    assert issue.code == "NETWORK_ERROR"
    assert issue.severity == "warning"
    assert issue.details == {"tls_warning": "ssl_chain"}
    msg = issue.message.lower()
    assert "intermediate" in msg
    assert "fullchain" in msg


# ----- RedirectToHome ----- #

def test_redirect_to_home_triggers():
    f = _fetch(
        url="https://example.com/deep/page",
        final_url="https://example.com/",
        redirect_chain=["https://example.com/deep/page", "https://example.com/"],
    )
    issue = RedirectToHomeCheck().evaluate(_link("https://example.com/deep/page"), f, _ctx())
    assert issue and issue.code == "REDIRECT_TO_HOME"


def test_redirect_to_home_ignores_no_redirect():
    f = _fetch(final_url="https://example.com/x", redirect_chain=["https://example.com/x"])
    assert RedirectToHomeCheck().evaluate(_link(), f, _ctx()) is None


def test_redirect_to_home_ignores_seed_to_home():
    # Original link is already root → not interesting.
    f = _fetch(
        url="https://example.com/",
        final_url="https://example.com/",
        redirect_chain=["https://example.com", "https://example.com/"],
    )
    assert RedirectToHomeCheck().evaluate(_link("https://example.com/"), f, _ctx()) is None


# ----- RedirectChain ----- #

def test_redirect_chain_threshold():
    chain = [f"https://example.com/r{i}" for i in range(5)]  # 4 hops
    f = _fetch(redirect_chain=chain, final_url=chain[-1])
    ctx = _ctx()
    ctx.config.redirect_chain_threshold = 3
    issue = RedirectChainCheck().evaluate(_link(), f, ctx)
    assert issue and issue.details["hops"] == 4


def test_redirect_chain_below_threshold():
    f = _fetch(redirect_chain=["a", "b"], final_url="b")
    ctx = _ctx()
    ctx.config.redirect_chain_threshold = 3
    assert RedirectChainCheck().evaluate(_link(), f, ctx) is None


def test_redirect_chain_boundary_inclusive():
    """hops == threshold must trigger; hops == threshold-1 must not.

    Pins the documented `>=` semantics — guards against a future refactor
    flipping back to a strict `>` and silently changing user expectations.
    """
    ctx = _ctx()
    ctx.config.redirect_chain_threshold = 3

    # Exactly 3 hops → 4 URLs in chain (3 intermediate + final).
    exact = _fetch(
        redirect_chain=["a", "b", "c", "d"],
        final_url="d",
    )
    issue = RedirectChainCheck().evaluate(_link(), exact, ctx)
    assert issue is not None and issue.details["hops"] == 3

    # 2 hops — just below threshold, must not trigger.
    below = _fetch(redirect_chain=["a", "b", "c"], final_url="c")
    assert RedirectChainCheck().evaluate(_link(), below, ctx) is None


# ----- Soft404Pattern ----- #

def test_soft404_pattern_matches_title():
    patterns = load_patterns()
    ctx = _ctx(soft404_patterns=patterns)
    f = _fetch(
        status=200,
        body="<html><title>Страница не найдена</title><body><h1>x</h1></body></html>",
    )
    issue = Soft404PatternCheck().evaluate(_link(), f, ctx)
    assert issue and issue.code == "SOFT_404_PATTERN"


def test_soft404_pattern_no_match():
    patterns = load_patterns()
    ctx = _ctx(soft404_patterns=patterns)
    f = _fetch(status=200, body="<html><title>Welcome</title><h1>Hello</h1></html>")
    assert Soft404PatternCheck().evaluate(_link(), f, ctx) is None


def test_soft404_pattern_skips_4xx():
    patterns = load_patterns()
    ctx = _ctx(soft404_patterns=patterns)
    f = _fetch(status=404, body="<html><title>Страница не найдена</title></html>")
    # HTTP status check handles 4xx — pattern check stays quiet so we don't double-report.
    assert Soft404PatternCheck().evaluate(_link(), f, ctx) is None


def test_soft404_pattern_nginx_default_matches_real_response():
    """Realistic nginx 404 body — must fire SOFT_404_PATTERN with the nginx rule."""
    patterns = load_patterns()
    ctx = _ctx(soft404_patterns=patterns)
    # Verbatim shape of an nginx default 404 page.
    body = (
        "<html>\r\n<head><title>404 Not Found</title></head>\r\n"
        "<body>\r\n<center><h1>404 Not Found</h1></center>\r\n"
        "<hr><center>nginx/1.24.0</center>\r\n</body>\r\n</html>\r\n"
    )
    f = _fetch(status=200, body=body)
    issue = Soft404PatternCheck().evaluate(_link(), f, ctx)
    assert issue is not None
    # The nginx-specific rule looks for the exact tag layout, which only survives
    # in `raw`. The check returns on first match — confirm the matching pattern
    # exists and is configured for the raw target.
    nginx_rules = [p for p in patterns if p.name == "nginx_default_404"]
    assert nginx_rules and nginx_rules[0].target == "raw"


def test_soft404_pattern_load_rejects_unknown_target(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("- {name: x, target: nonsense, regex: 'foo'}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="nonsense"):
        load_patterns(bad)


def test_soft404_pattern_user_yaml_can_use_raw_target(tmp_path):
    custom = tmp_path / "custom.yaml"
    custom.write_text(
        "- {name: my_raw_rule, target: raw, regex: 'data-cms=\"foo-not-found\"'}\n",
        encoding="utf-8",
    )
    patterns = load_patterns(custom)
    ctx = _ctx(soft404_patterns=[p for p in patterns if p.name == "my_raw_rule"])
    body = '<html><body><div data-cms="foo-not-found">whatever</div></body></html>'
    f = _fetch(status=200, body=body)
    issue = Soft404PatternCheck().evaluate(_link(), f, ctx)
    assert issue is not None and issue.details["pattern"] == "my_raw_rule"


# ----- Soft404Probe ----- #

def test_soft404_probe_matches_baseline_body():
    body = "<html><body><p>This is a generic not-found page</p></body></html>"
    baseline_fetch = _fetch(url="https://example.com/__probe__", body=body, status=404)
    baseline = baseline_from_fetch(baseline_fetch)
    ctx = _ctx(baselines={"example.com": baseline})
    target = _fetch(
        url="https://example.com/foo",
        final_url="https://example.com/foo",
        body=body,
        status=200,
    )
    issue = Soft404ProbeCheck().evaluate(_link(), target, ctx)
    assert issue and issue.code == "SOFT_404_PROBE"


def test_soft404_probe_no_match_distinct_body():
    baseline_fetch = _fetch(
        url="https://example.com/__probe__",
        body="generic not found page",
        status=404,
    )
    baseline = baseline_from_fetch(baseline_fetch)
    ctx = _ctx(baselines={"example.com": baseline})
    target = _fetch(body="<html><body>Real content here, plenty of it</body></html>")
    assert Soft404ProbeCheck().evaluate(_link(), target, ctx) is None


def test_soft404_probe_body_comparison_off():
    """The crawler turns the body comparison off when the home page matches the
    baseline; the redirect comparison stays."""
    body = "<html><body><p>One page for every address</p></body></html>"
    baseline = dataclasses.replace(
        baseline_from_fetch(_fetch(url="https://example.com/__probe__", body=body, status=404)),
        compare_body=False,
    )
    ctx = _ctx(baselines={"example.com": baseline})
    same_body = _fetch(
        url="https://example.com/foo", final_url="https://example.com/foo", body=body
    )
    assert Soft404ProbeCheck().evaluate(_link(), same_body, ctx) is None

    redirect_baseline = dataclasses.replace(baseline, final_url="https://example.com/")
    ctx = _ctx(baselines={"example.com": redirect_baseline})
    redirected = _fetch(url="https://example.com/old", final_url="https://example.com/", body=body)
    issue = Soft404ProbeCheck().evaluate(_link(), redirected, ctx)
    assert issue is not None and issue.details["reason"] == "final_url_match"


@pytest.mark.parametrize("home", ["https://example.com/", "https://example.com"])
def test_soft404_probe_never_flags_the_home_page(home):
    # "/" and unknown addresses both redirect to /en/: without the guard the link
    # to the home page itself is a final_url_match.
    body = "<html><body><p>Willkommen, welcome</p></body></html>"
    baseline = baseline_from_fetch(
        _fetch(url="https://example.com/__probe__", final_url="https://example.com/en/", body=body)
    )
    ctx = _ctx(baselines={"example.com": baseline})
    target = _fetch(url=home, final_url="https://example.com/en/", body=body)
    assert Soft404ProbeCheck().evaluate(_link(home), target, ctx) is None
    other = _fetch(url="https://example.com/old", final_url="https://example.com/en/", body=body)
    assert Soft404ProbeCheck().evaluate(_link(), other, ctx) is not None


def test_soft404_probe_flags_another_hosts_home_page():
    # The exemption is for the home page of the host the baseline belongs to:
    # an old domain whose "/" lands where missing addresses of example.com go
    # is a dead link.
    body = "<html><body><p>Sorry, nothing here</p></body></html>"
    baseline = baseline_from_fetch(
        _fetch(url="https://example.com/__probe__", final_url="https://example.com/404", body=body)
    )
    ctx = _ctx(baselines={"example.com": baseline})
    target = _fetch(url="https://old.example.com/", final_url="https://example.com/404", body=body)
    issue = Soft404ProbeCheck().evaluate(_link("https://old.example.com/"), target, ctx)
    assert issue is not None and issue.details["reason"] == "final_url_match"

    # Knowing where example.com's home page lands changes nothing here: not there.
    ctx = _ctx(
        baselines={"example.com": dataclasses.replace(baseline, home_final_url="https://example.com/")}
    )
    issue = Soft404ProbeCheck().evaluate(_link("https://old.example.com/"), target, ctx)
    assert issue is not None and issue.details["reason"] == "final_url_match"


@pytest.mark.parametrize("alias", ["https://www.example.com/", "https://old.example.com/"])
def test_soft404_probe_spares_an_alias_of_the_home_page(alias):
    # Unknown addresses go to "/", so the baseline lands on the home page. A link
    # to another host's "/" that lands there too is an alias of the home page:
    # 3fecc05 flagged it.
    body = "<html><body><p>Welcome</p></body></html>"
    baseline = dataclasses.replace(
        baseline_from_fetch(
            _fetch(url="https://example.com/__probe__", final_url="https://example.com/", body=body)
        ),
        compare_body=False,
        home_final_url="https://example.com/",
    )
    ctx = _ctx(baselines={"example.com": baseline})
    target = _fetch(url=alias, final_url="https://example.com/", body=body)
    assert Soft404ProbeCheck().evaluate(_link(alias), target, ctx) is None
    # A page redirected to the home page is still one.
    old = _fetch(url="https://www.example.com/old", final_url="https://example.com/", body=body)
    assert Soft404ProbeCheck().evaluate(_link(), old, ctx) is not None
