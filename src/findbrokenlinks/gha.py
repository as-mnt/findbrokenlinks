"""GitHub Action: ``python -m findbrokenlinks.gha``, run by ``action.yml``.

action.yml only installs the package. Everything else the action does lives
here, under pytest:

1. read the inputs from ``INPUT_*`` environment variables. A composite action
   does not get them automatically: action.yml maps each input in ``env:``,
   never through ``${{ }}`` inside a script (script injection);
2. run the crawl in-process through ``cli.main``, always writing
   ``grouped-json`` and ``sarif`` (plus the ``formats`` input) to
   ``output-dir``;
3. read ``grouped-json`` back and write the step outputs, the job summary (also
   to ``summary.md`` in ``output-dir``) and annotations for the top targets;
4. exit with the CLI's code, 0/1/2/3 as in README "Exit codes".

Words used in the summary: a *finding* is one link on one page; a *target* is
a distinct ``final_url``, one group of grouped-json.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import tempfile
import traceback
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from findbrokenlinks import cli
from findbrokenlinks.models import SEVERITY_RANK
from findbrokenlinks.reporters import REGISTRY as REPORTER_REGISTRY
from findbrokenlinks.targets import describe_target, shorten

# Always written: the outputs, the summary and the annotations come from
# grouped-json; sarif is for github/codeql-action/upload-sarif.
REQUIRED_FORMATS = ("grouped-json", "sarif")

# Defaults of the inputs read here. action.yml repeats them for the Actions UI;
# tests/test_gha.py checks that the two agree. An empty input means its
# default, so `mode: ''` behaves like no `mode` at all.
DEFAULTS: Mapping[str, str] = {
    "url": "",
    "mode": "internal+external",
    "fail-on": "error",
    "formats": "",
    "args": "",
    "output-dir": "",  # a new $RUNNER_TEMP/findbrokenlinks/<host> per run
    "sarif-anchor": "",  # the workflow file, see _workflow_file()
    "summary": "true",
    "annotations": "true",
    "max-annotations": "10",
}

OUTPUTS = (
    "exit-code",
    "errors",
    "warnings",
    "broken-targets",
    "report-dir",
    "sarif-file",
    "summary-file",
)

SUMMARY_FILE = "summary.md"

# The summary stays small by construction: at most SUMMARY_TARGETS targets, at
# most SUMMARY_SAMPLES pages and link URLs for each, URLs cut to targets.MAX_URL_CHARS.
# GitHub does not show a step summary over 1 MiB; tests/test_gha.py checks
# that the worst case stays far below it.
SUMMARY_TARGETS = 20
SUMMARY_SAMPLES = 3
STEP_SUMMARY_LIMIT = 1024 * 1024

# GitHub keeps the first 10 annotations of each level (error, warning, notice)
# in a step and the first 50 in a job, and drops the rest without a word: they
# stay in the log only. Not documented; measured in roadmap stage 4 (spike).
# Annotating more would make the "N more not annotated" notice lie.
GITHUB_ANNOTATIONS_PER_LEVEL = 10

# CLI options that an input sets, by argparse dest -> the input.
_RESERVED_OPTIONS = {
    "format": "formats",
    "output": "output-dir",
    "output_dir": "output-dir",
    "mode": "mode",
    "fail_on": "fail-on",
    "sarif_anchor": "sarif-anchor",
}
_UNSET = object()
_RANK: dict[str, int] = {sev: rank for sev, rank in SEVERITY_RANK.items()}


class InputError(Exception):
    """A bad action input: an ::error:: annotation and exit code 2."""


# ---------- inputs ----------


@dataclass(frozen=True)
class Inputs:
    url: str
    mode: str
    fail_on: str
    formats: tuple[str, ...]  # every format to write, REQUIRED_FORMATS first
    args: tuple[str, ...]
    output_dir: Path  # absolute, placeholders already expanded
    sarif_anchor: str | None  # None: not known, the SARIF stays located by URL
    summary: bool
    annotations: bool
    max_annotations: int

    def argv(self) -> list[str]:
        # The URL goes after `--`, so a value like `-v` can't pass for an
        # option. The CLI expands {placeholders} in --output-dir once more, but
        # only a path with "{" (cli._expand_template): then doubled braces make
        # it give back the path expanded here. A path with only "}" is taken
        # as it is, so doubling would send the reports to "out}}".
        output_dir = str(self.output_dir)
        if "{" in output_dir:
            output_dir = output_dir.replace("{", "{{").replace("}", "}}")
        return [
            "--mode", self.mode,
            "--fail-on", self.fail_on,
            "--format", ",".join(self.formats),
            "--output-dir", output_dir,
            *(("--sarif-anchor", self.sarif_anchor) if self.sarif_anchor else ()),
            *self.args,
            "--",
            self.url,
        ]


def env_name(name: str) -> str:
    """The environment variable action.yml passes an input in."""
    return "INPUT_" + name.upper().replace("-", "_")


def read_inputs(env: Mapping[str, str], *, now: datetime | None = None) -> Inputs:
    def get(name: str) -> str:
        return env.get(env_name(name), "").strip() or DEFAULTS[name]

    url = get("url")
    if not url:
        raise InputError("input 'url' is required")
    return Inputs(
        url=url,
        mode=get("mode"),  # mode and fail-on: argparse checks the choices
        fail_on=get("fail-on"),
        formats=_formats(get("formats")),
        args=_args(get("args")),
        output_dir=_output_dir(get("output-dir"), url, env, now or datetime.now()),
        sarif_anchor=get("sarif-anchor") or _workflow_file(env),  # the CLI checks the path
        summary=_bool("summary", get("summary")),
        annotations=_bool("annotations", get("annotations")),
        max_annotations=_count("max-annotations", get("max-annotations")),
    )


def _formats(value: str) -> tuple[str, ...]:
    extra = [f for f in re.split(r"[\s,]+", value) if f]
    for fmt in extra:
        if fmt not in REPORTER_REGISTRY:
            available = ", ".join(sorted(REPORTER_REGISTRY))
            raise InputError(f"formats: unknown format {fmt!r}; available: {available}")
    return tuple(dict.fromkeys([*REQUIRED_FORMATS, *extra]))


def _args(value: str) -> tuple[str, ...]:
    try:
        args = shlex.split(value)
    except ValueError as e:
        raise InputError(f"args: {e}") from e
    _check_args(args)
    return tuple(args)


def _check_args(args: list[str]) -> None:
    """Refuse options in `args` that an input sets, and anything the CLI would
    refuse. The CLI's own parser does the parsing, so the abbreviations argparse
    accepts (`--form csv` for `--format csv`) are caught too."""
    parser = cli.build_parser()
    parser.set_defaults(**dict.fromkeys(_RESERVED_OPTIONS, _UNSET))
    try:
        parsed = parser.parse_args([*args, "--", "http://args.check.invalid/"])
    except SystemExit as e:
        if e.code == 0:  # --help / --version: printed, and the step would pass unchecked
            raise InputError("args: --help and --version would skip the crawl") from None
        raise InputError("args: not valid findbrokenlinks options, see the error above") from None
    for dest, input_name in _RESERVED_OPTIONS.items():
        if getattr(parsed, dest) is not _UNSET:
            option = "--" + dest.replace("_", "-")
            raise InputError(f"args: {option} is set by the action, use the {input_name!r} input")


def _output_dir(value: str, url: str, env: Mapping[str, str], now: datetime) -> Path:
    if not value:
        return _new_default_dir(env, cli._host_from_url(url))
    try:
        expanded = cli._expand_template(value, host=cli._host_from_url(url), start=now)
    except cli.UsageError as e:
        raise InputError(f"output-dir: {e}") from e
    return Path(expanded).absolute()


def _new_default_dir(env: Mapping[str, str], host: str) -> Path:
    """$RUNNER_TEMP/findbrokenlinks/<host>, or <host>-2, -3, …: the first one
    that does not exist yet. Each run in a job gets its own directory, so a later
    run neither mixes its reports with an earlier one's nor removes them. The
    steps of a job run one after another and the runner empties RUNNER_TEMP for
    every job."""
    runner_temp = env.get("RUNNER_TEMP") or tempfile.gettempdir()
    base = (Path(runner_temp) / "findbrokenlinks").absolute()
    path, n = base / host, 1
    while path.exists():
        n += 1
        path = base / f"{host}-{n}"
    return path


def _workflow_file(env: Mapping[str, str]) -> str | None:
    """The running workflow's file, the default SARIF anchor: it exists in the
    repository at the analyzed commit, which an anchor must. GITHUB_WORKFLOW_REF
    is "owner/repo/.github/workflows/links.yml@refs/heads/main"."""
    repo = env.get("GITHUB_REPOSITORY", "")
    path = env.get("GITHUB_WORKFLOW_REF", "").partition("@")[0]
    prefix = f"{repo}/"
    if repo and path.startswith(prefix) and len(path) > len(prefix):
        return path[len(prefix):]
    return None


def _bool(name: str, value: str) -> bool:
    lowered = value.lower()
    if lowered not in ("true", "false"):
        raise InputError(f"{name}: expected true or false, got {value!r}")
    return lowered == "true"


def _count(name: str, value: str) -> int:
    # isdigit() alone takes "²" and other Unicode digits, which int() refuses.
    if not (value.isascii() and value.isdigit()):
        raise InputError(f"{name}: expected a whole number >= 0, got {value!r}")
    return int(value)


# ---------- the report ----------


def _target_order(group: Mapping[str, Any]) -> tuple[int, int, str]:
    """Most severe first, then the most links."""
    return (-_RANK.get(group["severity"], 0), -group["occurrences"], group["final_url"])


@dataclass(frozen=True)
class Report:
    """grouped-json, in the shape the outputs, summary and annotations need."""

    groups: list[dict[str, Any]]  # sorted by _target_order
    findings: Counter[str]  # severity -> findings
    targets: Counter[str]  # worst severity of the target -> targets
    by_code: dict[str, tuple[int, int]]  # check code -> (findings, targets), most findings first

    @classmethod
    def from_grouped(cls, data: Mapping[str, Any]) -> Report:
        groups = sorted(data["groups"], key=_target_order)
        findings: Counter[str] = Counter()
        targets: Counter[str] = Counter()
        code_findings: Counter[str] = Counter()
        code_targets: Counter[str] = Counter()
        for g in groups:
            findings.update(g["severity_distribution"])
            targets[g["severity"]] += 1
            for code, n in g["issue_code_counts"].items():
                code_findings[code] += n
                code_targets[code] += 1
        by_code = {
            code: (code_findings[code], code_targets[code])
            for code in sorted(code_findings, key=lambda c: (-code_findings[c], c))
        }
        return cls(groups, findings, targets, by_code)

    @classmethod
    def load(cls, path: Path) -> Report | None:
        if not path.is_file():
            return None
        return cls.from_grouped(json.loads(path.read_text(encoding="utf-8")))

    def failing(self, fail_on: str) -> int:
        """Findings at or above the --fail-on threshold."""
        threshold = cli._FAIL_ON_RANK.get(fail_on)
        if threshold is None:
            return 0
        return sum(n for sev, n in self.findings.items() if _RANK.get(sev, 0) >= threshold)


# ---------- GitHub: outputs, workflow commands ----------


def set_output(env: Mapping[str, str], name: str, value: str) -> None:
    """Append to $GITHUB_OUTPUT, in the delimiter form @actions/core uses: safe
    for any value. Without $GITHUB_OUTPUT (a local run) there is nowhere to write."""
    path = env.get("GITHUB_OUTPUT")
    if not path:
        return
    delimiter = f"findbrokenlinks_{uuid.uuid4().hex}"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def workflow_command(command: str, message: str, **properties: str) -> str:
    """`::command key=value,...::message`, escaped as @actions/core escapes it
    (toolkit, packages/core/src/command.ts). URLs and messages come from the
    crawled site: a newline in one must not end the command and start another."""
    props = ",".join(f"{key}={_escape_property(value)}" for key, value in properties.items())
    head = f"{command} {props}" if props else command
    return f"::{head}::{_escape_data(message)}"


# ---------- summary ----------

# Markdown breaks on these inside a code span or a table cell. In a URL the
# percent-encoded form names the same resource.
_MD_UNSAFE = {"`": "%60", "|": "%7C", "\n": "%0A", "\r": "%0D", "\t": "%09", " ": "%20"}


def _md_code(text: str) -> str:
    """A URL, a check code or a status as a markdown code span."""
    return "`" + shorten("".join(_MD_UNSAFE.get(c, c) for c in text)) + "`"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _status(group: Mapping[str, Any]) -> str:
    """HTTP statuses and network errors seen for a target: '404', 'dns', '403, 404'."""
    parts = [s for s in group["statuses"] if s != "null"] + list(group["errors"])
    return ", ".join(parts) or "-"


def _samples(values: Sequence[str], total: int, exclude: str | None = None) -> list[str]:
    """Up to SUMMARY_SAMPLES of a group's sample values; '…' when there are more."""
    candidates = [v for v in values if v != exclude]
    shown = [_md_code(v) for v in candidates[:SUMMARY_SAMPLES]]
    if shown and (len(candidates) > len(shown) or total > len(values)):
        shown.append("…")
    return shown


