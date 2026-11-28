"""SARIF: one result per rule and target, stable fingerprints, locations that
GitHub Code Scanning accepts (roadmap stages 0 and 5)."""

from __future__ import annotations

import json
import re
from typing import Any

from findbrokenlinks import __version__
from findbrokenlinks.checks import REGISTRY as CHECKS
from findbrokenlinks.cli import main
from findbrokenlinks.config import PROJECT_URL, Config
from findbrokenlinks.models import FetchResult, Finding, Issue, LinkRef
from findbrokenlinks.reporters.base import get_reporter
from findbrokenlinks.reporters.sarif_reporter import fingerprint

HTTP_404 = ("HTTP_ERROR", "error", "HTTP 404")
BLOCKED = ("ANTIBOT_BLOCKED", "warning", "Likely anti-bot block (cloudflare)")


def _finding(
    final: str,
    source: str = "https://site.test/",
    *,
    link: str | None = None,
    issues: tuple[tuple[str, str, str], ...] = (HTTP_404,),
) -> Finding:
    link = link or final
    return Finding(
        link=LinkRef(url=link, source_page=source, anchor=None, tag="a"),
        fetch=FetchResult(
            url=link, final_url=final, status=404, redirect_chain=[link], headers={},
            body=None, elapsed_ms=1.0,
        ),
        issues=[Issue(code, sev, msg) for code, sev, msg in issues],  # type: ignore[arg-type]
    )


def _run(findings: list[Finding], anchor: str | None = None) -> dict[str, Any]:
    config = Config(start_url="https://site.test/", sarif_anchor=anchor)
    return json.loads(get_reporter("sarif", config).render(findings))["runs"][0]


def _results(findings: list[Finding], anchor: str | None = None) -> list[dict[str, Any]]:
    return _run(findings, anchor)["results"]


def _hashes(results: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    return {
        (r["ruleId"], r["properties"]["final_url"]): r["partialFingerprints"][
            "primaryLocationLineHash"
        ]
        for r in results
    }


# ---------- one result per rule and target ----------


def test_a_footer_link_on_every_page_is_one_result():
    findings = [_finding("https://site.test/gone", f"https://site.test/p{i}") for i in range(7800)]
    (result,) = _results(findings, anchor="mkdocs.yml")
    assert result["properties"]["occurrences"] == 7800
    assert result["properties"]["distinct_source_pages"] == 7800
    assert len(result["properties"]["source_pages_sample"]) == 5
    assert result["message"]["text"] == (
        "https://site.test/gone: HTTP 404. Found on 7800 pages, e.g. https://site.test/p0."
    )


def test_results_are_the_distinct_rule_target_pairs():
    findings = [
        *(_finding("https://site.test/a", f"https://site.test/p{i}") for i in range(4)),
        *(_finding("https://site.test/b", f"https://site.test/p{i}") for i in range(3)),
        # Both checks fire on a WAF block: two rules, one target.
        *(
            _finding("https://ext.test/waf", f"https://site.test/p{i}", issues=(HTTP_404, BLOCKED))
            for i in range(2)
        ),
    ]
    pairs = {(i.code, f.fetch.final_url) for f in findings for i in f.issues}
    results = _results(findings, anchor="mkdocs.yml")
    assert len(results) == len(pairs) == 4
    assert set(_hashes(results)) == pairs


def test_level_and_message_come_from_the_results_own_rule():
    findings = [_finding("https://ext.test/waf", issues=(HTTP_404, BLOCKED))]
    by_rule = {r["ruleId"]: r for r in _results(findings)}
    assert by_rule["HTTP_ERROR"]["level"] == "error"
    assert by_rule["ANTIBOT_BLOCKED"]["level"] == "warning"
    assert "anti-bot" not in by_rule["HTTP_ERROR"]["message"]["text"]
    assert "HTTP 404" not in by_rule["ANTIBOT_BLOCKED"]["message"]["text"]


def test_level_is_the_worst_seen_for_the_rule():
    # NETWORK_ERROR is an error, or a warning for an incomplete TLS chain.
    findings = [
        _finding("https://ext.test/x", "https://site.test/a",
                 issues=(("NETWORK_ERROR", "warning", "Incomplete chain"),)),
        _finding("https://ext.test/x", "https://site.test/b",
                 issues=(("NETWORK_ERROR", "error", "Connection refused"),)),
    ]
    (result,) = _results(findings)
    assert result["level"] == "error"


def test_errors_come_first():
    findings = [
        *(_finding("https://site.test/w", f"https://site.test/p{i}", issues=(BLOCKED,))
          for i in range(9)),
        _finding("https://site.test/e"),
    ]
    assert [r["level"] for r in _results(findings)] == ["error", "warning"]


# ---------- fingerprints ----------


def test_fingerprint_ignores_the_message_and_the_pages():
    # Counts, sample pages and wording change from run to run; the alert must not.
    before = [_finding("https://site.test/gone", "https://site.test/a")]
    after = [
        _finding("https://site.test/gone", f"https://site.test/other{i}",
                 issues=(("HTTP_ERROR", "error", "HTTP 410"),))
        for i in range(30)
    ]
    assert _hashes(_results(before)) == _hashes(_results(after))


def test_fingerprint_ignores_the_anchor():
    # The anchor file is never read: editing it, or choosing another one,
    # keeps every alert. upload-sarif's own hash would follow its line 1.
    findings = [_finding("https://site.test/gone")]
    assert (
        _hashes(_results(findings, anchor="README.md"))
        == _hashes(_results(findings, anchor="does/not/exist.yml"))
        == _hashes(_results(findings))
    )


def test_fingerprint_tells_rules_and_targets_apart():
    hashes = {
        fingerprint("HTTP_ERROR", "https://site.test/a"),
        fingerprint("HTTP_ERROR", "https://site.test/b"),
        fingerprint("ANTIBOT_BLOCKED", "https://site.test/a"),
    }
    assert len(hashes) == 3
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes)


