from __future__ import annotations

import argparse
import asyncio
import logging
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TextIO
from urllib.parse import urlsplit

import yaml

from findbrokenlinks import __version__
from findbrokenlinks.checks.soft_404_pattern import load_patterns
from findbrokenlinks.config import DEFAULT_USER_AGENT, Config
from findbrokenlinks.crawler import crawl
from findbrokenlinks.models import SEVERITY_RANK, Finding
from findbrokenlinks.reporters import REGISTRY as REPORTER_REGISTRY  # noqa: F401 — side effects
from findbrokenlinks.reporters.base import get_reporter

# Exit codes: the contract CI relies on (README, "Exit codes").
EXIT_OK = 0  # no finding at or above --fail-on
EXIT_FINDINGS = 1  # at least one finding at or above --fail-on
EXIT_USAGE = 2  # bad arguments: argparse, and UsageError below
EXIT_INTERNAL = 3  # the crawl failed or is incomplete: the report can't be trusted

# --fail-on value -> lowest severity rank that fails the run (None: never fail).
_FAIL_ON_RANK: dict[str, int | None] = {
    "error": SEVERITY_RANK["error"],
    "warning": SEVERITY_RANK["warning"],
    "never": None,
}


class UsageError(Exception):
    """A bad argument found after argparse is done; main() turns it into exit 2."""


# Default --output-dir template when the user runs a multi-format crawl without
# specifying anywhere to write. Substituted via _expand_template().
_DEFAULT_OUTPUT_DIR_TEMPLATE = "reports/{host}_{date}_{time}/"

_FORMATS = sorted(REPORTER_REGISTRY)


def _csv_set(value: str | None) -> set[str]:
    if not value:
        return set()
    return {v.strip() for v in value.split(",") if v.strip()}


def _host_from_url(url: str) -> str:
    """Extract the hostname for use in output-path templates. A URL urlsplit()
    refuses ("http://[::1/") gives "host": the URL itself is reported by
    argparse, with exit 2, and the GitHub Action calls this before argparse."""
    try:
        host = (urlsplit(url).hostname or "host").lower()
    except ValueError:
        host = "host"
    # Path separator would split a single template into a directory boundary
    # the user didn't ask for. Belt-and-braces — hostnames don't contain '/'.
    return host.replace("/", "_")


def _expand_template(
    template: str,
    *,
    host: str,
    fmt: str = "",
    ext: str = "",
    start: datetime,
) -> str:
    """Substitute {host}/{date}/{time}/{ts}/{format}/{ext} placeholders.

    A template without ``{`` is returned literally — that keeps any path the
    user spelled out by hand working exactly as before. Unknown placeholders
    raise UsageError (exit 2) so typos like ``{user}`` don't silently end up in
    the file name.
    """
    if "{" not in template:
        return template
    try:
        return template.format(
            host=host,
            date=start.strftime("%Y-%m-%d"),
            time=start.strftime("%H%M%S"),
            ts=int(start.timestamp()),
            format=fmt,
            ext=ext,
        )
    except KeyError as e:
        raise UsageError(
            f"unknown placeholder in output path: {e}. "
            "Available: {host}, {date}, {time}, {ts}, {format}, {ext}"
        ) from e
    # "out/{" and "x}" (ValueError), "{0}" (IndexError), "{host.x}"
    # (AttributeError), "{ts[0]}" (TypeError): str.format raises them all.
    except (ValueError, IndexError, AttributeError, TypeError) as e:
        raise UsageError(
            f"invalid output path {template!r}: {e}. Placeholders: {{host}}, {{date}}, "
            "{time}, {ts}, {format}, {ext}; write {{ and }} for a literal brace"
        ) from e


# ---- numeric argparse type validators ----
# argparse converts the raw string via the `type` callable. A validator that
# raises argparse.ArgumentTypeError surfaces a clean "argument --foo: ..." error
# instead of a stack trace.


