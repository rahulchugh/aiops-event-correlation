"""Alert and incident data model.

Everything in this package works on plain dataclasses so the correlation
rules stay easy to read, test, and explain. Timestamps are epoch seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    INFO = 1
    WARNING = 2
    CRITICAL = 3

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.name.lower()


@dataclass(frozen=True)
class Alert:
    """One raw alert event from one monitor."""

    alert_id: str
    ts: int  # epoch seconds
    service: str
    check: str
    severity: Severity
    status: str  # "firing" or "resolved"
    source: str  # which monitor emitted it
    message: str = ""


@dataclass
class DedupedAlert:
    """Repeated firings of the same service+check collapsed into one."""

    service: str
    check: str
    severity: Severity
    first_ts: int
    last_ts: int
    count: int = 1
    sources: set[str] = field(default_factory=set)
    flapping: bool = False
    flap_reason: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.service, self.check)


@dataclass
class Incident:
    """A group of deduped alerts correlated into one incident."""

    incident_id: str
    alerts: list[DedupedAlert]
    root_cause_candidate: str
    explanations: list[str]

    @property
    def start_ts(self) -> int:
        return min(a.first_ts for a in self.alerts)

    @property
    def end_ts(self) -> int:
        return max(a.last_ts for a in self.alerts)

    @property
    def affected_services(self) -> list[str]:
        return sorted({a.service for a in self.alerts})

    @property
    def raw_alert_count(self) -> int:
        return sum(a.count for a in self.alerts)

    @property
    def severity(self) -> Severity:
        return max(a.severity for a in self.alerts)


@dataclass
class CorrelationResult:
    raw_alert_count: int
    deduped_alert_count: int
    incidents: list[Incident]
    suppressed: list[DedupedAlert]

    @property
    def noise_reduction_ratio(self) -> float:
        """Fraction of raw alert events an operator no longer has to read.

        Counts each incident as one item to read, plus each suppressed
        flapping check as one item in the suppressed list.
        """
        if self.raw_alert_count == 0:
            return 0.0
        items_to_read = len(self.incidents) + len(self.suppressed)
        return 1.0 - items_to_read / self.raw_alert_count
