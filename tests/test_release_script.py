"""scripts/release.py: the checks release.yml runs before anything is published."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

import findbrokenlinks

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release.py"
_spec = importlib.util.spec_from_file_location("release_script", _SCRIPT)
assert _spec is not None and _spec.loader is not None
release = importlib.util.module_from_spec(_spec)
sys.modules["release_script"] = release
_spec.loader.exec_module(release)

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Something not released yet.

## [1.2.3] - 2026-12-01

### Fixed

- A bug.

## [1.2.2] - 2026-11-01

- Older.

[Unreleased]: https://example.org/compare/v1.2.3...main
[1.2.3]: https://example.org/releases/v1.2.3
"""


def _repo(tmp_path: Path, version: str, changelog: str = CHANGELOG) -> Path:
    pkg = tmp_path / "src" / "findbrokenlinks"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return tmp_path


# ---- verify: what may be released ----

def test_stable_tag_matching_version_and_changelog(tmp_path):
    root = _repo(tmp_path, "1.2.3")
    assert release.verify("v1.2.3", root) == {
        "version": "1.2.3",
        "prerelease": "false",
        "major_tag": "v1",
    }


@pytest.mark.parametrize("version", ["1.0.0rc1", "1.0.0a2", "2.1.0b10"])
def test_prerelease_needs_no_changelog_section_and_moves_no_major_tag(tmp_path, version):
    root = _repo(tmp_path, version, changelog="# Changelog\n")
    out = release.verify(f"v{version}", root)
    assert out == {"version": version, "prerelease": "true", "major_tag": ""}


def test_stable_zero_major_moves_no_major_tag(tmp_path):
    root = _repo(tmp_path, "0.9.0", changelog="## [0.9.0] - 2026-01-01\n\n- Early.\n")
    assert release.verify("v0.9.0", root)["major_tag"] == ""


def test_tag_not_matching_version_is_rejected(tmp_path):
    root = _repo(tmp_path, "1.2.3")
    with pytest.raises(release.ReleaseError, match="does not match __version__ '1.2.3'"):
        release.verify("v1.2.4", root)


@pytest.mark.parametrize(
    "tag",
    [
        "1.2.3",  # no "v"
        "v1.2",  # two parts
        "v1.2.3-rc1",  # not canonical PEP 440
        "v1.2.3.dev1",
        "v1.2.3.post1",
        "v1.2.3+local",
        "v01.2.3",  # leading zero
        "v1.2.3rc",  # candidate without a number
    ],
)
def test_malformed_tags_are_rejected(tmp_path, tag):
    root = _repo(tmp_path, tag.lstrip("v"))
    with pytest.raises(release.ReleaseError):
        release.verify(tag, root)


def test_stable_without_changelog_section_is_rejected(tmp_path):
    # Fails before publishing: the GitHub release would otherwise fail after the
    # upload to PyPI, which cannot be undone.
    root = _repo(tmp_path, "1.3.0")
    with pytest.raises(release.ReleaseError, match=r"no non-empty '## \[1.3.0\]' section"):
        release.verify("v1.3.0", root)


def test_stable_with_empty_changelog_section_is_rejected(tmp_path):
    root = _repo(tmp_path, "1.3.0", changelog="## [1.3.0] - 2026-12-01\n\n## [1.2.3]\n- x\n")
    with pytest.raises(release.ReleaseError):
        release.verify("v1.3.0", root)


# ---- changelog_section: the release notes ----

def test_section_stops_at_next_heading():
    assert release.changelog_section(CHANGELOG, "1.2.3") == "### Fixed\n\n- A bug."


def test_last_section_stops_at_link_references():
    assert release.changelog_section(CHANGELOG, "1.2.2") == "- Older."


def test_version_prefix_does_not_match_a_longer_version():
    text = "## [1.2.30] - 2026-12-01\n\n- Not this one.\n"
    assert release.changelog_section(text, "1.2.3") is None


def test_unreleased_is_not_a_version():
    assert release.changelog_section(CHANGELOG, "1.2.4") is None


# ---- the real repository ----

def test_reads_the_real_dunder_version():
    assert release.package_version() == findbrokenlinks.__version__


def test_real_changelog_has_the_0_1_0_section():
    text = (release.ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert release.changelog_section(text, "0.1.0") is not None


# ---- main: what the workflow sees ----

def test_main_verify_prints_github_output_lines(tmp_path, capsys):
    root = _repo(tmp_path, "1.2.3")
    assert release.main(["verify", "v1.2.3"], root) == 0
    assert capsys.readouterr().out.splitlines() == [
        "version=1.2.3",
        "prerelease=false",
        "major_tag=v1",
    ]


def test_main_verify_failure_exits_1_with_reason_on_stderr(tmp_path, capsys):
    root = _repo(tmp_path, "1.2.3")
    assert release.main(["verify", "v9.9.9"], root) == 1
    captured = capsys.readouterr()
    assert captured.out == ""  # nothing reaches GITHUB_OUTPUT
    assert "does not match __version__" in captured.err


def test_main_notes_prints_section(tmp_path, capsys):
    root = _repo(tmp_path, "1.2.3")
    assert release.main(["notes", "1.2.3"], root) == 0
    assert capsys.readouterr().out == "### Fixed\n\n- A bug.\n"


def test_main_usage_error_exits_2(capsys):
    assert release.main(["publish"]) == 2