def _verdict(exit_code: int, fail_on: str, report: Report | None) -> str:
    if exit_code == cli.EXIT_USAGE:
        return "**Failed:** bad arguments (exit code 2), nothing was crawled. See the step log."
    if exit_code == cli.EXIT_INTERNAL:
        if report is None:
            return (
                "**Failed:** the crawl failed (exit code 3) and wrote no report. "
                "See the step log."
            )
        return (
            "**Failed:** the crawl is incomplete (exit code 3): some URLs could not be "
            "processed, the step log lists them. The numbers below are a lower bound."
        )
    if exit_code == cli.EXIT_FINDINGS and report is not None:
        failing = _plural(report.failing(fail_on), "finding")
        return f"**Failed:** {failing} at or above `fail-on: {fail_on}`."
    if exit_code == cli.EXIT_OK:
        if report is None or not report.groups:
            return "**Passed:** no findings."
        if fail_on == "never":
            return "**Passed:** `fail-on: never`, findings do not fail the step."
        return f"**Passed:** nothing at or above `fail-on: {fail_on}`."
    return f"**Failed:** exit code {exit_code}."


def render_summary(
    *,
    url: str,
    exit_code: int,
    fail_on: str,
    report: Report | None,
    report_dir: Path,
    files: Sequence[str],
) -> str:
    lines = [f"## findbrokenlinks: {_md_code(url)}", "", _verdict(exit_code, fail_on, report), ""]
    if report is not None and report.groups:
        severities = ("error", "warning", "info")
        lines += [
            "| | Errors | Warnings | Info |",
            "|---|---:|---:|---:|",
            "| Findings (links on pages) | "
            + " | ".join(str(report.findings[s]) for s in severities) + " |",
            "| Targets (distinct final URLs) | "
            + " | ".join(str(report.targets[s]) for s in severities) + " |",
            "",
            "| Check | Findings | Targets |",
            "|---|---:|---:|",
            *(f"| {_md_code(code)} | {f} | {t} |" for code, (f, t) in report.by_code.items()),
            "",
            "| | Target | Status | Checks | Links | Pages | Found on |",
            "|---|---|---|---|---:|---:|---|",
        ]
        for g in report.groups[:SUMMARY_TARGETS]:
            target = _md_code(g["final_url"])
            linked_as = _samples(g["link_urls_sample"], g["distinct_link_urls"], g["final_url"])
            if linked_as:
                target += "<br>linked as " + ", ".join(linked_as)
            pages = _samples(g["source_pages_sample"], g["distinct_source_pages"])
            lines.append(
                f"| {g['severity']} | {target} | {_md_code(_status(g))} "
                f"| {', '.join(_md_code(c) for c in g['issue_codes'])} "
                f"| {g['occurrences']} | {g['distinct_source_pages']} | {'<br>'.join(pages)} |"
            )
        lines.append("")
        if len(report.groups) > SUMMARY_TARGETS:
            lines += [
                f"Top {SUMMARY_TARGETS} of {len(report.groups)} targets; "
                f"all of them are in `{cli.report_file_name('grouped-json')}`.",
                "",
            ]
    if files:
        names = ", ".join(f"`{name}`" for name in files)
        lines.append(f"Reports: {names} in {_md_code(str(report_dir))} (the `report-dir` output).")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------- annotations ----------