def _positive_int(value: str) -> int:
    """Strictly > 0."""
    try:
        i = int(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected an integer, got {value!r}") from e
    if i <= 0:
        raise argparse.ArgumentTypeError(f"must be > 0, got {i}")
    return i


def _positive_float(value: str) -> float:
    """Strictly > 0."""
    try:
        f = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from e
    if f <= 0:
        raise argparse.ArgumentTypeError(f"must be > 0, got {f}")
    return f


def _nonneg_int(value: str) -> int:
    """>= 0. Used where 0 has a documented meaning (usually 'unlimited')."""
    try:
        i = int(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected an integer, got {value!r}") from e
    if i < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {i}")
    return i


def _nonneg_float(value: str) -> float:
    """>= 0. Used where 0 has a documented meaning (usually 'unlimited')."""
    try:
        f = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from e
    if f < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {f}")
    return f


def _http_url(value: str) -> str:
    """The seed: an http:// or https:// URL with a host. Anything else used to
    be crawled as one NETWORK_ERROR finding: exit 1, or a green CI job with
    --fail-on never, with nothing checked. A missing scheme is the usual typo.
    A port that is not a number from 1 to 65535 used to reach the crawl, which
    could not request the seed: a report with a hole, exit 3."""
    try:
        parts = urlsplit(value)
    except ValueError as e:  # unbalanced IPv6 brackets: "http://[::1/"
        raise argparse.ArgumentTypeError(f"invalid URL {value!r}: {e}") from None
    if parts.scheme.lower() in ("http", "https") and parts.hostname:
        try:
            port = parts.port  # parsed only here: urlsplit() takes "example.com:bad"
        except ValueError:
            port = 0
        if port == 0:
            raise argparse.ArgumentTypeError(
                f"invalid port in {value!r}: expected a number from 1 to 65535"
            )
        return value
    # urlsplit reads "localhost:8000" as scheme "localhost": look for "://" instead.
    hint = f"; did you mean 'https://{value}'?" if value and "://" not in value else ""
    raise argparse.ArgumentTypeError(
        f"expected an http:// or https:// URL with a host, got {value!r}{hint}"
    )


def _repo_path(value: str) -> str:
    """--sarif-anchor: a file of the repository, as a POSIX path relative to its
    root. Code Scanning resolves it against the checkout; a URL or an absolute
    path would not name a repository file, nor "." or a path ending in "/"
    (directories), nor one with "\\": SARIF URIs use "/"."""
    path = PurePosixPath(value)
    if (
        not value
        or "://" in value
        or path.is_absolute()
        or ".." in path.parts
        or not path.parts  # ".", "./"
        or value.endswith("/")
    ):
        raise argparse.ArgumentTypeError(
            f"expected a file path relative to the repository root, got {value!r}"
        )
    if "\\" in value:
        raise argparse.ArgumentTypeError(
            f"expected a file path with '/' between its parts, got {value!r}"
        )
    return str(path)


def _existing_file(value: str) -> Path:
    """A path to a regular file. load_patterns() skips paths that don't exist, so
    without this a typo in --patterns would silently drop the user's patterns."""
    path = Path(value)
    if not path.is_file():
        what = "is a directory" if path.is_dir() else "does not exist"
        raise argparse.ArgumentTypeError(f"{value!r} {what}")
    return path


def _patterns_file(value: str) -> Path:
    """--patterns: an existing YAML file that load_patterns() accepts. Checked at
    parse time, so a bad file is a usage error (exit 2), not a crash mid-crawl."""
    path = _existing_file(value)
    try:
        load_patterns(path)
    except (
        OSError,
        yaml.YAMLError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        re.error,
    ) as e:
        reason = f"a pattern has no {e} key" if isinstance(e, KeyError) else str(e)
        raise argparse.ArgumentTypeError(f"{value!r} is not a valid patterns file: {reason}") from e
    return path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="findbrokenlinks",
        description="Crawl a site and report broken or suspicious links.",
    )
    p.add_argument("url", type=_http_url, help="seed URL to crawl, http:// or https://")

    g = p.add_argument_group("scope")
    g.add_argument(
        "--mode",
        choices=("page", "internal", "internal+external"),
        default="internal+external",
    )
    g.add_argument(
        "--depth",
        type=_nonneg_int,
        default=0,
        help="max link depth, must be >= 0 (0 = unlimited)",
    )
    g.add_argument(
        "--max-pages",
        type=_nonneg_int,
        default=10_000,
        help="safety cap on total URLs enqueued (default: 10000, 0 = unlimited). "
        "Protects against unbounded URL spaces (session IDs, calendars, search facets).",
    )
    g.add_argument("--use-sitemap", action="store_true", help="seed queue from /sitemap.xml")

    g = p.add_argument_group("network")
    g.add_argument(
        "--rate-limit",
        type=_nonneg_float,
        default=5.0,
        dest="rate_limit_rps",
        help="requests per second, must be >= 0 (0 = unlimited)",
    )
    g.add_argument(
        "--concurrency",
        type=_positive_int,
        default=10,
        help="number of worker coroutines, must be >= 1",
    )
    g.add_argument(
        "--timeout",
        type=_positive_float,
        default=15.0,
        dest="timeout_s",
        help="per-request timeout in seconds, must be > 0",
    )
    g.add_argument(
        "--max-redirects",
        type=_nonneg_int,
        default=10,
        help="max redirect hops, must be >= 0 (0 = do not follow)",
    )
    g.add_argument(
        "--max-body-bytes",
        type=_positive_int,
        default=1_048_576,
        help="cap on text response body size (default: 1048576 = 1 MB), must be > 0. "
        "Non-text responses are never downloaded.",
    )
    g.add_argument(
        "--user-agent", default=DEFAULT_USER_AGENT, help=f"default: {DEFAULT_USER_AGENT}"
    )
    g.add_argument("--ignore-robots", action="store_true")
    g.add_argument(
        "--insecure", "-k",
        action="store_true",
        help="disable TLS certificate verification (like curl -k). Use for sites "
        "that serve an incomplete chain (missing intermediate CA) which browsers "
        "accept but Python rejects. Lets the crawl proceed; suppresses ssl/ssl_chain findings.",
    )

    g = p.add_argument_group("checks")
    g.add_argument("--enable-checks", default=None, help="comma-separated check codes")
    g.add_argument("--disable-checks", default=None, help="comma-separated check codes")
    g.add_argument(
        "--redirect-chain-threshold",
        type=_positive_int,
        default=3,
        help="flag chains with >= N hops, must be >= 1 (default: 3)",
    )
    g.add_argument(
        "--patterns", type=_patterns_file, default=None, help="user soft-404 patterns YAML"
    )
    g.add_argument("--no-soft404-probe", action="store_true")
    g.add_argument(
        "--fail-on",
        choices=tuple(_FAIL_ON_RANK),
        default="error",
        help="lowest severity that makes the exit code 1 (default: error); "
        "'never' exits 0 whatever is found",
    )

    g = p.add_argument_group("output")
    g.add_argument(
        "--format",
        default="tsv",
        help=f"output format(s), comma-separated. Available: {','.join(_FORMATS)}",
    )
    g.add_argument(
        "--output", "-o",
        type=Path,
        default=None,
        help="output file (stdout if omitted). Supports template placeholders: "
        "{host}, {date}, {time}, {ts}, {format}, {ext}.",
    )
    g.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "directory for multi-format output (one file per format). "
            "When multi-format is selected without this flag, defaults to "
            f"{_DEFAULT_OUTPUT_DIR_TEMPLATE}. Same template placeholders as --output."
        ),
    )

    g.add_argument(
        "--sarif-anchor",
        type=_repo_path,
        default=None,
        metavar="PATH",
        help="sarif: attach every result to line 1 of this repository file, relative to "
        "the repository root (e.g. mkdocs.yml). Needed for GitHub Code Scanning, which "
        "rejects results located by URL.",
    )

    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--log-file", type=Path, default=None)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _setup_logging(verbose: bool, log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _config_from_args(args: argparse.Namespace) -> Config:
    formats = [f.strip() for f in str(args.format).split(",") if f.strip()]
    for fmt in formats:
        if fmt not in REPORTER_REGISTRY:
            raise UsageError(f"unknown format {fmt!r}; available: {', '.join(_FORMATS)}")
    enabled = _csv_set(args.enable_checks) or None
    disabled = _csv_set(args.disable_checks)
    return Config(
        start_url=args.url,
        mode=args.mode,
        depth=args.depth,
        max_pages=args.max_pages,
        rate_limit_rps=args.rate_limit_rps,
        concurrency=args.concurrency,
        timeout_s=args.timeout_s,
        max_redirects=args.max_redirects,
        max_body_bytes=args.max_body_bytes,
        user_agent=args.user_agent,
        ignore_robots=args.ignore_robots,
        use_sitemap=args.use_sitemap,
        insecure=args.insecure,
        redirect_chain_threshold=args.redirect_chain_threshold,
        patterns_path=args.patterns,
        soft404_probe_enabled=not args.no_soft404_probe,
        enabled_checks=enabled,
        disabled_checks=disabled,
        formats=formats,
        output_path=args.output,
        output_dir=args.output_dir,
        sarif_anchor=args.sarif_anchor,
        verbose=args.verbose,
        log_file=args.log_file,
    )


