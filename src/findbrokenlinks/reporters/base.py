from __future__ import annotations

import dataclasses
import inspect
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar, TextIO

from findbrokenlinks.models import Finding

if TYPE_CHECKING:
    from findbrokenlinks.config import Config


class Reporter(ABC):
    name: ClassVar[str]
    file_ext: ClassVar[str] = "txt"
    # True if the reporter can emit output incrementally as findings arrive.
    # Streaming reporters must implement stream_start / stream_append / stream_finish.
    streaming: ClassVar[bool] = False

    def __init__(self, config: Config | None = None) -> None:
        # The run's settings, for reporters that need them (sarif reads
        # sarif_anchor). None when a reporter is used on its own, as in tests.
        self.config = config

    @abstractmethod
    def render(self, findings: list[Finding]) -> str:
        """Render the full report from a complete findings list."""

    # ---- streaming API (override in streaming reporters) ----

    # Default no-op header/footer — most streaming formats don't need either.
    def stream_start(self, out: TextIO) -> None:  # noqa: B027
        """Emit any header / preamble. Called once before the first finding."""

    def stream_append(self, finding: Finding, out: TextIO) -> None:
        """Emit one finding. Default implementation falls back to render-and-write."""
        raise NotImplementedError(
            f"{type(self).__name__} does not support streaming"
        )

    def stream_finish(self, out: TextIO) -> None:  # noqa: B027
        """Emit any footer / closing tokens. Called once after the last finding."""


def without_info(findings: list[Finding]) -> list[Finding]:
    """The findings without their info issues; a finding left with none is
    dropped. For reports where every entry asks for a fix: a failed test in
    junit, an alert in Code Scanning. An info finding is a note about the site
    (SOFT_404_PROBE: "content is not compared on this host"), not a defect;
    the other reports and the Action's summary keep it."""
    kept = []
    for f in findings:
        issues = [i for i in f.issues if i.severity != "info"]
        if len(issues) == len(f.issues):
            kept.append(f)
        elif issues:
            kept.append(dataclasses.replace(f, issues=issues))
    return kept


REGISTRY: dict[str, type[Reporter]] = {}


def register(cls: type[Reporter]) -> type[Reporter]:
    if not getattr(cls, "name", None):
        raise TypeError(f"{cls.__name__} must define a non-empty `name`")
    if cls.name in REGISTRY:
        raise ValueError(f"Reporter {cls.name!r} already registered")
    REGISTRY[cls.name] = cls
    return cls


def get_reporter(name: str, config: Config | None = None) -> Reporter:
    cls = REGISTRY.get(name)
    if cls is None:
        raise KeyError(f"Unknown format {name!r}. Available: {sorted(REGISTRY)}")
    # A plugin reporter may define __init__(self), as before reporters got the
    # Config: it is created without one and gets .config afterwards.
    try:
        takes_config = bool(inspect.signature(cls).parameters)
    except (TypeError, ValueError):  # no signature to read: pass it
        takes_config = True
    if takes_config:
        return cls(config)
    reporter = cls()
    reporter.config = config
    return reporter


def _row_for(finding: Finding) -> dict[str, object]:
    """Common flat row shape shared by tabular reporters."""
    issue_codes = [i.code for i in finding.issues]
    details = "; ".join(i.message for i in finding.issues)
    return {
        "source_page": finding.link.source_page,
        "link_url": finding.link.url,
        "final_url": finding.fetch.final_url,
        "anchor": finding.link.anchor or "",
        "tag": finding.link.tag,
        "status": "" if finding.fetch.status is None else finding.fetch.status,
        "redirect_chain": " -> ".join(finding.fetch.redirect_chain),
        "issue_codes": ",".join(issue_codes),
        "severity": finding.worst_severity,
        "details": details,
    }


ROW_FIELDS: tuple[str, ...] = (
    "source_page",
    "link_url",
    "final_url",
    "anchor",
    "tag",
    "status",
    "redirect_chain",
    "issue_codes",
    "severity",
    "details",
)