# ---------- locations ----------


def test_with_an_anchor_no_location_is_a_url():
    # Code Scanning rejects the whole upload if any artifactLocation is http(s).
    findings = [_finding("https://site.test/gone", f"https://site.test/p{i}") for i in range(3)]
    (result,) = _results(findings, anchor="docs/mkdocs.yml")
    (location,) = result["locations"]
    assert location["physicalLocation"] == {
        "artifactLocation": {"uri": "docs/mkdocs.yml"},
        "region": {"startLine": 1},
    }
    assert location["logicalLocations"] == [
        {"name": "https://site.test/gone", "fullyQualifiedName": "https://site.test/gone",
         "kind": "url"}
    ]
    assert "relatedLocations" not in result
    uris = re.findall(r'"uri": "([^"]*)"', json.dumps(result))
    assert uris == ["docs/mkdocs.yml"]


def test_without_an_anchor_the_pages_are_locations():
    findings = [_finding("https://site.test/gone", f"https://site.test/p{i}") for i in range(3)]
    (result,) = _results(findings)
    (location,) = result["locations"]
    assert location["physicalLocation"] == {"artifactLocation": {"uri": "https://site.test/p0"}}
    related = result["relatedLocations"]
    assert [r["physicalLocation"]["artifactLocation"]["uri"] for r in related] == [
        "https://site.test/p1",
        "https://site.test/p2",
    ]
    assert [r["id"] for r in result["relatedLocations"]] == [1, 2]


def test_cli_passes_the_anchor(fixture_site, tmp_path):
    out = tmp_path / "report.sarif"
    argv = [fixture_site, "--format", "sarif", "-o", str(out), "--rate-limit", "0"]
    assert main([*argv, "--sarif-anchor", "./mkdocs.yml"]) == 1
    (result,) = json.loads(out.read_text(encoding="utf-8"))["runs"][0]["results"]
    assert result["locations"][0]["physicalLocation"]["artifactLocation"] == {"uri": "mkdocs.yml"}


# ---------- tool and rules ----------


def test_driver_names_the_tool():
    driver = _run([])["tool"]["driver"]
    assert driver["version"] == __version__
    assert driver["informationUri"] == PROJECT_URL


def test_every_rule_reads_like_a_sentence():
    rules = {r["id"]: r for r in _run([])["tool"]["driver"]["rules"]}
    assert set(rules) == set(CHECKS)
    for code, rule in rules.items():
        # Code Scanning requires all three, the descriptions up to 1024 characters.
        assert rule["shortDescription"]["text"] != code, code
        assert 0 < len(rule["shortDescription"]["text"]) <= 1024
        assert 0 < len(rule["fullDescription"]["text"]) <= 1024
        assert rule["help"]["text"].startswith(rule["fullDescription"]["text"])
        assert rule["helpUri"] == f"{PROJECT_URL}#built-in-checks"


def test_a_check_without_texts_still_gets_a_rule():
    findings = [_finding("https://site.test/x", issues=(("PLUGIN_CHECK", "warning", "odd"),))]
    rules = {r["id"]: r for r in _run(findings)["tool"]["driver"]["rules"]}
    assert rules["PLUGIN_CHECK"]["shortDescription"] == {"text": "PLUGIN_CHECK"}
