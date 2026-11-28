"""findbrokenlinks.gha, the GitHub Action's step, and its wiring in action.yml.

The self-test workflow (.github/workflows/action.yml) runs the action on real
runners; everything that can be checked without a runner is checked here.
"""

from __future__ import annotations

import io
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
import yaml

import findbrokenlinks.cli as cli
import findbrokenlinks.crawler as crawler_mod
from findbrokenlinks import gha, targets
from findbrokenlinks.models import FetchResult, Finding, Issue, LinkRef
from findbrokenlinks.reporters.base import get_reporter

ACTION_YML = Path(__file__).resolve().parent.parent / "action.yml"


# ---------- helpers ----------


def _read_outputs(path: Path) -> dict[str, str]:
    """Parse $GITHUB_OUTPUT written in the `name<<delimiter` form."""
    outputs: dict[str, str] = {}
    lines = iter(path.read_text(encoding="utf-8").splitlines()) if path.exists() else iter(())
    for line in lines:
        name, delimiter = line.split("<<", 1)
        value = []
        for v in lines:
            if v == delimiter:
                break
            value.append(v)
        outputs[name] = "\n".join(value)
    return outputs


def _env(tmp_path: Path, **inputs: str) -> dict[str, str]:
    env = {gha.env_name(name.replace("_", "-")): value for name, value in inputs.items()}
    env.setdefault(gha.env_name("output-dir"), str(tmp_path / "reports"))
    env["GITHUB_OUTPUT"] = str(tmp_path / "github_output")
    env["GITHUB_STEP_SUMMARY"] = str(tmp_path / "step_summary.md")
    env["RUNNER_TEMP"] = str(tmp_path / "runner_temp")
    return env


def _run(env: dict[str, str]) -> tuple[int, dict[str, str], str]:
    out = io.StringIO()
    code = gha.run(env, out)
    return code, _read_outputs(Path(env["GITHUB_OUTPUT"])), out.getvalue()


def _finding(
    final: str,
    *,
    source: str = "https://site.test/",
    link: str | None = None,
    issues: tuple[tuple[str, str], ...] = (("HTTP_ERROR", "error"),),
    status: int | None = 404,
) -> Finding:
    link = link or final
    return Finding(
        link=LinkRef(url=link, source_page=source, anchor=None, tag="a"),
        fetch=FetchResult(
            url=link,
            final_url=final,
            status=status,
            redirect_chain=[link] if link == final else [link, final],
            headers={},
            body=None,
            elapsed_ms=1.0,
        ),
        issues=[Issue(code, sev, f"{code} message") for code, sev in issues],  # type: ignore[arg-type]
    )


def _report(findings: list[Finding]) -> gha.Report:
    return gha.Report.from_grouped(json.loads(get_reporter("grouped-json").render(findings)))


# ---------- action.yml wiring ----------


@pytest.fixture(scope="module")
def action() -> dict:
    return yaml.safe_load(ACTION_YML.read_text(encoding="utf-8"))


def _step(action: dict, step_id: str) -> dict:
    (step,) = [s for s in action["runs"]["steps"] if s.get("id") == step_id]
    return step


def test_action_inputs_reach_the_module_with_the_same_defaults(action):
    inputs = action["inputs"]
    # python-version is used by action.yml itself (setup-python), not by gha.
    assert set(inputs) == set(gha.DEFAULTS) | {"python-version"}
    assert inputs["url"].get("required") is True
    env = _step(action, "run")["env"]
    for name, default in gha.DEFAULTS.items():
        assert str(inputs[name].get("default", "")) == default, name
        assert env[gha.env_name(name)] == f"${{{{ inputs.{name} }}}}", name


def test_action_outputs_come_from_the_module(action):
    assert tuple(action["outputs"]) == gha.OUTPUTS
    for name, spec in action["outputs"].items():
        assert spec["value"] == f"${{{{ steps.run.outputs.{name} }}}}", name


def test_action_scripts_never_expand_expressions(action):
    # ${{ }} inside run: is pasted into the script before bash sees it: a
    # crafted input would run as code. Inputs go through env: only.
    for step in action["runs"]["steps"]:
        assert "${{" not in step.get("run", ""), step.get("name")