def report_file_name(fmt: str) -> str:
    """File name of a format's report inside --output-dir (multi-format runs).

    `{format}.{ext}` keeps names unambiguous even when two formats share an
    extension (json and grouped-json both → .json). The GitHub Action
    (findbrokenlinks.gha) finds the reports by this name.
    """
    reporter = get_reporter(fmt)
    return f"{reporter.name}.{reporter.file_ext}"


def _write_batch_outputs(config: Config, findings) -> None:
    """Write outputs for batch-only or multi-format runs (called after crawl finishes)."""
    if len(config.formats) > 1:
        # output_dir is guaranteed by main() before we reach here.
        assert config.output_dir is not None
        config.output_dir.mkdir(parents=True, exist_ok=True)
        for fmt in config.formats:
            reporter = get_reporter(fmt, config)
            data = reporter.render(findings)
            dst = config.output_dir / report_file_name(fmt)
            dst.write_text(data, encoding="utf-8")
            print(f"wrote {dst}", file=sys.stderr)
        return

    reporter = get_reporter(config.formats[0], config)
    data = reporter.render(findings)
    if config.output_path:
        config.output_path.parent.mkdir(parents=True, exist_ok=True)
        config.output_path.write_text(data, encoding="utf-8")
        print(f"wrote {config.output_path}", file=sys.stderr)
    else:
        sys.stdout.write(data)
        if not data.endswith("\n"):
            sys.stdout.write("\n")


