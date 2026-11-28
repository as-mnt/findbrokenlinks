"""argparse-level validation of numeric CLI parameters.

Each invalid value must be rejected with SystemExit and a clear stderr message —
not silently coerced (e.g., `max(1, x)` in the crawler used to hide --concurrency 0).
"""

from __future__ import annotations

import pytest

from findbrokenlinks.cli import _config_from_args, build_parser, main


def _expect_reject(argv: list[str], flag: str, capsys) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(argv)
    assert exc.value.code == 2  # argparse error exit
    err = capsys.readouterr().err
    assert flag in err, err


# ---- > 0 (strictly positive) ----

@pytest.mark.parametrize("bad", ["0", "-1", "-0.5"])
def test_timeout_rejects_zero_and_negative(bad, capsys):
    _expect_reject(["http://x/", "--timeout", bad], "--timeout", capsys)


@pytest.mark.parametrize("bad", ["0", "-3"])
def test_concurrency_rejects_zero_and_negative(bad, capsys):
    _expect_reject(["http://x/", "--concurrency", bad], "--concurrency", capsys)


@pytest.mark.parametrize("bad", ["0", "-100"])
def test_max_body_bytes_rejects_zero_and_negative(bad, capsys):
    _expect_reject(["http://x/", "--max-body-bytes", bad], "--max-body-bytes", capsys)


def test_redirect_chain_threshold_rejects_zero(capsys):
    _expect_reject(
        ["http://x/", "--redirect-chain-threshold", "0"],
        "--redirect-chain-threshold",
        capsys,
    )


# ---- >= 0 (non-negative; 0 is documented as unlimited) ----

def test_depth_rejects_negative(capsys):
    _expect_reject(["http://x/", "--depth", "-1"], "--depth", capsys)


def test_depth_accepts_zero():
    args = build_parser().parse_args(["http://x/", "--depth", "0"])
    assert args.depth == 0


def test_max_pages_rejects_negative(capsys):
    _expect_reject(["http://x/", "--max-pages", "-5"], "--max-pages", capsys)


def test_max_pages_accepts_zero():
    args = build_parser().parse_args(["http://x/", "--max-pages", "0"])
    assert args.max_pages == 0


def test_rate_limit_rejects_negative(capsys):
    _expect_reject(["http://x/", "--rate-limit", "-0.1"], "--rate-limit", capsys)


def test_rate_limit_accepts_zero_unlimited():
    args = build_parser().parse_args(["http://x/", "--rate-limit", "0"])
    assert args.rate_limit_rps == 0


def test_max_redirects_rejects_negative(capsys):
    _expect_reject(["http://x/", "--max-redirects", "-1"], "--max-redirects", capsys)


def test_max_redirects_accepts_zero():
    args = build_parser().parse_args(["http://x/", "--max-redirects", "0"])
    assert args.max_redirects == 0


# ---- non-numeric input ----

def test_concurrency_rejects_non_integer(capsys):
    _expect_reject(["http://x/", "--concurrency", "lots"], "--concurrency", capsys)


def test_timeout_rejects_non_number(capsys):
    _expect_reject(["http://x/", "--timeout", "soon"], "--timeout", capsys)


# ---- happy path ----

def test_valid_values_parse_cleanly():
    args = build_parser().parse_args(
        [
            "http://x/",
            "--timeout", "5",
            "--concurrency", "4",
            "--max-body-bytes", "131072",
            "--depth", "3",
            "--max-pages", "100",
            "--rate-limit", "2.5",
            "--max-redirects", "5",
            "--redirect-chain-threshold", "2",
        ]
    )
    assert args.timeout_s == 5.0
    assert args.concurrency == 4
    assert args.max_body_bytes == 131072
    assert args.depth == 3
    assert args.max_pages == 100
    assert args.rate_limit_rps == 2.5
    assert args.max_redirects == 5
    assert args.redirect_chain_threshold == 2


def test_insecure_defaults_off_and_flows_to_config():
    args = build_parser().parse_args(["http://x/"])
    assert args.insecure is False
    assert _config_from_args(args).insecure is False


def test_insecure_flag_and_short_alias_set_config():
    for flag in ("--insecure", "-k"):
        args = build_parser().parse_args(["http://x/", flag])
        assert args.insecure is True
        assert _config_from_args(args).insecure is True


# ---- --patterns must name an existing file ----
# load_patterns() skips paths that don't exist, so before this check a typo in
# the file name silently dropped the user's soft-404 patterns.

def test_patterns_rejects_missing_file(tmp_path, capsys):
    missing = tmp_path / "typo.yaml"
    _expect_reject(["http://x/", "--patterns", str(missing)], "--patterns", capsys)


def test_patterns_rejects_directory(tmp_path, capsys):
    _expect_reject(["http://x/", "--patterns", str(tmp_path)], "--patterns", capsys)


def test_patterns_accepts_existing_file_and_flows_to_config(tmp_path):
    user = tmp_path / "mine.yaml"
    user.write_text("- name: mine\n  target: title\n  regex: '(?i)gone'\n", encoding="utf-8")
    args = build_parser().parse_args(["http://x/", "--patterns", str(user)])
    assert _config_from_args(args).patterns_path == user


