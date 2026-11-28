"""The version lives in one place (findbrokenlinks.__version__) and is what users see."""

from __future__ import annotations

from importlib.metadata import version

import pytest

from findbrokenlinks import __version__
from findbrokenlinks.cli import main


def test_version_flag_prints_package_version(capsys):
    # argparse's version action exits before the required URL is checked.
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"findbrokenlinks {__version__}"


def test_installed_metadata_version_is_dunder_version():
    # pyproject.toml takes the version from __version__ (dynamic), so the
    # installed distribution must report exactly the same string.
    assert version("findbrokenlinks") == __version__