def test_action_keeps_the_jobs_python_alone(action):
    setup = _step(action, "python")
    assert setup["uses"].startswith("actions/setup-python@")
    assert setup["with"]["update-environment"] is False


# ---------- inputs ----------


def test_defaults(tmp_path):
    inputs = gha.read_inputs({"INPUT_URL": "https://site.test/", "RUNNER_TEMP": str(tmp_path)})
    assert inputs.mode == "internal+external"
    assert inputs.fail_on == "error"
    assert inputs.formats == ("grouped-json", "sarif")
    assert inputs.args == ()
    assert inputs.output_dir == tmp_path / "findbrokenlinks" / "site.test"
    assert (inputs.summary, inputs.annotations, inputs.max_annotations) == (True, True, 10)


def test_empty_inputs_mean_defaults(tmp_path):
    env = {gha.env_name(name): "" for name in gha.DEFAULTS}
    env |= {"INPUT_URL": "https://site.test/", "RUNNER_TEMP": str(tmp_path)}
    assert gha.read_inputs(env) == gha.read_inputs(
        {"INPUT_URL": "https://site.test/", "RUNNER_TEMP": str(tmp_path)}
    )


def test_formats_are_added_to_the_required_ones():
    env = {"INPUT_URL": "https://site.test/", "INPUT_FORMATS": "html, sarif  csv"}
    inputs = gha.read_inputs(env)
    assert inputs.formats == ("grouped-json", "sarif", "html", "csv")


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("url", "", "input 'url' is required"),
        ("formats", "html,xml", "formats: unknown format 'xml'"),
        ("summary", "yes", "summary: expected true or false"),
        ("annotations", "1", "annotations: expected true or false"),
        ("max-annotations", "-1", "max-annotations: expected a whole number"),
        ("max-annotations", "ten", "max-annotations: expected a whole number"),
        ("max-annotations", "²", "max-annotations: expected a whole number"),  # was exit 3
        ("args", "--user-agent 'unclosed", "args: No closing quotation"),
        ("output-dir", "reports/{user}", "output-dir: unknown placeholder"),
        ("output-dir", "reports/{", "output-dir: invalid output path"),  # was exit 3
    ],
)
def test_bad_inputs(name, value, message):
    env = {"INPUT_URL": "https://site.test/", gha.env_name(name): value}
    with pytest.raises(gha.InputError, match=re.escape(message)):
        gha.read_inputs(env)


def test_booleans_ignore_case():
    env = {"INPUT_URL": "https://site.test/", "INPUT_SUMMARY": "FALSE", "INPUT_ANNOTATIONS": "True"}
    inputs = gha.read_inputs(env)
    assert (inputs.summary, inputs.annotations) == (False, True)


def test_args_are_split_like_a_shell():
    env = {"INPUT_URL": "https://site.test/", "INPUT_ARGS": "--user-agent 'my bot/1.0' -v"}
    assert gha.read_inputs(env).args == ("--user-agent", "my bot/1.0", "-v")


@pytest.mark.parametrize(
    ("args", "input_name"),
    [
        ("--format csv", "formats"),
        ("--format=csv", "formats"),
        ("--form csv", "formats"),  # argparse accepts the abbreviation
        ("-o report.tsv", "output-dir"),
        ("--output report.tsv", "output-dir"),
        ("--output-dir reports", "output-dir"),
        ("--mode page", "mode"),
        ("--mode internal+external", "mode"),  # even the default: it would override the input
        ("--fail-on never", "fail-on"),
        ("--sarif-anchor README.md", "sarif-anchor"),
    ],
)
def test_args_must_not_set_what_an_input_sets(args, input_name):
    env = {"INPUT_URL": "https://site.test/", "INPUT_ARGS": args}
    with pytest.raises(gha.InputError, match=f"use the '{input_name}' input"):
        gha.read_inputs(env)


@pytest.mark.parametrize("args", ["--help", "--version", "-h"])
def test_args_must_not_skip_the_crawl(args, capsys):
    with pytest.raises(gha.InputError, match="would skip the crawl"):
        gha.read_inputs({"INPUT_URL": "https://site.test/", "INPUT_ARGS": args})