def annotation_commands(
    report: Report,
    *,
    limit: int,
    report_dir: Path,
    printed: Mapping[str, int] | None = None,
) -> list[str]:
    """::error / ::warning for the top `limit` targets, most severe first, at
    most GITHUB_ANNOTATIONS_PER_LEVEL of each level, and a ::notice that names
    how many were left out. `printed`: annotations of each level the action has
    already printed in this step; they count against GitHub's limit too."""
    groups = [g for g in report.groups if g["severity"] in ("error", "warning")]
    chosen: list[dict[str, Any]] = []
    per_level: Counter[str] = Counter(printed or {})
    for g in groups:
        if len(chosen) == limit:
            break
        if per_level[g["severity"]] < GITHUB_ANNOTATIONS_PER_LEVEL:
            chosen.append(g)
            per_level[g["severity"]] += 1
    commands = [
        workflow_command(g["severity"], describe_target(g), title=_annotation_title(g))
        for g in chosen
    ]
    left_out = len(groups) - len(chosen)
    if left_out and limit:
        grouped = report_dir / cli.report_file_name("grouped-json")
        commands.append(
            workflow_command(
                "notice",
                f"{_plural(left_out, 'more target')} with errors or warnings not annotated "
                f"(max-annotations: {limit}; GitHub keeps {GITHUB_ANNOTATIONS_PER_LEVEL} "
                f"errors and {GITHUB_ANNOTATIONS_PER_LEVEL} warnings per step); "
                f"see the job summary and {grouped}",
                title="findbrokenlinks",
            )
        )
    return commands


