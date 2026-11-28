"""Exit codes and --fail-on: the contract CI relies on.

0 — nothing at or above --fail-on; 1 — something is; 2 — bad arguments;
3 — the crawl failed or is incomplete. Every case runs through both the batch
path (json) and the streaming path (jsonl), which decide the code separately.
"""

from __future__ import annotations

import json

import pytest

import findbrokenlinks.cli as cli
import findbrokenlinks.crawler as crawler_mod
from findbrokenlinks.cli import main
from findbrokenlinks.models import FetchResult, Finding, Issue, LinkRef

PATHS = {"batch": "json", "streaming": "jsonl"}


def _finding(severity: str, n: int = 0) -> Finding:
    url = f"http://site.test/broken-{n}"
    return Finding(
        link=LinkRef(url=url, source_page="http://site.test/", anchor=None, tag="a"),
        fetch=FetchResult(
            url=url,
            final_url=url,
            status=404,
            redirect_chain=[url],
            headers={},
            body=None,
            elapsed_ms=1.0,
        ),
        issues=[Issue("TEST_CHECK", severity, f"{severity} finding")],  # type: ignore[arg-type]
    )


@pytest.fixture
def fake_crawl(monkeypatch):
    """Replace the crawl with one that yields findings of the given severities
    (through on_finding too, as the real one does) and reports internal errors."""

    def install(severities, internal=(), raises=None):
        async def crawl(config, on_finding=None, internal_errors=None):
            if raises is not None:
                raise raises
            findings = [_finding(s, i) for i, s in enumerate(severities)]
            for f in findings:
                if on_finding is not None:
                    on_finding(f)
            if internal_errors is not None:
                internal_errors.extend(internal)
            return findings

        monkeypatch.setattr(cli, "crawl", crawl)

    return install


def _run(path: str, tmp_path, *extra: str) -> tuple[int, object]:
    out = tmp_path / f"report.{PATHS[path]}"
    code = main(["http://site.test/", "--format", PATHS[path], "-o", str(out), *extra])
    return code, out


# ---- 0 / 1: the --fail-on threshold ----

@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    ("severities", "fail_on", "expected"),
    [
        ([], "error", 0),
        ([], "warning", 0),
        (["info"], "warning", 0),
        (["warning"], "error", 0),
        (["warning"], "warning", 1),
        (["error"], "error", 1),
        (["error"], "warning", 1),
        (["info", "warning"], "error", 0),
        (["warning", "error"], "error", 1),
        (["info", "warning", "error"], "never", 0),
    ],
)
def test_fail_on_threshold(path, severities, fail_on, expected, fake_crawl, tmp_path):
    fake_crawl(severities)
    code, out = _run(path, tmp_path, "--fail-on", fail_on)
    assert code == expected
    assert out.exists()  # the report is written whatever the verdict


@pytest.mark.parametrize("path", PATHS)
def test_default_fail_on_is_error(path, fake_crawl, tmp_path):
    fake_crawl(["warning"])
    assert _run(path, tmp_path)[0] == 0
    fake_crawl(["warning", "error"])
    assert _run(path, tmp_path)[0] == 1


# ---- 3: the crawl failed or is incomplete ----

@pytest.mark.parametrize("path", PATHS)
def test_crash_in_the_crawl_exits_3(path, fake_crawl, tmp_path, capsys):
    fake_crawl([], raises=RuntimeError("boom"))
    assert _run(path, tmp_path)[0] == 3
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert "internal error: RuntimeError: boom" in err


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("severities", [[], ["error"]])
def test_swallowed_failures_exit_3_and_still_write_the_report(
    path, severities, fake_crawl, tmp_path, capsys
):
    # 3 wins over 1: a report with holes can't vouch for "no broken links",
    # and a found error is in the report anyway.
    fake_crawl(severities, internal=["http://site.test/x: KeyError: 'href'"])
    code, out = _run(path, tmp_path, "--fail-on", "never")
    assert code == 3
    assert out.exists()
    err = capsys.readouterr().err
    assert "1 failure(s) inside the crawl, the report is incomplete" in err
    assert "http://site.test/x: KeyError: 'href'" in err


def test_bug_while_processing_one_url_exits_3(fixture_site, tmp_path, monkeypatch, capsys):
    # The real crawler: the worker logs the exception and goes on, so before
    # exit code 3 such a bug only made the report silently shorter.
    real_process = crawler_mod._process

    async def flaky_process(state, url, **kw):
        if url.endswith("/about.html"):
            raise KeyError("simulated bug")
        await real_process(state, url, **kw)

    monkeypatch.setattr(crawler_mod, "_process", flaky_process)
    out = tmp_path / "report.json"
    code = main([fixture_site, "--format", "json", "-o", str(out), "--rate-limit", "0"])

    assert code == 3
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["total"] == 1  # missing.html is still reported
    assert f"{fixture_site}about.html: KeyError" in capsys.readouterr().err


# ---- 2: bad arguments ----

@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--format", "xml"], "unknown format 'xml'"),  # was exit 1 before
        (["-o", "{user}.json", "--format", "json"], "unknown placeholder"),  # was exit 1
        (["--fail-on", "sometimes"], "--fail-on"),
    ],
)
def test_bad_arguments_exit_2(argv, message, fake_crawl, capsys):
    fake_crawl([])
    with pytest.raises(SystemExit) as exc:
        main(["http://site.test/", *argv])
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


# ---- end to end, real crawl of tests/fixtures/site (one error) ----

@pytest.mark.parametrize("path", PATHS)
def test_fixture_site_exit_codes(path, fixture_site, tmp_path):
    out = tmp_path / f"report.{PATHS[path]}"
    argv = [fixture_site, "--format", PATHS[path], "-o", str(out), "--rate-limit", "0"]
    assert main(argv) == 1
    assert main([*argv, "--fail-on", "never"]) == 0
