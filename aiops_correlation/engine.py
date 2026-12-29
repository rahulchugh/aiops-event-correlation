"""Explainable correlation engine.

Three deterministic passes, in order:

1. Flap detection - a check toggling firing/resolved rapidly is marked
   flapping. Non-critical flapping checks are suppressed (listed with a
   reason, never silently dropped); critical ones still form incidents.
2. Deduplication - repeated firings of the same service+check inside a
   sliding window collapse into one deduped alert with a count and the
   set of monitors that reported it.
3. Topology correlation - deduped alerts that are close in time and
   related in the dependency graph (one depends on the other) group
   into one incident. The deepest downstream alerting service is the
   root-cause candidate, and every alert carries a written explanation
   of why it joined.

No ML, no scores without reasons: an operator can audit every grouping
decision from the explanation lines alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from .alerts import Alert, CorrelationResult, DedupedAlert, Incident, Severity
from .topology import Topology


@dataclass(frozen=True)
class EngineConfig:
    dedup_window_s: int = 300  # same service+check refires collapse
    correlation_window_s: int = 900  # related alerts this close group
    flap_window_s: int = 600  # status toggles counted inside this window
    flap_transition_threshold: int = 4  # toggles needed to call it flapping


class CorrelationEngine:
    def __init__(self, topology: Topology, config: EngineConfig | None = None):
        self.topology = topology
        self.config = config or EngineConfig()

    def correlate(self, alerts: list[Alert]) -> CorrelationResult:
        ordered = sorted(alerts, key=lambda a: (a.ts, a.alert_id))
        flapping = self._detect_flapping(ordered)
        deduped = self._deduplicate(ordered, flapping)
        suppressed = [
            d for d in deduped if d.flapping and d.severity < Severity.CRITICAL
        ]
        active = [d for d in deduped if d not in suppressed]
        incidents = self._group(active)
        return CorrelationResult(
            raw_alert_count=len(alerts),
            deduped_alert_count=len(deduped),
            incidents=incidents,
            suppressed=suppressed,
        )

    # -- pass 1: flap detection -------------------------------------------

    def _detect_flapping(self, alerts: list[Alert]) -> dict[tuple[str, str], str]:
        """Return {(service, check): reason} for checks toggling rapidly."""
        by_check: dict[tuple[str, str], list[Alert]] = {}
        for alert in alerts:
            by_check.setdefault((alert.service, alert.check), []).append(alert)

        flapping: dict[tuple[str, str], str] = {}
        cfg = self.config
        for key, events in by_check.items():
            transitions = [
                events[i].ts
                for i in range(1, len(events))
                if events[i].status != events[i - 1].status
            ]
            for start in transitions:
                in_window = [
                    t for t in transitions if start <= t < start + cfg.flap_window_s
                ]
                if len(in_window) >= cfg.flap_transition_threshold:
                    flapping[key] = (
                        f"{len(in_window)} firing/resolved transitions within "
                        f"{cfg.flap_window_s // 60} minutes "
                        f"(threshold {cfg.flap_transition_threshold})"
                    )
                    break
        return flapping

    # -- pass 2: deduplication --------------------------------------------

    def _deduplicate(
        self, alerts: list[Alert], flapping: dict[tuple[str, str], str]
    ) -> list[DedupedAlert]:
        cfg = self.config
        open_groups: dict[tuple[str, str], DedupedAlert] = {}
        finished: list[DedupedAlert] = []
        for alert in alerts:
            if alert.status != "firing":
                continue  # resolved events feed flap detection only
            key = (alert.service, alert.check)
            group = open_groups.get(key)
            if group is not None and alert.ts - group.last_ts <= cfg.dedup_window_s:
                group.count += 1
                group.last_ts = alert.ts
                group.sources.add(alert.source)
                group.severity = max(group.severity, alert.severity)
            else:
                if group is not None:
                    finished.append(group)
                group = DedupedAlert(
                    service=alert.service,
                    check=alert.check,
                    severity=alert.severity,
                    first_ts=alert.ts,
                    last_ts=alert.ts,
                    sources={alert.source},
                )
                if key in flapping:
                    group.flapping = True
                    group.flap_reason = flapping[key]
                open_groups[key] = group
        finished.extend(open_groups.values())
        return sorted(finished, key=lambda d: (d.first_ts, d.service, d.check))

    # -- pass 3: topology correlation -------------------------------------

    def _group(self, deduped: list[DedupedAlert]) -> list[Incident]:
        # Union-find over deduped alerts: join when close in time AND
        # related in the dependency graph.
        parent = list(range(len(deduped)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        cfg = self.config
        for i in range(len(deduped)):
            for j in range(i + 1, len(deduped)):
                a, b = deduped[i], deduped[j]
                if b.first_ts - a.last_ts > cfg.correlation_window_s:
                    break  # sorted by first_ts; later alerts only get farther
                if self.topology.related(a.service, b.service):
                    parent[find(i)] = find(j)

        groups: dict[int, list[DedupedAlert]] = {}
        for i, alert in enumerate(deduped):
            groups.setdefault(find(i), []).append(alert)

        incidents = [
            self._build_incident(n, group)
            for n, group in enumerate(
                sorted(groups.values(), key=lambda g: min(a.first_ts for a in g)),
                start=1,
            )
        ]
        return incidents

    def _build_incident(self, number: int, group: list[DedupedAlert]) -> Incident:
        # Root-cause candidate: deepest downstream alerting service,
        # earliest first-seen breaks ties. Failures propagate upstream,
        # so the deepest failure is the best first place to look.
        root_alert = max(
            group,
            key=lambda a: (self.topology.depth(a.service), -a.first_ts),
        )
        root = root_alert.service
        explanations = [
            self._explain(alert, root_alert, group_size=len(group))
            for alert in group
        ]
        return Incident(
            incident_id=f"INC-{number}",
            alerts=group,
            root_cause_candidate=root,
            explanations=explanations,
        )

    def _explain(
        self, alert: DedupedAlert, root_alert: DedupedAlert, group_size: int
    ) -> str:
        label = f"{alert.service}/{alert.check}"
        if alert.count > 1:
            label += (
                f" (x{alert.count} from {', '.join(sorted(alert.sources))}, "
                "duplicates collapsed)"
            )
        if alert is root_alert and group_size == 1:
            return (
                f"{label}: only alerting service in this incident; "
                "no related alerts inside the correlation window"
            )
        if alert is root_alert:
            return (
                f"{label}: root-cause candidate - deepest downstream "
                f"alerting service (depth {self.topology.depth(alert.service)}), "
                "failures propagate upstream from here"
            )
        root = root_alert.service
        path = self.topology.path_to(alert.service, root)
        delta_min = (alert.first_ts - root_alert.first_ts) // 60
        if path:
            return (
                f"{label}: depends on {root} via {' -> '.join(path)}; "
                f"fired {delta_min} min after the root-cause candidate"
            )
        if alert.service == root:
            return f"{label}: same service as the root-cause candidate"
        return (
            f"{label}: grouped by topology proximity and time window; "
            f"no direct dependency path to {root}, check for a shared caller"
        )
