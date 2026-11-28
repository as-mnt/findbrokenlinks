"""tests/fixtures/site has exactly one broken link, and a crawl must say so.

The wheel smoke test (scripts/smoke-wheel.sh) and the GitHub Action
self-test (.github/workflows/action.yml) rely on that count; this test keeps
the fixture honest.
"""

from __future__ import annotations

import json

from findbrokenlinks.cli import main


def test_crawl_of_fixture_site_finds_exactly_one_error(fixture_site, tmp_path):
    out = tmp_path / "report.json"
    code = main([fixture_site, "--format", "json", "-o", str(out), "--rate-limit", "0"])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 1
    assert report["summary"]["total"] == 1
    assert report["summary"]["by_severity"]["error"] == 1
    (finding,) = report["findings"]
    assert finding["link_url"] == fixture_site + "missing.html"
    assert finding["source_page"] == fixture_site
    assert [issue["code"] for issue in finding["issues"]] == ["HTTP_ERROR"]