def _annotation_title(group: Mapping[str, Any]) -> str:
    return f"findbrokenlinks: {', '.join(group['issue_codes'])} ({_status(group)})"


# ---------- the run ----------


def _remove_stale_reports(inputs: Inputs) -> None:
    """Remove every report an earlier run may have left in the directory, of
    any format, not only this run's. If the crawl crashes before writing its
    files, an old copy must not pass for this run's result (outputs, summary, a
    SARIF upload); a format this run does not write must not end up in the
    artifact uploaded from report-dir. Other files are left alone."""
    formats = sorted(REPORTER_REGISTRY)
    for name in [*(cli.report_file_name(f) for f in formats), SUMMARY_FILE]:
        path = inputs.output_dir / name
        if path.is_file():
            path.unlink()


def _crawl(argv: list[str]) -> int:
    try:
        return cli.main(argv)
    except SystemExit as e:
        # argparse refused an argument and said why (exit 2). Exit 0 here would
        # mean "printed help": nothing was crawled, so it must not pass either.
        return e.code if isinstance(e.code, int) and e.code != 0 else cli.EXIT_USAGE


def _write_summary_file(
    report_dir: Path, summary: str, out: TextIO, printed: Counter[str]
) -> Path | None:
    path = report_dir / SUMMARY_FILE
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(summary, encoding="utf-8")
    except OSError as e:
        print(workflow_command("warning", f"findbrokenlinks: cannot write {path}: {e}"), file=out)
        printed["warning"] += 1
        return None
    return path


