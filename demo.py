"""CLI demo: feed the synthetic stream, print incidents with explanations.

Run: python3 -m demo
"""

from __future__ import annotations

from datetime import datetime, timezone

from aiops_correlation import CorrelationEngine, demo_topology, synthetic_stream


def fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%H:%M:%S")


def main() -> None:
    alerts = synthetic_stream()
    result = CorrelationEngine(demo_topology()).correlate(alerts)

    print("AIOps event correlation demo (synthetic data, deterministic)")
    print("=" * 64)
    for incident in result.incidents:
        print(
            f"\n{incident.incident_id}  severity={incident.severity}  "
            f"start={fmt_ts(incident.start_ts)} UTC  "
            f"root-cause candidate: {incident.root_cause_candidate}"
        )
        print(f"  affected services: {', '.join(incident.affected_services)}")
        print(
            f"  alerts: {incident.raw_alert_count} raw -> "
            f"{len(incident.alerts)} deduped"
        )
        for line in incident.explanations:
            print(f"  - {line}")

    if result.suppressed:
        print("\nSuppressed (flapping, listed not dropped):")
        for alert in result.suppressed:
            print(
                f"  - {alert.service}/{alert.check} x{alert.count}: "
                f"{alert.flap_reason}"
            )

    items = len(result.incidents) + len(result.suppressed)
    print(
        f"\nSummary: {result.raw_alert_count} raw alert events -> "
        f"{result.deduped_alert_count} deduped -> "
        f"{len(result.incidents)} incidents + {len(result.suppressed)} suppressed"
    )
    print(
        f"Operator reads {items} items instead of {result.raw_alert_count} "
        f"({result.noise_reduction_ratio:.1%} noise reduction)"
    )


if __name__ == "__main__":
    main()
