"""The crawler options of .github/workflows/check-site.yml's form, as the
action's `args` input.

The workflow passes the whole form as JSON in the INPUTS variable
(toJSON(inputs)): a value never goes into a shell script, and a user agent with
spaces or quotes stays one argument. An empty field adds nothing, so the CLI
default applies; that is also what a run without the form (gh workflow run
with -f url=… only, or a schedule) gets. The form's `args` field is appended
as it is: shell words, split by the action.

Writes "args=<shell words>" to $GITHUB_OUTPUT, or prints it without one.
tests/test_check_site.py checks the form against this table and the CLI's
defaults.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from collections.abc import Mapping
from typing import Any

# Form field -> CLI option that takes a value.
VALUES = {
    "depth": "--depth",
    "max-pages": "--max-pages",
    "rate-limit": "--rate-limit",
    "concurrency": "--concurrency",
    "timeout": "--timeout",
    "max-redirects": "--max-redirects",
    "max-body-bytes": "--max-body-bytes",
    "redirect-chain-threshold": "--redirect-chain-threshold",
    "user-agent": "--user-agent",
    "enable-checks": "--enable-checks",
    "disable-checks": "--disable-checks",
}
# Checkbox -> CLI flag added when it is on.
FLAGS = {
    "use-sitemap": "--use-sitemap",
    "ignore-robots": "--ignore-robots",
    "insecure": "--insecure",
    "verbose": "--verbose",
}
# Checkbox, on by default -> CLI flag added when it is off.
NEGATED = {
    "soft404-probe": "--no-soft404-probe",
}


def _on(value: Any) -> bool | None:
    """A checkbox: True, False, or None when the form was not used."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return {"true": True, "false": False}.get(text)


def build_args(inputs: Mapping[str, Any]) -> list[str]:
    args: list[str] = []
    for field, option in VALUES.items():
        value = inputs.get(field)
        text = "" if value is None else str(value).strip()
        if text:
            args += [option, text]
    for field, option in FLAGS.items():
        if _on(inputs.get(field)) is True:
            args.append(option)
    for field, option in NEGATED.items():
        if _on(inputs.get(field)) is False:
            args.append(option)
    extra = str(inputs.get("args") or "")
    return args + shlex.split(extra)


def main() -> int:
    inputs = json.loads(os.environ.get("INPUTS") or "{}")
    try:
        line = "args=" + shlex.join(build_args(inputs))
    except ValueError as e:  # the args field: "No closing quotation"
        print(f"::error::args: {e}")
        return 2
    # $GITHUB_OUTPUT is one output per line: a line break in a value (gh
    # workflow run -f user-agent=$'x\nreport-dir=…') would set another output.
    if "\n" in line or "\r" in line:
        print("::error::a form field contains a line break")
        return 2
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
