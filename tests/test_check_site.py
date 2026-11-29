""".github/workflows/check-site.yml: its form against the CLI, and
scripts/check_site_args.py, which turns the form into the action's args."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shlex
from pathlib import Path

import pytest
import yaml

from findbrokenlinks.cli import build_parser
from findbrokenlinks.reporters import REGISTRY as REPORTERS

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "check-site.yml"
_spec = importlib.util.spec_from_file_location(
    "check_site_args", ROOT / "scripts" / "check_site_args.py"
)
assert _spec and _spec.loader
check_site_args = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_site_args)

# Fields the workflow hands to the action's own inputs, not to args.
ACTION_INPUTS = {"url", "mode", "fail-on", "formats"}
# CLI options the form leaves out, and why.
SET_ASIDE = {
    "--output": "the action writes the reports",
    "--output-dir": "the action picks the directory; report-dir names it",
    "--sarif-anchor": "the SARIF is not uploaded from this workflow",
    "--log-file": "the step log has it all",
    "--patterns": "it could only name a file of this repository",
}
# Text fields whose empty default stands for the CLI's: the user agent names
# the version, the check lists default to "all".
EMPTY_MEANS_DEFAULT = {"user-agent", "enable-checks", "disable-checks"}
GITHUB_MAX_INPUTS = 25


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def form(workflow) -> dict:
    on = workflow.get("on") or workflow[True]  # YAML 1.1 reads a bare `on` as true
    return on["workflow_dispatch"]["inputs"]


def _option_actions() -> dict[str, argparse.Action]:
    """Long option -> argparse action, for every option of the CLI."""
    actions = {}
    for action in build_parser()._actions:
        if isinstance(action, (argparse._HelpAction, argparse._VersionAction)):
            continue
        longs = [o for o in action.option_strings if o.startswith("--")]
        if longs:
            actions[longs[0]] = action
    return actions


def _form_defaults(form: dict) -> dict:
    """What toJSON(inputs) holds when every field keeps its default."""
    return {name: spec.get("default", "") for name, spec in form.items() if name != "url"}


def _steps(workflow: dict) -> list[dict]:
    return workflow["jobs"]["check"]["steps"]


def test_the_form_fits_githubs_limit(form):
    assert len(form) <= GITHUB_MAX_INPUTS


def test_every_cli_option_is_in_the_form_or_set_aside():
    in_form = {
        *check_site_args.VALUES.values(),
        *check_site_args.FLAGS.values(),
        *check_site_args.NEGATED.values(),
        "--mode",
        "--fail-on",
        "--format",
    }
    options = set(_option_actions())
    assert not in_form & set(SET_ASIDE)
    # A new CLI option fails here until it gets a field or a reason.
    assert in_form | set(SET_ASIDE) == options, options ^ (in_form | set(SET_ASIDE))


def test_every_field_reaches_the_crawler_or_the_action(form, workflow):
    by_script = {
        *check_site_args.VALUES,
        *check_site_args.FLAGS,
        *check_site_args.NEGATED,
        "args",
    }
    assert set(form) == by_script | ACTION_INPUTS
    (action_step,) = [s for s in _steps(workflow) if s.get("uses") == "./"]
    for name in ACTION_INPUTS:
        assert action_step["with"][name] == f"${{{{ inputs.{name} }}}}"
    assert action_step["with"]["args"] == "${{ steps.options.outputs.args }}"


def test_the_form_defaults_are_the_clis(form):
    # The arguments the form's defaults produce must parse to the CLI's own
    # defaults: what the form shows is what a run without it gets.
    args = check_site_args.build_args(_form_defaults(form))
    with_form = vars(build_parser().parse_args([*args, "http://x/"]))
    without = vars(build_parser().parse_args(["http://x/"]))
    assert with_form == without

    for name in EMPTY_MEANS_DEFAULT:
        assert form[name]["default"] == ""


def test_field_types(form):
    actions = _option_actions()
    for name, option in check_site_args.VALUES.items():
        expected = "string" if name in EMPTY_MEANS_DEFAULT else "number"
        assert form[name].get("type", "string") == expected, name
        if expected == "number":
            assert actions[option].type is not None, option
    for name in [*check_site_args.FLAGS, *check_site_args.NEGATED]:
        assert form[name]["type"] == "boolean", name
    for name in ("mode", "fail-on"):
        assert form[name]["type"] == "choice"
        choices = actions["--" + name].choices
        assert choices is not None
        assert set(form[name]["options"]) == set(choices)
    assert form["mode"]["default"] == actions["--mode"].default
    # Deliberately not the CLI's "error": checking someone else's site should
    # not fail this repository's run.
    assert form["fail-on"]["default"] == "never"
    assert set(form["formats"]["default"].split(",")) <= set(REPORTERS)
    assert form["url"]["required"] is True


def test_the_form_is_json_in_env_not_in_the_script(workflow):
    (step,) = [s for s in _steps(workflow) if s.get("id") == "options"]
    assert step["env"] == {"INPUTS": "${{ toJSON(inputs) }}"}
    for s in _steps(workflow):
        assert "${{" not in s.get("run", ""), s


def test_no_form_adds_nothing():
    # A run without the form (schedule): inputs is empty, the CLI defaults apply.
    assert check_site_args.build_args({}) == []


def test_fields_become_options():
    args = check_site_args.build_args(
        {
            "depth": 2,
            "rate-limit": 0.5,
            "user-agent": "Mozilla/5.0 (it's \"me\")",
            "disable-checks": "ANTIBOT_BLOCKED",
            "insecure": True,
            "verbose": "true",  # github.event.inputs has strings
            "use-sitemap": False,
            "soft404-probe": "false",
            "enable-checks": "",
            "args": "--max-pages 50 --user-agent 'a b'",
        }
    )
    assert args == [
        "--depth", "2",
        "--rate-limit", "0.5",
        "--user-agent", "Mozilla/5.0 (it's \"me\")",
        "--disable-checks", "ANTIBOT_BLOCKED",
        "--insecure",
        "--verbose",
        "--no-soft404-probe",
        "--max-pages", "50", "--user-agent", "a b",
    ]
    # The action splits args like a shell: the user agent stays one word.
    assert shlex.split(shlex.join(args)) == args


def test_main_writes_the_output(tmp_path, monkeypatch, capsys):
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("INPUTS", json.dumps({"depth": 1, "user-agent": "a b"}))
    assert check_site_args.main() == 0
    assert output.read_text() == "args=--depth 1 --user-agent 'a b'\n"


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        ({"user-agent": "x\nreport-dir=/tmp"}, "line break"),
        ({"args": "--user-agent 'unclosed"}, "No closing quotation"),
    ],
)
def test_main_refuses(inputs, message, tmp_path, monkeypatch, capsys):
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("INPUTS", json.dumps(inputs))
    assert check_site_args.main() == 2
    assert not output.exists()
    assert message in capsys.readouterr().out


def test_inputs_as_github_sends_them():
    # toJSON(inputs) of a live run (gh workflow run … -f depth=1
    # -f disable-checks=ANTIBOT_BLOCKED, run 46178931307): numbers come as
    # strings, checkboxes as booleans, empty text fields not at all.
    inputs = {
        "url": "https://example.com", "mode": "internal+external", "fail-on": "never",
        "depth": "1", "max-pages": "10000", "rate-limit": "5", "concurrency": "10",
        "timeout": "15", "max-redirects": "10", "max-body-bytes": "1048576",
        "redirect-chain-threshold": "3", "use-sitemap": False, "ignore-robots": False,
        "insecure": False, "soft404-probe": True, "verbose": False,
        "disable-checks": "ANTIBOT_BLOCKED", "formats": "html,csv",
    }
    assert shlex.join(check_site_args.build_args(inputs)) == (
        "--depth 1 --max-pages 10000 --rate-limit 5 --concurrency 10 --timeout 15 "
        "--max-redirects 10 --max-body-bytes 1048576 --redirect-chain-threshold 3 "
        "--disable-checks ANTIBOT_BLOCKED"
    )
