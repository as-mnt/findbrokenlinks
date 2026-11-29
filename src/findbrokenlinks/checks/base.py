from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from findbrokenlinks.models import FetchResult, Issue, LinkRef, Severity

if TYPE_CHECKING:
    from findbrokenlinks.config import Config  # noqa: F401 — used in annotations


@dataclass
class Baseline404:
    status: int | None
    final_url: str
    text_len: int
    text_hash: str
    # False when the host's home page has this same body: then the body tells a
    # missing page from a real one in nothing, and only the redirect comparison
    # is left (the crawler decides, see _ensure_probe).
    compare_body: bool = True
    # Where the host's home page ended up when the probe requested it; None when
    # it was not requested or did not answer. A link to another host's "/" that
    # lands there is an alias of the home page (www., http://), not a soft 404.
    home_final_url: str | None = None


@dataclass
class CheckContext:
    config: Config
    base_host: str
    baselines: dict[str, Baseline404] = field(default_factory=dict)  # host -> baseline
    soft404_patterns: list[Any] = field(default_factory=list)  # compiled patterns


class Check(ABC):
    code: ClassVar[str]
    severity: ClassVar[Severity] = "error"
    # Human-readable rule text, used by the sarif report (Code Scanning shows
    # it next to each alert). Optional: empty falls back to the code.
    title: ClassVar[str] = ""  # a short phrase: "Link returns an HTTP error"
    description: ClassVar[str] = ""  # when the check fires
    help: ClassVar[str] = ""  # what to do about it

    @abstractmethod
    def evaluate(
        self, link: LinkRef, fetch: FetchResult, ctx: CheckContext
    ) -> Issue | None: ...


REGISTRY: dict[str, type[Check]] = {}


def register(cls: type[Check]) -> type[Check]:
    if not getattr(cls, "code", None):
        raise TypeError(f"{cls.__name__} must define a non-empty `code`")
    if cls.code in REGISTRY:
        raise ValueError(f"Check code {cls.code!r} already registered")
    REGISTRY[cls.code] = cls
    return cls


def active_checks(ctx: CheckContext) -> list[Check]:
    """Instantiate checks honoring enable/disable config."""
    enabled = ctx.config.enabled_checks
    disabled = ctx.config.disabled_checks
    result: list[Check] = []
    for code, cls in REGISTRY.items():
        if enabled is not None and code not in enabled:
            continue
        if code in disabled:
            continue
        if code == "SOFT_404_PROBE" and not ctx.config.soft404_probe_enabled:
            continue
        result.append(cls())
    return result