def _resolve_output_paths(config: Config, args_url: str) -> None:
    """Apply default + template expansion to config.output_path / output_dir."""
    start = datetime.now()
    host = _host_from_url(args_url)

    # Default --output-dir for multi-format when the user pointed at nothing.
    if (
        len(config.formats) > 1
        and config.output_dir is None
        and config.output_path is None
    ):
        config.output_dir = Path(_DEFAULT_OUTPUT_DIR_TEMPLATE)

    if config.output_dir is not None:
        # Directory placeholders are restricted to run-level ones — {format} and
        # {ext} make no sense for a directory shared by all formats.
        config.output_dir = Path(
            _expand_template(str(config.output_dir), host=host, start=start)
        )

    if config.output_path is not None:
        # For a single file we know the format and its extension; expose both.
        fmt = config.formats[0]
        reporter = get_reporter(fmt)
        config.output_path = Path(
            _expand_template(
                str(config.output_path),
                host=host,
                fmt=fmt,
                ext=reporter.file_ext,
                start=start,
            )
        )


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the exit code (EXIT_* above)."""
    parser = build_parser()
    args = parser.parse_args(argv)  # bad arguments: argparse exits with EXIT_USAGE
    try:
        config = _config_from_args(args)
        _resolve_output_paths(config, args.url)
    except UsageError as e:
        parser.error(str(e))  # prints usage, exits with EXIT_USAGE
    try:
        _setup_logging(args.verbose, args.log_file)
    except OSError as e:  # --log-file in a missing or read-only directory
        parser.error(f"argument --log-file: cannot open {args.log_file}: {e.strerror}")

    try:
        return _run(config, args.fail_on)
    except Exception as e:  # noqa: BLE001 — CI must tell a crash from broken links
        traceback.print_exc()
        print(f"findbrokenlinks: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_INTERNAL


def _run(config: Config, fail_on: str) -> int:
    internal_errors: list[str] = []

    # Streaming path: single streamable format → write incrementally as findings appear.
    if len(config.formats) == 1:
        reporter = get_reporter(config.formats[0], config)
        if reporter.streaming:
            failing = _run_streaming(config, reporter, fail_on, internal_errors)
            return _exit_code(failing, internal_errors)

    findings = asyncio.run(crawl(config, internal_errors=internal_errors))
    _write_batch_outputs(config, findings)
    return _exit_code(any(_fails(f, fail_on) for f in findings), internal_errors)


def _fails(finding: Finding, fail_on: str) -> bool:
    """Does this finding reach the --fail-on threshold?"""
    threshold = _FAIL_ON_RANK[fail_on]
    return threshold is not None and SEVERITY_RANK[finding.worst_severity] >= threshold


def _exit_code(failing: bool, internal_errors: list[str]) -> int:
    """EXIT_INTERNAL wins over EXIT_FINDINGS: an incomplete report can't be trusted,
    whatever it found. The report itself has already been written."""
    if internal_errors:
        print(
            f"findbrokenlinks: internal error: {len(internal_errors)} failure(s) inside "
            "the crawl, the report is incomplete:",
            file=sys.stderr,
        )
        for line in internal_errors[:10]:
            print(f"  {line}", file=sys.stderr)
        if len(internal_errors) > 10:
            print(f"  ... and {len(internal_errors) - 10} more, see the log", file=sys.stderr)
        return EXIT_INTERNAL
    return EXIT_FINDINGS if failing else EXIT_OK


def _run_streaming(config: Config, reporter, fail_on: str, internal_errors: list[str]) -> bool:
    """Open output once, then emit each finding as it arrives from the crawl.
    Returns whether any finding reached the --fail-on threshold."""
    out: TextIO
    if config.output_path is not None:
        config.output_path.parent.mkdir(parents=True, exist_ok=True)
        out = config.output_path.open("w", encoding="utf-8", newline="")
    else:
        out = sys.stdout
    failing = [False]
    try:
        reporter.stream_start(out)

        def on_finding(f: Finding) -> None:
            if _fails(f, fail_on):
                failing[0] = True
            reporter.stream_append(f, out)

        asyncio.run(crawl(config, on_finding=on_finding, internal_errors=internal_errors))
        reporter.stream_finish(out)
    finally:
        if out is not sys.stdout:
            out.close()
            print(f"wrote {config.output_path}", file=sys.stderr)
    return failing[0]


if __name__ == "__main__":
    raise SystemExit(main())
