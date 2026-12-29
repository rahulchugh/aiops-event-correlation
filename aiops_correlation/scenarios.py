"""Deterministic synthetic alert stream.

Planted scenarios, all with invented service names and fixed timestamps:

1. A database failure cascading upstream (db -> payments/orders/auth ->
   api -> edge), with duplicate alerts from two monitors.
2. A flapping cache check toggling every minute.
3. Unrelated noise: a search latency warning during the cascade (a
   separate dependency tree), plus two isolated warnings hours later.
"""

from __future__ import annotations

from .alerts import Alert, Severity

# 2026-01-01T00:00:00Z. Fixed so demo output never changes between runs.
BASE_TS = 1767225600


def synthetic_stream() -> list[Alert]:
    alerts: list[Alert] = []
    counter = 0

    def add(offset_s, service, check, severity, status="firing", source="monitor-a"):
        nonlocal counter
        counter += 1
        alerts.append(
            Alert(
                alert_id=f"a{counter:03d}",
                ts=BASE_TS + offset_s,
                service=service,
                check=check,
                severity=severity,
                status=status,
                source=source,
            )
        )

    # 1. Flapping cache check: toggles every 60s, eight events, warning only.
    for i in range(8):
        add(
            -1800 + i * 60,
            "cache",
            "cache_latency",
            Severity.WARNING,
            status="firing" if i % 2 == 0 else "resolved",
        )

    # 2. Database failure cascading upstream, with monitor duplicates.
    add(0, "db", "connection_pool_exhausted", Severity.CRITICAL)
    add(45, "db", "connection_pool_exhausted", Severity.CRITICAL, source="monitor-b")
    add(120, "db", "connection_pool_exhausted", Severity.CRITICAL)
    add(180, "payments", "payment_timeouts", Severity.CRITICAL)
    add(240, "payments", "payment_timeouts", Severity.CRITICAL, source="monitor-b")
    add(300, "orders", "checkout_errors", Severity.CRITICAL)
    add(360, "auth", "login_latency", Severity.WARNING)
    add(420, "api", "http_5xx_rate", Severity.CRITICAL)
    add(480, "api", "http_5xx_rate", Severity.CRITICAL, source="monitor-b")
    add(540, "edge", "edge_5xx", Severity.WARNING)
    add(660, "inventory", "stock_check_errors", Severity.WARNING)

    # 3. Unrelated noise: same window, separate dependency tree.
    add(400, "search", "search_latency", Severity.WARNING)

    # 4. Isolated warnings hours later; must stay their own incidents.
    add(7200, "batch-reporter", "job_delay", Severity.WARNING)
    add(7800, "queue", "queue_depth", Severity.WARNING)

    return alerts
