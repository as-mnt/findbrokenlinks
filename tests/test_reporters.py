from __future__ import annotations

import json
from xml.etree import ElementTree

from findbrokenlinks.models import FetchResult, Finding, Issue, LinkRef
from findbrokenlinks.reporters.base import REGISTRY, get_reporter


def _sample_findings() -> list[Finding]:
    link = LinkRef(
        url="https://example.com/missing",
        source_page="https://example.com/",
        anchor="missing",
        tag="a",
    )
    fetch = FetchResult(
        url=link.url,
        final_url=link.url,
        status=404,
        redirect_chain=[link.url],
        headers={},
        body=None,
        elapsed_ms=12.0,
        error=None,
    )
    issue = Issue(code="HTTP_ERROR", severity="error", message="HTTP 404", details={"status": 404})
    return [Finding(link=link, fetch=fetch, issues=[issue])]


def test_all_reporters_render_without_error():
    findings = _sample_findings()
    for name in REGISTRY:
        out = get_reporter(name).render(findings)
        assert isinstance(out, str)
        assert out  # non-empty


def test_csv_has_header_and_row():
    out = get_reporter("csv").render(_sample_findings())
    assert "source_page,link_url" in out.splitlines()[0]
    assert "https://example.com/missing" in out
    assert "HTTP_ERROR" in out


def test_json_structure():
    payload = json.loads(get_reporter("json").render(_sample_findings()))
    assert payload["summary"]["total"] == 1
    assert payload["findings"][0]["issues"][0]["code"] == "HTTP_ERROR"


def test_html_contains_link():
    out = get_reporter("html").render(_sample_findings())
    assert "<html" in out
    assert "https://example.com/missing" in out


def test_junit_contains_failure():
    out = get_reporter("junit").render(_sample_findings())
    assert "<testsuites" in out
    assert "<failure" in out


def test_sarif_top_level():
    payload = json.loads(get_reporter("sarif").render(_sample_findings()))
    assert payload["version"] == "2.1.0"
    assert payload["runs"][0]["results"][0]["ruleId"] == "HTTP_ERROR"


def test_unknown_format_raises():
    import pytest

    with pytest.raises(KeyError):
        get_reporter("nope")


def _finding(url: str, *issues: tuple[str, str]) -> Finding:
    link = LinkRef(url=url, source_page="https://example.com/", anchor=None, tag="a")
    fetch = FetchResult(
        url=url, final_url=url, status=200, redirect_chain=[url], headers={}, body=None,
        elapsed_ms=1.0,
    )
    return Finding(link=link, fetch=fetch, issues=[Issue(c, s, f"{c} {s}") for c, s in issues])  # type: ignore[arg-type]


def test_junit_and_sarif_leave_out_info_findings():
    # The SOFT_404_PROBE note ("content is not compared on this host") was a
    # failed test with exit code 0 in junit and an alert with nothing to fix in
    # Code Scanning.
    findings = [
        _finding("https://example.com/missing", ("HTTP_ERROR", "error")),
        _finding("https://example.com/", ("SOFT_404_PROBE", "info")),
        _finding(
            "https://example.com/r", ("REDIRECT_CHAIN", "warning"), ("SOFT_404_PROBE", "info")
        ),
    ]

    junit = ElementTree.fromstring(get_reporter("junit").render(findings))
    assert (junit.get("tests"), junit.get("failures")) == ("2", "2")
    cases = {c.get("name"): c.find("failure").get("type") for c in junit.iter("testcase")}
    assert cases == {
        "https://example.com/missing": "HTTP_ERROR",
        "https://example.com/r": "REDIRECT_CHAIN",
    }

    sarif = json.loads(get_reporter("sarif").render(findings))
    results = sarif["runs"][0]["results"]
    assert sorted(r["ruleId"] for r in results) == ["HTTP_ERROR", "REDIRECT_CHAIN"]
    assert all(r["level"] != "note" for r in results)

    # The other reports keep them.
    data = json.loads(get_reporter("json").render(findings))
    assert len(data["findings"]) == 3
    assert data["summary"]["by_severity"]["info"] == 1  # by the worst issue of a finding