# ---- --patterns content is checked at parse time too ----
# A bad file used to blow up inside the crawl; now it is a usage error (exit 2),
# never confused with "broken links found" (1) or "the crawl failed" (3).

@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("- name: x\n  target: titel\n  regex: 'a'\n", "unknown target 'titel'"),
        ("- name: x\n  target: title\n", "a pattern has no 'regex' key"),
        ("- name: x\n  regex: '('\n", "missing ), unterminated subpattern"),
        ("- name: x\n  regex: [unclosed\n", "not a valid patterns file"),  # YAML syntax
        ("name: x\nregex: a\n", "not a valid patterns file"),  # a mapping, not a list
    ],
)
def test_patterns_rejects_invalid_content(tmp_path, capsys, content, reason):
    bad = tmp_path / "bad.yaml"
    bad.write_text(content, encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["http://x/", "--patterns", str(bad)])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--patterns" in err
    assert reason in err, err


# ---- the seed URL ----

@pytest.mark.parametrize(
    ("bad", "message"),
    [
        # Each used to be crawled as one NETWORK_ERROR finding: exit 1, or 0
        # with --fail-on never, with nothing checked.
        ("docs.example.org", "did you mean 'https://docs.example.org'?"),
        ("localhost:8000", "did you mean 'https://localhost:8000'?"),
        ("ftp://example.org/", "got 'ftp://example.org/'"),
        ("http://", "got 'http://'"),
        ("", "got ''"),
    ],
)
def test_url_must_be_http_with_a_host(bad, message, capsys):
    _expect_reject([bad], "argument url: expected an http:// or https:// URL", capsys)
    _expect_reject([bad], message, capsys)


@pytest.mark.parametrize(
    "bad", ["http://example.com:bad", "http://example.com:0", "http://example.com:99999",
            "http://example.com:+80/", "https://[::1]:x/"],
)
def test_url_port_must_be_1_to_65535(bad, capsys):
    # Each used to reach the crawl, which could not request it: exit 3.
    _expect_reject([bad], f"argument url: invalid port in {bad!r}", capsys)
    _expect_reject([bad], "expected a number from 1 to 65535", capsys)


def test_url_with_unbalanced_ipv6_brackets(capsys):
    _expect_reject(["http://[::1/"], "argument url: invalid URL 'http://[::1/'", capsys)


@pytest.mark.parametrize(
    "good",
    ["http://x/", "HTTPS://Example.org", "http://127.0.0.1:8000/", "http://[::1]:8000/",
     "http://x:1/", "http://x:65535/", "http://x:/"],
)
def test_url_accepts_http_and_https(good):
    assert build_parser().parse_args([good]).url == good


# ---- --sarif-anchor ----

@pytest.mark.parametrize(
    "bad",
    ["/abs/mkdocs.yml", "https://site.test/x", "../outside.yml", "", ".", "./", "docs/"],
)
def test_sarif_anchor_must_be_a_relative_repository_path(bad, capsys):
    _expect_reject(["http://x/", "--sarif-anchor", bad], "--sarif-anchor", capsys)
    _expect_reject(["http://x/", "--sarif-anchor", bad], "expected a file path relative", capsys)


def test_sarif_anchor_uses_forward_slashes(capsys):
    _expect_reject(
        ["http://x/", "--sarif-anchor", "docs\\mkdocs.yml"], "with '/' between its parts", capsys
    )


def test_sarif_anchor_is_normalized_and_reaches_the_config():
    args = build_parser().parse_args(["http://x/", "--sarif-anchor", "./docs//mkdocs.yml"])
    assert _config_from_args(args).sarif_anchor == "docs/mkdocs.yml"


def test_default_user_agent_names_the_version_and_the_project():
    from findbrokenlinks import __version__
    from findbrokenlinks.config import Config

    ua = build_parser().parse_args(["http://x/"]).user_agent
    assert ua == f"findbrokenlinks/{__version__} (+https://github.com/as-mnt/findbrokenlinks)"
    assert Config(start_url="http://x/").user_agent == ua


# ---- bad input exits 2 from main(), not 1 or 3 ----

@pytest.mark.parametrize(
    "argv",
    [["--output-dir", "out/{"], ["-o", "{0}.json"], ["-o", "{host.x}.json"]],
    ids=["single-brace", "positional", "attribute"],
)
def test_malformed_output_template_exits_2(argv, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["http://127.0.0.1:9/", "--format", "json", *argv])
    assert exc.value.code == 2
    assert "invalid output path" in capsys.readouterr().err


def test_log_file_that_cannot_be_opened_exits_2(tmp_path, capsys):
    log_file = tmp_path / "no-such-dir" / "crawl.log"
    with pytest.raises(SystemExit) as exc:
        main(["http://127.0.0.1:9/", "--log-file", str(log_file)])
    assert exc.value.code == 2  # was 3, "internal error"
    assert f"argument --log-file: cannot open {log_file}" in capsys.readouterr().err