@pytest.mark.parametrize("args", ["--no-such-option", "https://another.test/", "--depth -1"])
def test_args_the_cli_would_refuse(args, capsys):
    with pytest.raises(gha.InputError, match="not valid findbrokenlinks options"):
        gha.read_inputs({"INPUT_URL": "https://site.test/", "INPUT_ARGS": args})
    assert "error:" in capsys.readouterr().err  # argparse's own explanation


def test_output_dir_placeholders_and_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime(2026, 11, 28, 7, 5, 9)
    env = {"INPUT_URL": "https://Docs.Site.test/x", "INPUT_OUTPUT_DIR": "out/{host}_{date}"}
    assert gha.read_inputs(env, now=now).output_dir == tmp_path / "out/docs.site.test_2026-11-28"


def test_argv_puts_the_url_after_double_dash():
    env = {"INPUT_URL": "-v", "INPUT_OUTPUT_DIR": "/r/{{x}}", "INPUT_ARGS": "--depth 2"}
    argv = gha.read_inputs(env).argv()
    assert argv[-2:] == ["--", "-v"]
    assert argv[argv.index("--output-dir") + 1] == "/r/{{x}}"  # {x} after the CLI expands it
    assert argv[argv.index("--depth") + 1] == "2"


WORKFLOW = {
    "GITHUB_REPOSITORY": "owner/repo",
    "GITHUB_WORKFLOW_REF": "owner/repo/.github/workflows/links.yml@refs/heads/main",
}


def test_sarif_anchor_defaults_to_the_workflow_file():
    inputs = gha.read_inputs({"INPUT_URL": "https://site.test/", **WORKFLOW})
    assert inputs.sarif_anchor == ".github/workflows/links.yml"
    argv = inputs.argv()
    assert argv[argv.index("--sarif-anchor") + 1] == ".github/workflows/links.yml"


def test_sarif_anchor_input_wins():
    env = {"INPUT_URL": "https://site.test/", "INPUT_SARIF_ANCHOR": "mkdocs.yml", **WORKFLOW}
    assert gha.read_inputs(env).sarif_anchor == "mkdocs.yml"


@pytest.mark.parametrize(
    "ref",
    [
        "",  # a local run
        "other/repo/.github/workflows/links.yml@refs/heads/main",  # not this repository
        "owner/repo/@refs/heads/main",
    ],
)
def test_no_sarif_anchor_when_the_workflow_file_is_unknown(ref):
    env = {"INPUT_URL": "https://site.test/", "GITHUB_REPOSITORY": "owner/repo",
           "GITHUB_WORKFLOW_REF": ref}
    inputs = gha.read_inputs(env)
    assert inputs.sarif_anchor is None
    assert "--sarif-anchor" not in inputs.argv()


def test_warns_on_actions_when_the_sarif_has_no_anchor(fixture_site, tmp_path):
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0")
    env["GITHUB_ACTIONS"] = "true"
    _, outputs, stdout = _run(env)
    assert "::warning::findbrokenlinks: cannot tell this workflow's file" in stdout
    sarif = json.loads(Path(outputs["sarif-file"]).read_text(encoding="utf-8"))
    location = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == fixture_site  # by URL


def test_sarif_of_a_run_is_anchored_to_the_workflow(fixture_site, tmp_path):
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0") | WORKFLOW
    env["GITHUB_ACTIONS"] = "true"
    _, outputs, stdout = _run(env)
    assert "::warning" not in stdout
    sarif = json.loads(Path(outputs["sarif-file"]).read_text(encoding="utf-8"))
    location = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
    assert location == {
        "artifactLocation": {"uri": ".github/workflows/links.yml"},
        "region": {"startLine": 1},
    }


# ---------- runs on tests/fixtures/site ----------


