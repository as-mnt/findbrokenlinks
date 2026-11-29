"""README.md's "GitHub Action" section against action.yml: the tables name
exactly the action's inputs and outputs, with its defaults, and the examples
are YAML that uses only what the action has."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from findbrokenlinks import gha

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
ACTION_YML = ROOT / "action.yml"
ACTION = "as-mnt/findbrokenlinks"


@pytest.fixture(scope="module")
def action() -> dict:
    return yaml.safe_load(ACTION_YML.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def section() -> str:
    text = README.read_text(encoding="utf-8")
    start = text.index("\n## GitHub Action\n")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def _table(section: str, heading: str) -> dict[str, list[str]]:
    """`name` -> the other cells, for the table under "### heading"."""
    lines = section[section.index(f"\n### {heading}\n") :].splitlines()[2:]
    rows = {}
    for line in lines:
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        name = re.fullmatch(r"`([\w-]+)`", cells[0])
        if name:
            rows[name.group(1)] = cells[1:]
    return rows


def _examples(section: str) -> list[dict]:
    blocks = re.findall(r"```yaml\n(.*?)```", section, re.S)
    assert len(blocks) == 4  # the short one and three workflows
    return [yaml.safe_load(b) for b in blocks]


def _action_steps(doc) -> list[dict]:
    steps = doc if isinstance(doc, list) else [
        s for job in doc["jobs"].values() for s in job["steps"]
    ]
    return [s for s in steps if str(s.get("uses", "")).startswith(ACTION + "@")]


def test_inputs_table_is_action_yml(section, action):
    rows = _table(section, "Inputs")
    assert list(rows) == list(action["inputs"])
    for name, spec in action["inputs"].items():
        default = rows[name][0]
        if spec.get("required"):
            assert default == "required", name
        elif spec.get("default"):
            assert default == f"`{spec['default']}`", name
        else:  # empty: either nothing or words for what the action picks
            assert not default.startswith("`"), name


def test_args_row_lists_the_reserved_options(section):
    args = _table(section, "Inputs")["args"][1]
    listed = set(re.findall(r"`(--[\w-]+)`", args.split("refused", 1)[1]))
    assert listed == {"--" + dest.replace("_", "-") for dest in gha._RESERVED_OPTIONS}


def test_outputs_table_is_action_yml(section, action):
    assert list(_table(section, "Outputs")) == list(action["outputs"])


def test_examples_use_only_what_the_action_has(section, action):
    examples = _examples(section)
    for doc in examples:
        (step,) = _action_steps(doc)
        assert step["uses"] == f"{ACTION}@v1"
        assert "url" in step["with"]
        assert set(step["with"]) <= set(action["inputs"])
        # steps.<id>.outputs.<name> of the action's step name its outputs.
        used = re.findall(
            r"steps\." + re.escape(step.get("id", "-")) + r"\.outputs\.([\w-]+)",
            yaml.safe_dump(doc),
        )
        assert set(used) <= set(action["outputs"])
    workflows = examples[1:]
    for doc in workflows:
        assert doc["permissions"]["contents"] == "read"
    sarif = workflows[2]
    assert sarif["permissions"]["security-events"] == "write"
