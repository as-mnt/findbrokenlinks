# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed

- Dev dependency `pytest-httpx`: no test used it, and it held the test
  environment at httpx 0.28 while an install gets the latest 0.x.

## [1.0.0] - 2026-11-29

The first public release: on PyPI, and as a GitHub Action,
`as-mnt/findbrokenlinks@v1`.

### Added

- GitHub Action (`action.yml`, composite). It installs its own checkout into a
  separate virtualenv without touching the job's Python, crawls the site, and
  writes a job summary, `::error` / `::warning` annotations for the top targets
  and `grouped-json` and `sarif` reports. Outputs: `exit-code`, `errors`,
  `warnings`, `broken-targets`, `report-dir`, `sarif-file`, `summary-file`.
  The README documents it, with three workflows: a published site on a
  schedule, a documentation site built in the same job, alerts in Code
  Scanning. `@v1` follows the latest 1.x release.
- `grouped-json`: `issue_code_counts` in every group, how many of its findings
  carry each check code.
- `--sarif-anchor PATH`: attach every SARIF result to line 1 of a repository
  file, which GitHub Code Scanning requires; the URLs go into the message. The
  Action's `sarif-anchor` input defaults to the file of the running workflow.
- `--fail-on {error,warning,never}`: the lowest severity that makes the exit
  code 1. The default, `error`, keeps the previous behavior.
- Exit code 3 when the crawl failed or is incomplete: a crash, or a URL the
  crawler could not process (it is logged and the crawl goes on, but the report
  has a hole). Exit code 1 now always means "findings at the threshold".
- `--version` flag.
- Package metadata for PyPI: readme, PEP 639 license, project URLs, classifiers.
  The version has one source, `findbrokenlinks.__version__`.
- `make package` and the CI job `package`: build, `twine check --strict`, then
  install the wheel into a clean venv and crawl a fixture site with it.
- `tests/fixtures/site/`, a static site with exactly one broken link.
- `grouped-json` format: one record per distinct `final_url`, with occurrence
  counts and a sample of source pages.
- `jsonl` format. With a single streamable format (`csv`, `tsv`, `jsonl`),
  findings are written to the report as they are found.
- `ANTIBOT_BLOCKED` check (warning): recognizes blocks by DataDome, PerimeterX,
  Cloudflare, Akamai, Imperva and DDoS-Guard, and bare 401 login walls.
- `--max-pages` (default 10000) against unbounded URL spaces.
- `--insecure` / `-k` to turn off TLS verification.
- Placeholders `{host}`, `{date}`, `{time}`, `{ts}`, `{format}`, `{ext}` in `-o`
  and `--output-dir`. A multi-format run without `--output-dir` writes to
  `reports/{host}_{date}_{time}/`.
- `raw` target for soft-404 patterns: match the HTML as served.
- Check and reporter plugins are discovered automatically: a new module with
  `@register` is enough, `__init__.py` needs no edit.
- `make check`: lint, typecheck and tests, the same gates as CI.

### Changed

- `junit` and `sarif` reports leave out `info` findings: in junit each was a
  failed test even with exit code 0, in Code Scanning an alert with nothing to
  fix. The other formats keep them.
- SARIF has one result per check and target (`final_url`) instead of one per
  link and page: a broken footer link is one alert. Source pages are a count
  and a sample. Each result carries `partialFingerprints.primaryLocationLineHash`
  made of the check and the target, so Code Scanning keeps an alert across runs
  whatever its message says. The tool reports its version and project URL, and
  each rule a title, a description and help.
- The default `User-Agent` is `findbrokenlinks/<version>
  (+https://github.com/as-mnt/findbrokenlinks)` instead of a placeholder.
- Responses are streamed. Binary bodies (PDF, archives, images) are not
  downloaded; text bodies are capped by `--max-body-bytes` (default 1 MB).
- Requests send `Accept` and `Accept-Language` next to the `User-Agent`, which
  avoids many false 403 responses from web application firewalls.
- Network errors are classified as `timeout`, `dns`, `ssl`, `ssl_chain`,
  `connect` or `network`.
- A site whose server omits the intermediate certificate (`ssl_chain`) is
  crawled anyway: the request is retried without verification and reported as a
  `NETWORK_ERROR` warning instead of failing the crawl.
- `--use-sitemap` fetches the sitemap through the crawler's fetcher (rate limit,
  headers, body cap), and broken sitemap URLs become findings.
- Numeric options are validated when arguments are parsed; a bad value exits
  with code 2.
- An unknown `--format` or an unknown placeholder in `-o` exits with code 2; it
  used to exit with 1, the same code as "broken links found".
- The start URL must be `http://` or `https://` with a host and, if it has a
  port, a port from 1 to 65535; anything else exits with code 2, with a hint
  when the scheme is missing. A URL like
  `docs.example.org` used to be crawled as one `NETWORK_ERROR` finding: exit 1,
  or 0 with `--fail-on never`, with nothing checked.
- A `--patterns` file is loaded when arguments are parsed: an invalid one exits
  with code 2 before the crawl starts instead of failing in the middle of it.

### Fixed

- `SOFT_404_PROBE` no longer warns about pages of a host whose home page is the
  same as its not-found page: example.com, or a single-page application, where
  it warned on every page. It now compares bodies there no more and reports that
  once, as an `info` finding on the home page; links redirected to the
  not-found page are still flagged. A link to a home page is not flagged when
  it stays on its host or lands where that host's home page does (a `www.`
  alias). With the check disabled, the probe sends no
  requests.
- In `internal` and `internal+external` modes, a page reached through a redirect
  to another host is no longer parsed for links.
- JavaScript, CSS and JSON responses are no longer parsed as HTML: string
  literals in JavaScript produced fake findings.
- `text/plain` responses were downloaded and then skipped; they are now
  examined like HTML.
- The `nginx_default_404` and `tilda_404` soft-404 patterns never matched; they
  now use the `raw` target.
- `grouped-json` aggregates every finding of a group instead of copying fields
  from the first one.
- A multi-format run no longer writes `json` and `grouped-json` to the same file.
- `--patterns` with a path that does not exist (or is a directory) exits with
  code 2. It used to be ignored silently, dropping the user's patterns.
- The README no longer says that SARIF output can be uploaded to GitHub Code
  Scanning: Code Scanning rejects it.

### Removed

- Unused runtime dependencies `jinja2` and `rich`.

## [0.1.0] - 2026-06-01

Initial implementation. Not published to PyPI.

### Added

- Async crawler: worker pool, token-bucket rate limit, `robots.txt`,
  deduplication by final URL after redirects.
- Crawl modes `page`, `internal` and `internal+external`.
- Checks `HTTP_ERROR`, `NETWORK_ERROR`, `REDIRECT_TO_HOME`, `REDIRECT_CHAIN`,
  `SOFT_404_PATTERN` and `SOFT_404_PROBE`.
- Report formats `csv`, `tsv`, `json`, `html`, `markdown`, `junit` and `sarif`.
- Built-in soft-404 patterns for common CMSs; extra patterns with `--patterns`.
- Exit code 1 when an error-level finding is present.

[Unreleased]: https://github.com/as-mnt/findbrokenlinks/compare/v1.0.0...main
[1.0.0]: https://github.com/as-mnt/findbrokenlinks/compare/de1dda6...v1.0.0
[0.1.0]: https://github.com/as-mnt/findbrokenlinks/commit/de1dda6
