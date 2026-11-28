"""Targets: findings grouped by ``final_url``.

One broken link in a site-wide footer is one finding per page that has the
footer: thousands of findings, one problem. A *target* is a distinct
``final_url``; its record aggregates every finding that ends there. The same
key serves every place that groups: the grouped-json report, SARIF results
(target + rule) and the GitHub Action's outputs, summary and annotations, so
their counts agree.

Aggregation rules (a single ``final_url`` can be reached from several request
URLs, with different statuses, redirect chains and checks):

- ``severity`` is the **worst** observed severity across the group
- ``severity_distribution`` counts how many findings landed in each bucket
- ``statuses`` is a histogram of HTTP status codes (``"null"`` key for
  network failures)
- ``issue_codes`` / ``issue_messages`` are the **union** across the group,
  deduplicated and sorted
- ``issue_code_counts`` says how many findings of the group carry each code. A
  finding can carry several codes, so these may add up to more than
  ``occurrences``
- ``max_redirect_chain_length`` is the longest chain seen
- ``errors`` and ``content_types`` are distinct non-null values
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from findbrokenlinks.models import SEVERITY_RANK, Finding

SAMPLE_SIZE = 5  # source pages and link URLs kept per target
MAX_URL_CHARS = 200  # URLs in descriptions are cut to this length

_RANK: dict[str, int] = {sev: rank for sev, rank in SEVERITY_RANK.items()}


def target_of(finding: Finding) -> str:
    """The grouping key: where the link actually ends, after redirects."""
    return finding.fetch.final_url


def group_by_target(findings: Iterable[Finding]) -> dict[str, list[Finding]]:
    """Findings by target, in order of first appearance."""
    groups: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        groups[target_of(f)].append(f)
    return dict(groups)


def worst_severity(severities: Iterable[str]) -> str:
    return max(severities, key=lambda s: _RANK.get(s, 0), default="info")


def target_record(final_url: str, group: list[Finding]) -> dict[str, Any]:
    """The aggregate of one target: the shape of a grouped-json group."""
    source_pages = sorted({f.link.source_page for f in group})
    link_urls = sorted({f.link.url for f in group})

    severities = [f.worst_severity for f in group]
    severity_distribution: Counter[str] = Counter(severities)
    statuses: Counter[str] = Counter()
    for f in group:
        # JSON object keys must be strings; preserve the None case as "null"
        # so a network-error group is still distinguishable from a real 0.
        statuses[str(f.fetch.status) if f.fetch.status is not None else "null"] += 1

    issue_code_counts: Counter[str] = Counter()
    issue_messages: set[str] = set()
    for f in group:
        # A set: a finding counts once per code even if a check repeats it.
        issue_code_counts.update({issue.code for issue in f.issues})
        issue_messages.update(issue.message for issue in f.issues)

    max_chain = max(
        (max(0, len(f.fetch.redirect_chain) - 1) for f in group),
        default=0,
    )
    errors = sorted({f.fetch.error for f in group if f.fetch.error})
    content_types = sorted({f.fetch.content_type for f in group if f.fetch.content_type})

    return {
        "final_url": final_url,
        "occurrences": len(group),
        "distinct_source_pages": len(source_pages),
        "distinct_link_urls": len(link_urls),
        "severity": worst_severity(severities),
        "severity_distribution": {
            # stable order matching summary's by_severity for easy reading
            sev: severity_distribution.get(sev, 0)
            for sev in ("error", "warning", "info")
        },
        "statuses": dict(sorted(statuses.items())),
        "issue_codes": sorted(issue_code_counts),
        "issue_code_counts": dict(sorted(issue_code_counts.items())),
        "issue_messages": sorted(issue_messages),
        "max_redirect_chain_length": max_chain,
        "errors": errors,
        "content_types": content_types,
        "source_pages_sample": source_pages[:SAMPLE_SIZE],
        "link_urls_sample": link_urls[:SAMPLE_SIZE],
    }


def shorten(text: str, limit: int = MAX_URL_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_target(record: Mapping[str, Any], *, max_messages: int = 3) -> str:
    """What is wrong with a target and where it is linked from, in plain text.

    Used for annotations and SARIF messages. The first sentence names the
    target and the problem: Code Scanning shows only that much when space is
    short.
    """
    final_url = record["final_url"]
    messages = list(record["issue_messages"])
    text = "; ".join(messages[:max_messages])
    if len(messages) > max_messages:
        text += "; …"
    description = f"{shorten(final_url)}: {text}."
    # Link URLs other than the target itself: redirects, e.g. many dead links
    # that all land on the home page.
    others = [u for u in record["link_urls_sample"] if u != final_url]
    if others:
        n_others = record["distinct_link_urls"] - (final_url in record["link_urls_sample"])
        more = " and other URLs" if n_others > 1 else ""
        description += f" Linked as {shorten(others[0])}{more}."
    pages = record["distinct_source_pages"]
    sample = record["source_pages_sample"]
    first_page = shorten(sample[0]) if sample else "?"
    if pages == 1:
        description += f" Found on {first_page}."
    else:
        description += f" Found on {pages} pages, e.g. {first_page}."
    return description
