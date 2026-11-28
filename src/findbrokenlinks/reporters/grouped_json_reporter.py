"""Group findings by ``final_url`` — one record per distinct broken target.

Real-world crawls of medium/large sites produce huge reports dominated by
site-wide footer/header links: one broken link in a template multiplies into
thousands of findings (one per page that includes the template). This reporter
collapses those into one record per ``final_url`` with the source-page list
preserved as a count plus a small sample.

The grouping and the aggregation rules live in :mod:`findbrokenlinks.targets`,
shared with SARIF and the GitHub Action.

Output shape::

    {
      "summary": {
        "raw_findings": N,
        "unique_final_urls": M,
        "reduction_percent": X.X,
        "by_severity": {"error": …, "warning": …, "info": …}
      },
      "groups": [
        {
          "final_url": "…",
          "occurrences": K,
          "distinct_source_pages": K_pages,
          "distinct_link_urls": K_links,
          "severity": "error",
          "severity_distribution": {"error": E, "warning": W, "info": I},
          "statuses": {"404": 5, "502": 2, "null": 1},
          "issue_codes": [...],
          "issue_code_counts": {"HTTP_ERROR": K, ...},
          "issue_messages": [...],
          "max_redirect_chain_length": …,
          "errors": [...],
          "content_types": [...],
          "source_pages_sample": [...],
          "link_urls_sample": [...]
        },
        ...
      ]
    }

Groups are sorted by ``occurrences`` descending so the noisiest site-wide
templates surface first.
"""

from __future__ import annotations

import json

from findbrokenlinks.models import Finding
from findbrokenlinks.reporters.base import Reporter, register
from findbrokenlinks.targets import group_by_target, target_record


@register
class GroupedJsonReporter(Reporter):
    name = "grouped-json"
    file_ext = "json"

    def render(self, findings: list[Finding]) -> str:
        records = [target_record(url, group) for url, group in group_by_target(findings).items()]
        records.sort(key=lambda r: -r["occurrences"])

        by_severity = {"error": 0, "warning": 0, "info": 0}
        for r in records:
            by_severity[r["severity"]] += 1

        total = len(findings)
        unique = len(records)
        payload = {
            "summary": {
                "raw_findings": total,
                "unique_final_urls": unique,
                "reduction_percent": (
                    round((1 - unique / total) * 100, 1) if total else 0.0
                ),
                "by_severity": by_severity,
            },
            "groups": records,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)
