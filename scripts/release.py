"""Release checks for .github/workflows/release.yml.

The workflow keeps only wiring in YAML; the decisions live here, where pytest
covers them (tests/test_release_script.py).

    python scripts/release.py verify TAG
        Check TAG against __version__ and CHANGELOG.md. On success print
        GITHUB_OUTPUT lines: version, prerelease (true/false), major_tag (vN for
        a stable release >= 1.0.0, else empty).
    python scripts/release.py notes VERSION
        Print the CHANGELOG.md section for VERSION: the GitHub release notes.

A failed check prints the reason to stderr and exits with code 1. Standard
library only: the release jobs run it before anything is installed.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The only version shapes we release, in canonical PEP 440 form: X.Y.Z, and
# release candidates (or alphas/betas) X.Y.ZrcN. No leading zeros, no "-rc1",
# no dev/post/local parts: the tag, __version__ and the dist file names must be
# the same string.
_STABLE = r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
_STABLE_RE = re.compile(_STABLE)
_PRERELEASE_RE = re.compile(_STABLE + r"(a|b|rc)(0|[1-9]\d*)")

# A link reference definition ("[1.0.0]: https://...") ends the last section.
_LINK_REF_RE = re.compile(r"\[[^\]]+\]:\s")


class ReleaseError(Exception):
    """A release check failed; the message says which and why."""


def package_version(root: Path = ROOT) -> str:
    """__version__ from src/findbrokenlinks/__init__.py, read without importing."""
    init = root / "src" / "findbrokenlinks" / "__init__.py"
    tree = ast.parse(init.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise ReleaseError(f'no __version__ = "..." in {init}')


def changelog_section(changelog: str, version: str) -> str | None:
    """Body of the "## [VERSION]" section, or None if it is missing or empty."""
    heading = re.compile(r"## \[" + re.escape(version) + r"\](\s|$)")
    lines = changelog.splitlines()
    for i, line in enumerate(lines):
        if not heading.match(line):
            continue
        body: list[str] = []
        for following in lines[i + 1 :]:
            if following.startswith("## ") or _LINK_REF_RE.match(following):
                break
            body.append(following)
        return "\n".join(body).strip() or None
    return None


def verify(tag: str, root: Path = ROOT) -> dict[str, str]:
    """Check that TAG may be released; return the GITHUB_OUTPUT values."""
    if not tag.startswith("v"):
        raise ReleaseError(f"tag {tag!r} must be vX.Y.Z or vX.Y.ZrcN")
    version = tag[1:]
    if _STABLE_RE.fullmatch(version):
        prerelease = False
    elif _PRERELEASE_RE.fullmatch(version):
        prerelease = True
    else:
        raise ReleaseError(
            f"tag {tag!r}: {version!r} is not X.Y.Z or X.Y.Z{{a|b|rc}}N in canonical form"
        )

    expected = package_version(root)
    if version != expected:
        raise ReleaseError(f"tag {tag!r} does not match __version__ {expected!r}")

    if not prerelease:
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        if changelog_section(changelog, version) is None:
            raise ReleaseError(
                f"CHANGELOG.md has no non-empty '## [{version}]' section; the GitHub "
                "release takes its notes from there, after PyPI has the upload"
            )

    major = int(version.split(".", 1)[0])
    return {
        "version": version,
        "prerelease": "true" if prerelease else "false",
        "major_tag": f"v{major}" if not prerelease and major >= 1 else "",
    }


def release_notes(version: str, root: Path = ROOT) -> str:
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = changelog_section(changelog, version)
    if notes is None:
        raise ReleaseError(f"CHANGELOG.md has no non-empty '## [{version}]' section")
    return notes


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if len(args) == 2 and args[0] == "verify":
            for key, value in verify(args[1], root).items():
                print(f"{key}={value}")
        elif len(args) == 2 and args[0] == "notes":
            print(release_notes(args[1], root))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except ReleaseError as e:
        print(f"release check failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
