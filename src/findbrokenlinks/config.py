from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from findbrokenlinks import __version__

PROJECT_URL = "https://github.com/as-mnt/findbrokenlinks"
# Identifies the crawler honestly in the logs of the sites it checks, with a
# way to find out what it is.
DEFAULT_USER_AGENT = f"findbrokenlinks/{__version__} (+{PROJECT_URL})"

ScopeMode = Literal["page", "internal", "internal+external"]


@dataclass
class Config:
    start_url: str
    mode: ScopeMode = "internal+external"
    depth: int = 0  # 0 = unlimited
    max_pages: int = 10_000  # safety cap on total enqueued URLs; 0 = unlimited

    rate_limit_rps: float = 5.0
    concurrency: int = 10
    timeout_s: float = 15.0
    max_redirects: int = 10
    max_body_bytes: int = 1_048_576  # 1 MB; only applies to text bodies
    user_agent: str = DEFAULT_USER_AGENT
    ignore_robots: bool = False
    use_sitemap: bool = False
    # Disable TLS certificate verification (httpx verify=False). Opt-in escape
    # hatch for sites whose chain Python rejects but browsers accept — most
    # commonly a server that omits the intermediate CA ("unable to get local
    # issuer certificate"). Trade-off: with verification off the crawl proceeds,
    # but ssl / ssl_chain findings are no longer raised. Mirrors curl -k.
    insecure: bool = False

    redirect_chain_threshold: int = 3
    patterns_path: Path | None = None
    soft404_probe_enabled: bool = True

    enabled_checks: set[str] | None = None
    disabled_checks: set[str] = field(default_factory=set)

    formats: list[str] = field(default_factory=lambda: ["tsv"])
    output_path: Path | None = None
    output_dir: Path | None = None
    # sarif: the repository file (relative path) every result is attached to,
    # at line 1. GitHub Code Scanning rejects results located by URL.
    sarif_anchor: str | None = None

    verbose: bool = False
    log_file: Path | None = None