def test_fixture_site_fails_with_one_error(fixture_site, tmp_path):
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0")
    code, outputs, stdout = _run(env)

    report_dir = tmp_path / "reports"
    assert code == 1
    assert outputs == {
        "report-dir": str(report_dir),
        "sarif-file": str(report_dir / "sarif.sarif"),
        "errors": "1",
        "warnings": "0",
        "broken-targets": "1",
        "summary-file": str(report_dir / "summary.md"),
        "exit-code": "1",
    }
    assert set(outputs) == set(gha.OUTPUTS)
    sarif = json.loads((report_dir / "sarif.sarif").read_text(encoding="utf-8"))
    assert len(sarif["runs"][0]["results"]) == 1

    summary = (report_dir / "summary.md").read_text(encoding="utf-8")
    assert Path(env["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8") == summary
    assert "**Failed:** 1 finding at or above `fail-on: error`." in summary
    assert f"`{fixture_site}missing.html`" in summary
    assert "| `HTTP_ERROR` | 1 | 1 |" in summary

    errors = [line for line in stdout.splitlines() if line.startswith("::error")]
    assert len(errors) == 1
    assert f"{fixture_site}missing.html: HTTP 404." in errors[0]
    assert "title=findbrokenlinks%3A HTTP_ERROR (404)" in errors[0]


def test_fail_on_never_passes_and_still_counts(fixture_site, tmp_path):
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0", fail_on="never", formats="csv")
    code, outputs, _ = _run(env)

    assert code == 0
    assert (outputs["exit-code"], outputs["errors"], outputs["broken-targets"]) == ("0", "1", "1")
    assert (tmp_path / "reports" / "csv.csv").is_file()
    summary = Path(outputs["summary-file"]).read_text(encoding="utf-8")
    assert "**Passed:** `fail-on: never`, findings do not fail the step." in summary
    assert "`csv.csv`" in summary


def test_summary_and_annotations_can_be_turned_off(fixture_site, tmp_path):
    env = _env(
        tmp_path, url=fixture_site, args="--rate-limit 0", summary="false", annotations="false"
    )
    code, outputs, stdout = _run(env)

    assert code == 1
    assert not Path(env["GITHUB_STEP_SUMMARY"]).exists()
    assert Path(outputs["summary-file"]).is_file()  # written either way
    assert "::error" not in stdout


def test_output_dir_braces_survive_the_cli(fixture_site, tmp_path):
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0")
    env[gha.env_name("output-dir")] = str(tmp_path / "{host}" / "{{literal}}")
    _run(env)
    assert (tmp_path / "127.0.0.1" / "{literal}" / "grouped-json.json").is_file()


@pytest.mark.parametrize("name", ["out}", "a}b}"])
def test_output_dir_with_a_closing_brace_only(fixture_site, tmp_path, name):
    # The CLI takes a path without "{" literally; doubling its "}" sent the
    # reports to "out}}", while the action read the empty "out}".
    report_dir = tmp_path / name
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0")
    env[gha.env_name("output-dir")] = str(report_dir)
    code, outputs, _ = _run(env)
    assert code == 1
    assert (report_dir / "grouped-json.json").is_file()
    assert (outputs["report-dir"], outputs["errors"]) == (str(report_dir), "1")


def test_bug_while_processing_a_url_exits_3_with_a_partial_report(
    fixture_site, tmp_path, monkeypatch
):
    real_process = crawler_mod._process

    async def flaky_process(state, url, **kw):
        if url.endswith("/about.html"):
            raise KeyError("simulated bug")
        await real_process(state, url, **kw)

    monkeypatch.setattr(crawler_mod, "_process", flaky_process)
    code, outputs, _ = _run(_env(tmp_path, url=fixture_site, args="--rate-limit 0"))

    assert code == 3
    assert (outputs["exit-code"], outputs["errors"]) == ("3", "1")
    summary = Path(outputs["summary-file"]).read_text(encoding="utf-8")
    assert "the crawl is incomplete (exit code 3)" in summary
    assert "missing.html" in summary


# ---------- runs that write no report ----------


def test_bad_input_exits_2(tmp_path):
    code, outputs, stdout = _run(_env(tmp_path, url=""))
    assert code == 2
    assert outputs == {"exit-code": "2"}
    assert "::error::findbrokenlinks: input 'url' is required" in stdout


def test_argument_the_cli_refuses_exits_2(tmp_path, capsys):
    code, outputs, _ = _run(_env(tmp_path, url="https://site.test/", mode="pages"))

    assert code == 2
    assert outputs["exit-code"] == "2"
    assert "errors" not in outputs and "sarif-file" not in outputs  # no report: empty, not 0
    summary = Path(outputs["summary-file"]).read_text(encoding="utf-8")
    assert "bad arguments (exit code 2), nothing was crawled" in summary
    assert "argument --mode: invalid choice: 'pages'" in capsys.readouterr().err


def test_url_without_scheme_fails_even_with_fail_on_never(tmp_path, capsys):
    # It used to be crawled as one NETWORK_ERROR finding: a green job, nothing checked.
    code, outputs, _ = _run(_env(tmp_path, url="docs.example.org", fail_on="never"))
    assert (code, outputs["exit-code"]) == (2, "2")
    assert "did you mean 'https://docs.example.org'?" in capsys.readouterr().err


def test_each_run_gets_its_own_default_directory(fixture_site, tmp_path):
    # Two runs in one job without output-dir: the second must neither mix its
    # reports with the first's nor remove them.
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0", formats="html")
    del env[gha.env_name("output-dir")]
    _, first, _ = _run(env)
    env = _env(tmp_path, url=fixture_site, args="--rate-limit 0")
    del env[gha.env_name("output-dir")]
    _, second, _ = _run(env)

    base = tmp_path / "runner_temp" / "findbrokenlinks"
    assert first["report-dir"] == str(base / "127.0.0.1")
    assert second["report-dir"] == str(base / "127.0.0.1-2")
    assert (base / "127.0.0.1" / "html.html").is_file()
    assert sorted(p.name for p in (base / "127.0.0.1-2").iterdir()) == [
        "grouped-json.json", "sarif.sarif", "summary.md"
    ]


def test_unparseable_url_exits_2_not_3(tmp_path, capsys):
    # The default report directory is named after the host, and urlsplit()
    # raised on this URL before the CLI could refuse it.
    env = _env(tmp_path, url="http://[::1/")
    del env[gha.env_name("output-dir")]
    code, outputs, _ = _run(env)
    assert (code, outputs["exit-code"]) == (2, "2")
    assert "invalid URL 'http://[::1/'" in capsys.readouterr().err


def test_bad_port_exits_2_before_the_crawl(tmp_path, capsys):
    code, outputs, _ = _run(_env(tmp_path, url="http://example.com:bad", fail_on="never"))
    assert (code, outputs["exit-code"]) == (2, "2")
    assert "invalid port in 'http://example.com:bad'" in capsys.readouterr().err


def test_crash_does_not_reuse_an_earlier_report(tmp_path, monkeypatch):
    # An earlier run left reports in the same directory. This run crashes
    # before writing any: its outputs must not come from the old files.
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    old = [_finding(f"https://site.test/broken-{i}") for i in range(99)]
    (report_dir / "grouped-json.json").write_text(get_reporter("grouped-json").render(old))
    (report_dir / "sarif.sarif").write_text(get_reporter("sarif").render(old))

    async def crash(config, on_finding=None, internal_errors=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "crawl", crash)
    code, outputs, _ = _run(_env(tmp_path, url="https://site.test/"))

    assert code == 3
    assert "errors" not in outputs and "sarif-file" not in outputs
    assert not (report_dir / "grouped-json.json").exists()
    summary = Path(outputs["summary-file"]).read_text(encoding="utf-8")
    assert "the crawl failed (exit code 3) and wrote no report" in summary


def test_rerun_removes_reports_of_every_format(fixture_site, tmp_path):
    # Two runs in one job with the same report-dir; the second does not ask for
    # html. The first run's html.html used to stay and reach the second run's
    # artifact.
    report_dir = tmp_path / "reports"
    _run(_env(tmp_path, url=fixture_site, args="--rate-limit 0", formats="html,junit"))
    assert (report_dir / "html.html").is_file()
    (report_dir / "notes.txt").write_text("not a report")

    _run(_env(tmp_path, url=fixture_site, args="--rate-limit 0"))

    files = sorted(p.name for p in report_dir.iterdir())
    assert files == ["grouped-json.json", "notes.txt", "sarif.sarif", "summary.md"]


def test_bug_in_the_action_exits_3_not_1(fixture_site, tmp_path, monkeypatch, capsys):
    # An unhandled exception would exit 1: "broken links found".
    def broken(**kwargs):
        raise ValueError("bug")

    monkeypatch.setattr(gha, "render_summary", broken)
    code, outputs, stdout = _run(_env(tmp_path, url=fixture_site, args="--rate-limit 0"))

    assert code == 3
    assert outputs["exit-code"] == "3"
    assert "::error::findbrokenlinks: internal error, see the step log" in stdout
    assert "ValueError: bug" in capsys.readouterr().err


def test_local_run_without_github_files(fixture_site, tmp_path):
    env = {"INPUT_URL": fixture_site, "INPUT_ARGS": "--rate-limit 0", "RUNNER_TEMP": str(tmp_path)}
    assert gha.run(env, io.StringIO()) == 1
    assert (tmp_path / "findbrokenlinks" / "127.0.0.1" / "summary.md").is_file()


# ---------- the report ----------


def test_counts_per_check_are_exact():
    findings = [
        *(_finding("https://site.test/a", source=f"https://site.test/p{i}") for i in range(3)),
        # A target blocked by a WAF: both checks fire on each link to it.
        *(
            _finding(
                "https://ext.test/b",
                source=f"https://site.test/p{i}",
                issues=(("HTTP_ERROR", "error"), ("ANTIBOT_BLOCKED", "warning")),
                status=403,
            )
            for i in range(2)
        ),
        _finding("https://ext.test/c", issues=(("REDIRECT_CHAIN", "warning"),), status=200),
    ]
    report = _report(findings)

    assert report.findings == {"error": 5, "warning": 1, "info": 0}
    assert report.targets == {"error": 2, "warning": 1}
    assert report.by_code == {
        "HTTP_ERROR": (5, 2),
        "ANTIBOT_BLOCKED": (2, 1),
        "REDIRECT_CHAIN": (1, 1),
    }
    assert report.failing("error") == 5
    assert report.failing("warning") == 6
    assert report.failing("never") == 0


def test_errors_come_before_more_frequent_warnings():
    findings = [
        *(
            _finding("https://site.test/w", source=f"https://site.test/p{i}",
                     issues=(("REDIRECT_CHAIN", "warning"),))
            for i in range(50)
        ),
        _finding("https://site.test/e"),
    ]
    assert [g["final_url"] for g in _report(findings).groups] == [
        "https://site.test/e",
        "https://site.test/w",
    ]


# ---------- annotations ----------


def test_annotations_are_capped_with_a_notice():
    findings = [_finding(f"https://site.test/e{i}") for i in range(15)]
    findings.append(_finding("https://site.test/w", issues=(("REDIRECT_CHAIN", "warning"),)))
    commands = gha.annotation_commands(_report(findings), limit=10, report_dir=Path("/r"))

    assert len(commands) == 11
    assert all(c.startswith("::error ") for c in commands[:10])
    assert commands[10].startswith("::notice ")
    assert "6 more targets with errors or warnings not annotated" in commands[10]
    assert "(max-annotations: 10;" in commands[10]
    assert "/r/grouped-json.json" in commands[10]


def test_annotations_stay_within_githubs_limit_per_level():
    # GitHub keeps 10 annotations per level in a step and drops the rest
    # silently (spike, roadmap stage 4). Asking for 30 must not make the notice
    # undercount what is missing.
    findings = [_finding(f"https://site.test/e{i:02}") for i in range(15)]
    findings += [
        _finding(f"https://site.test/w{i:02}", issues=(("REDIRECT_CHAIN", "warning"),))
        for i in range(15)
    ]
    commands = gha.annotation_commands(_report(findings), limit=30, report_dir=Path("/r"))

    levels = [c.split(" ", 1)[0] for c in commands]
    assert levels == ["::error"] * 10 + ["::warning"] * 10 + ["::notice"]
    assert "10 more targets with errors or warnings not annotated" in commands[-1]
    assert "GitHub keeps 10 errors and 10 warnings per step" in commands[-1]


def test_the_actions_own_warnings_count_against_the_limit(tmp_path, monkeypatch):
    # Without a workflow file to anchor the SARIF to, the action prints its own
    # ::warning first. With 10 target warnings after it GitHub dropped one
    # silently, and the notice said one target less was left out.
    findings = [
        _finding(f"https://site.test/w{i:02}", issues=(("REDIRECT_CHAIN", "warning"),))
        for i in range(12)
    ]

    async def fake_crawl(config, on_finding=None, internal_errors=None):
        return findings

    monkeypatch.setattr(cli, "crawl", fake_crawl)
    env = _env(tmp_path, url="https://site.test/", max_annotations="30") | {
        "GITHUB_ACTIONS": "true"
    }
    _, _, stdout = _run(env)

    warnings = [line for line in stdout.splitlines() if line.startswith("::warning")]
    assert len(warnings) == 10
    assert "cannot tell this workflow's file" in warnings[0]
    assert "3 more targets with errors or warnings not annotated" in stdout


def test_annotations_by_severity_and_none_at_zero():
    findings = [
        _finding("https://site.test/e"),
        _finding("https://site.test/w", issues=(("REDIRECT_CHAIN", "warning"),)),
        _finding("https://site.test/i", issues=(("SOME_INFO", "info"),)),
    ]
    report = _report(findings)
    commands = gha.annotation_commands(report, limit=10, report_dir=Path("/r"))
    assert [c.split(" ", 1)[0] for c in commands] == ["::error", "::warning"]  # no info
    assert gha.annotation_commands(report, limit=0, report_dir=Path("/r")) == []


def test_annotation_for_links_that_redirect_to_one_target():
    findings = [
        _finding("https://site.test/", link=f"https://site.test/old{i}",
                 source=f"https://site.test/p{i}", issues=(("REDIRECT_TO_HOME", "warning"),),
                 status=200)
        for i in range(3)
    ]
    (command,) = gha.annotation_commands(_report(findings), limit=10, report_dir=Path("/r"))
    assert "Linked as https://site.test/old0 and other URLs." in command
    assert "Found on 3 pages, e.g. https://site.test/p0." in command


def test_workflow_command_escaping():
    # A newline in text from the crawled site must not start a new command.
    command = gha.workflow_command("error", "a%b\r\n::set-env x", title="x: y, z")
    assert command == "::error title=x%3A y%2C z::a%25b%0D%0A::set-env x"
    assert "\n" not in command


# ---------- summary ----------


def _summary(report: gha.Report, **kwargs) -> str:
    defaults = dict(url="https://site.test/", exit_code=1, fail_on="error",
                    report=report, report_dir=Path("/r"), files=["grouped-json.json"])
    return gha.render_summary(**(defaults | kwargs))


def test_summary_escapes_markdown_in_urls():
    report = _report([_finding("https://site.test/a|b`c d")])
    summary = _summary(report)
    (row,) = [line for line in summary.splitlines() if "site.test/a" in line]
    assert "`https://site.test/a%7Cb%60c%20d`" in row
    assert row.count("|") == 8  # 7 cells: no pipe from the URL splits one


def test_summary_size_is_bounded():
    # Many targets with URLs over MAX_URL_CHARS, each linked from more pages and
    # under more URLs than the summary shows.
    long = "x" * (3 * targets.MAX_URL_CHARS)
    findings = [
        _finding(f"https://site.test/{i}/{long}", link=f"https://site.test/{i}/{j}/{long}",
                 source=f"https://site.test/page{j}/{long}")
        for i in range(300)
        for j in range(6)
    ]
    summary = _summary(_report(findings))
    assert len(summary.encode()) < 64 * 1024 < gha.STEP_SUMMARY_LIMIT
    assert "Top 20 of 300 targets; all of them are in `grouped-json.json`." in summary


@pytest.mark.parametrize(
    ("exit_code", "fail_on", "with_report", "text"),
    [
        (0, "error", False, "**Passed:** no findings."),
        (0, "error", True, "**Passed:** nothing at or above `fail-on: error`."),
        (1, "warning", True, "**Failed:** 1 finding at or above `fail-on: warning`."),
        (2, "error", False, "**Failed:** bad arguments (exit code 2)"),
        (3, "error", False, "**Failed:** the crawl failed (exit code 3) and wrote no report."),
        (3, "error", True, "**Failed:** the crawl is incomplete (exit code 3)"),
    ],
)
def test_summary_verdicts(exit_code, fail_on, with_report, text):
    findings = [_finding("https://site.test/w", issues=(("REDIRECT_CHAIN", "warning"),))]
    report = _report(findings) if with_report else None
    assert text in _summary(report, exit_code=exit_code, fail_on=fail_on, files=[])