def _run(env: Mapping[str, str], out: TextIO) -> int:
    try:
        inputs = read_inputs(env)
    except InputError as e:
        print(workflow_command("error", f"findbrokenlinks: {e}"), file=out)
        return cli.EXIT_USAGE

    # The action's own annotations in this step: GitHub's per-step limit counts
    # them along with the targets' (annotation_commands).
    printed: Counter[str] = Counter()
    if inputs.sarif_anchor is None and env.get("GITHUB_ACTIONS") == "true":
        printed["warning"] += 1
        print(
            workflow_command(
                "warning",
                "findbrokenlinks: cannot tell this workflow's file from GITHUB_WORKFLOW_REF; "
                "the SARIF report is located by URL, which GitHub Code Scanning rejects. "
                "Set the sarif-anchor input to a file of the repository.",
            ),
            file=out,
        )
    _remove_stale_reports(inputs)
    argv = inputs.argv()
    print(f"findbrokenlinks {shlex.join(argv)}", file=out, flush=True)
    code = _crawl(argv)

    report_dir = inputs.output_dir
    report = Report.load(report_dir / cli.report_file_name("grouped-json"))
    set_output(env, "report-dir", str(report_dir))
    sarif = report_dir / cli.report_file_name("sarif")
    if sarif.is_file():
        set_output(env, "sarif-file", str(sarif))
    if report is not None:
        errors, warnings = report.findings["error"], report.findings["warning"]
        set_output(env, "errors", str(errors))
        set_output(env, "warnings", str(warnings))
        set_output(env, "broken-targets", str(report.targets["error"]))
        print(
            f"findbrokenlinks: {_plural(errors, 'error')}, {_plural(warnings, 'warning')}, "
            f"{_plural(report.targets['error'], 'broken target')}; exit code {code}",
            file=out,
        )

    files = [
        cli.report_file_name(f)
        for f in inputs.formats
        if (report_dir / cli.report_file_name(f)).is_file()
    ]
    summary = render_summary(
        url=inputs.url,
        exit_code=code,
        fail_on=inputs.fail_on,
        report=report,
        report_dir=report_dir,
        files=files,
    )
    summary_file = _write_summary_file(report_dir, summary, out, printed)
    if summary_file is not None:
        set_output(env, "summary-file", str(summary_file))
    step_summary = env.get("GITHUB_STEP_SUMMARY")
    if inputs.summary and step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(summary)

    if inputs.annotations and report is not None:
        commands = annotation_commands(
            report, limit=inputs.max_annotations, report_dir=report_dir, printed=printed
        )
        for command in commands:
            print(command, file=out)
    return code


def run(env: Mapping[str, str] | None = None, out: TextIO | None = None) -> int:
    """The action's step: returns the exit code, after setting the `exit-code` output."""
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    try:
        code = _run(env, out)
    except Exception:  # noqa: BLE001 — a bug here must not pass for "broken links found"
        traceback.print_exc()
        message = "findbrokenlinks: internal error, see the step log"
        print(workflow_command("error", message), file=out)
        code = cli.EXIT_INTERNAL
    set_output(env, "exit-code", str(code))
    return code


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
