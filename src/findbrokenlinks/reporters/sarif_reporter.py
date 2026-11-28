"""SARIF 2.1.0, for GitHub Code Scanning and other SARIF consumers.

One result per rule and target (``final_url``, see :mod:`findbrokenlinks.targets`):
a broken link in a site-wide footer is one alert, not one per page. The
source pages are a count and a sample in the message and in ``properties``.
Info findings are left out: each result is a Code Scanning alert, and a note
about the site has nothing to fix.
GitHub Code Scanning accepts up to 25,000 results per run and keeps only 5,000
of a larger upload, so grouping is what keeps a big site's report whole.

Locations. Code Scanning rejects the whole upload if an ``artifactLocation.uri``
is an http(s) URL (roadmap stage 0). With ``--sarif-anchor PATH`` every result
is attached to line 1 of that repository file and the target goes to
``logicalLocations``. Without it, a result is located at the first page that
links to the target, with the other sample pages in ``relatedLocations``: fine
for other consumers, rejected by Code Scanning. ``relatedLocations`` are left
out with an anchor: Code Scanning requires a physical location for each, and
all of them would point at the same line.

Identity. Code Scanning tracks an alert by
``partialFingerprints.primaryLocationLineHash`` and ignores other keys. Without
one, upload-sarif hashes the text of the anchor line, so any edit to that line
would close every alert and open it again. The fingerprint here is rule +
target: the message, with its counts, can change from run to run without
breaking the alert's identity (roadmap stage 0, run 5).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from findbrokenlinks import __version__
from findbrokenlinks.checks.base import REGISTRY as CHECKS_REGISTRY
from findbrokenlinks.checks.base import Check
from findbrokenlinks.config import PROJECT_URL
from findbrokenlinks.models import SEVERITY_RANK, Finding
from findbrokenlinks.reporters.base import Reporter, register, without_info
from findbrokenlinks.targets import describe_target, group_by_target, shorten, target_record

_SARIF_LEVEL = {"error": "error", "warning": "warning", "info": "note"}
_RANK: dict[str, int] = {sev: rank for sev, rank in SEVERITY_RANK.items()}
HELP_URI = f"{PROJECT_URL}#built-in-checks"
# Code Scanning: shortDescription and fullDescription are limited to 1024 characters.
_DESCRIPTION_LIMIT = 1024
# Part of every fingerprint: changing it would reopen every alert, on purpose.
FINGERPRINT_SCHEME = "findbrokenlinks/v1"


def fingerprint(rule_id: str, final_url: str) -> str:
    """primaryLocationLineHash of a result: rule + target, nothing else."""
    key = f"{FINGERPRINT_SCHEME}\0{rule_id}\0{final_url}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _rule(code: str, check: type[Check] | None) -> dict[str, Any]:
    title = (check.title if check else "") or code
    description = (check.description if check else "") or title
    help_text = (check.help if check else "") or description
    severity = check.severity if check else "warning"
    return {
        "id": code,
        "name": check.__name__ if check else code,
        "shortDescription": {"text": shorten(title, _DESCRIPTION_LIMIT)},
        "fullDescription": {"text": shorten(description, _DESCRIPTION_LIMIT)},
        "help": {"text": f"{description}\n\n{help_text}"},
        "helpUri": HELP_URI,
        "defaultConfiguration": {"level": _SARIF_LEVEL.get(severity, "warning")},
    }


def _only(rule_id: str, finding: Finding) -> Finding:
    """The finding with just this rule's issues: a result's message and level
    must not borrow from another rule that fired on the same link."""
    issues = [i for i in finding.issues if i.code == rule_id]
    return Finding(link=finding.link, fetch=finding.fetch, issues=issues)


@register
class SarifReporter(Reporter):
    name = "sarif"
    file_ext = "sarif"

    def render(self, findings: list[Finding]) -> str:
        anchor = self.config.sarif_anchor if self.config is not None else None
        results = []
        # No info results: in Code Scanning each is an alert, and a note about
        # the site has nothing to fix (see without_info).
        for final_url, group in group_by_target(without_info(findings)).items():
            rule_ids = dict.fromkeys(i.code for f in group for i in f.issues)
            for rule_id in rule_ids:
                rule_findings = [
                    _only(rule_id, f) for f in group if any(i.code == rule_id for i in f.issues)
                ]
                record = target_record(final_url, rule_findings)
                results.append(self._result(rule_id, record, anchor))
        results.sort(
            key=lambda r: (
                -_RANK[r["properties"]["severity"]],
                -r["properties"]["occurrences"],
                r["ruleId"],
                r["properties"]["final_url"],
            )
        )

        codes = list(CHECKS_REGISTRY)
        codes += sorted({r["ruleId"] for r in results} - set(codes))  # checks not registered
        sarif = {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "findbrokenlinks",
                            "version": __version__,
                            "informationUri": PROJECT_URL,
                            "rules": [_rule(code, CHECKS_REGISTRY.get(code)) for code in codes],
                        }
                    },
                    "results": results,
                }
            ],
        }
        return json.dumps(sarif, indent=2, ensure_ascii=False)

    @staticmethod
    def _result(rule_id: str, record: dict[str, Any], anchor: str | None) -> dict[str, Any]:
        final_url = record["final_url"]
        pages = record["source_pages_sample"]
        target = {"name": final_url, "fullyQualifiedName": final_url, "kind": "url"}
        if anchor is not None:
            physical: dict[str, Any] = {
                "artifactLocation": {"uri": anchor},
                "region": {"startLine": 1},
            }
        else:
            physical = {"artifactLocation": {"uri": pages[0]}}
        result: dict[str, Any] = {
            "ruleId": rule_id,
            "level": _SARIF_LEVEL.get(record["severity"], "warning"),
            "message": {"text": describe_target(record)},
            "locations": [{"physicalLocation": physical, "logicalLocations": [target]}],
            "partialFingerprints": {"primaryLocationLineHash": fingerprint(rule_id, final_url)},
            "properties": {
                "final_url": final_url,
                "severity": record["severity"],
                "occurrences": record["occurrences"],
                "distinct_source_pages": record["distinct_source_pages"],
                "distinct_link_urls": record["distinct_link_urls"],
                "statuses": record["statuses"],
                "errors": record["errors"],
                "source_pages_sample": pages,
                "link_urls_sample": record["link_urls_sample"],
            },
        }
        if anchor is None and len(pages) > 1:
            result["relatedLocations"] = [
                {
                    "id": i,
                    "physicalLocation": {"artifactLocation": {"uri": page}},
                    "message": {"text": "also links here"},
                }
                for i, page in enumerate(pages[1:], start=1)
            ]
        return result
