import unittest

from aiops_correlation import (
    Alert,
    CorrelationEngine,
    Severity,
    demo_topology,
    synthetic_stream,
)
from aiops_correlation.scenarios import BASE_TS


def alert(offset, service, check, severity=Severity.WARNING,
          status="firing", source="monitor-a"):
    return Alert(
        alert_id=f"{service}-{check}-{offset}-{source}",
        ts=BASE_TS + offset,
        service=service,
        check=check,
        severity=severity,
        status=status,
        source=source,
    )


class CorrelationTests(unittest.TestCase):
    def setUp(self):
        self.engine = CorrelationEngine(demo_topology())

    def test_dedup_collapses_repeats_with_count_and_sources(self):
        result = self.engine.correlate([
            alert(0, "db", "pool", Severity.CRITICAL),
            alert(60, "db", "pool", Severity.CRITICAL, source="monitor-b"),
            alert(120, "db", "pool", Severity.CRITICAL),
        ])
        self.assertEqual(result.deduped_alert_count, 1)
        self.assertEqual(len(result.incidents), 1)
        deduped = result.incidents[0].alerts[0]
        self.assertEqual(deduped.count, 3)
        self.assertEqual(deduped.sources, {"monitor-a", "monitor-b"})

    def test_dedup_window_expiry_starts_new_group(self):
        result = self.engine.correlate([
            alert(0, "db", "pool", Severity.CRITICAL),
            alert(3600, "db", "pool", Severity.CRITICAL),
        ])
        self.assertEqual(result.deduped_alert_count, 2)
        self.assertEqual(len(result.incidents), 2)

    def test_cascade_groups_with_db_as_root_cause(self):
        result = self.engine.correlate(synthetic_stream())
        cascade = max(result.incidents, key=lambda i: i.raw_alert_count)
        self.assertEqual(cascade.root_cause_candidate, "db")
        self.assertEqual(
            set(cascade.affected_services),
            {"db", "payments", "orders", "auth", "api", "edge", "inventory"},
        )
        self.assertEqual(cascade.severity, Severity.CRITICAL)
        self.assertEqual(cascade.raw_alert_count, 11)

    def test_every_alert_has_an_explanation(self):
        result = self.engine.correlate(synthetic_stream())
        for incident in result.incidents:
            self.assertEqual(len(incident.explanations), len(incident.alerts))
            for line in incident.explanations:
                self.assertTrue(line.strip())
        cascade = max(result.incidents, key=lambda i: i.raw_alert_count)
        joined = "\n".join(cascade.explanations)
        self.assertIn("root-cause candidate", joined)
        self.assertIn("depends on db via", joined)
        self.assertIn("duplicates collapsed", joined)

    def test_flapping_warning_is_suppressed_with_reason(self):
        result = self.engine.correlate(synthetic_stream())
        self.assertEqual(len(result.suppressed), 1)
        suppressed = result.suppressed[0]
        self.assertEqual((suppressed.service, suppressed.check),
                         ("cache", "cache_latency"))
        self.assertTrue(suppressed.flapping)
        self.assertIn("transitions", suppressed.flap_reason)
        incident_services = {
            svc for i in result.incidents for svc in i.affected_services
        }
        self.assertNotIn("cache", incident_services)

    def test_flapping_critical_is_not_suppressed(self):
        events = [
            alert(i * 60, "db", "pool", Severity.CRITICAL,
                  status="firing" if i % 2 == 0 else "resolved")
            for i in range(8)
        ]
        result = self.engine.correlate(events)
        self.assertEqual(result.suppressed, [])
        self.assertEqual(len(result.incidents), 1)
        self.assertTrue(result.incidents[0].alerts[0].flapping)

    def test_unrelated_alert_in_same_window_stays_separate(self):
        result = self.engine.correlate([
            alert(0, "db", "pool", Severity.CRITICAL),
            alert(60, "api", "http_5xx_rate", Severity.CRITICAL),
            alert(60, "search", "search_latency", Severity.WARNING),
        ])
        self.assertEqual(len(result.incidents), 2)
        search_incidents = [
            i for i in result.incidents if "search" in i.affected_services
        ]
        self.assertEqual(len(search_incidents), 1)
        self.assertEqual(search_incidents[0].affected_services, ["search"])

    def test_related_alerts_far_apart_in_time_stay_separate(self):
        result = self.engine.correlate([
            alert(0, "db", "pool", Severity.CRITICAL),
            alert(7200, "api", "http_5xx_rate", Severity.CRITICAL),
        ])
        self.assertEqual(len(result.incidents), 2)

    def test_planted_scenario_headline_numbers(self):
        result = self.engine.correlate(synthetic_stream())
        self.assertEqual(result.raw_alert_count, 22)
        self.assertEqual(result.deduped_alert_count, 11)
        self.assertEqual(len(result.incidents), 4)
        self.assertEqual(len(result.suppressed), 1)
        self.assertAlmostEqual(result.noise_reduction_ratio, 1 - 5 / 22)

    def test_root_cause_is_deepest_not_loudest(self):
        # Many upstream duplicates must not outvote one downstream failure.
        alerts = [alert(0, "db", "pool", Severity.CRITICAL)]
        alerts += [
            alert(60 + i * 30, "edge", "edge_5xx", Severity.CRITICAL)
            for i in range(5)
        ]
        result = self.engine.correlate(alerts)
        self.assertEqual(len(result.incidents), 1)
        self.assertEqual(result.incidents[0].root_cause_candidate, "db")

    def test_empty_stream(self):
        result = self.engine.correlate([])
        self.assertEqual(result.raw_alert_count, 0)
        self.assertEqual(result.incidents, [])
        self.assertEqual(result.noise_reduction_ratio, 0.0)

    def test_topology_depth_and_paths(self):
        topology = demo_topology()
        self.assertGreater(topology.depth("db"), topology.depth("payments"))
        self.assertGreater(topology.depth("payments"), topology.depth("api"))
        self.assertEqual(
            topology.path_to("edge", "db"),
            ["edge", "api", "auth", "db"],
        )
        self.assertIsNone(topology.path_to("search", "db"))
        self.assertFalse(topology.related("search", "api"))


if __name__ == "__main__":
    unittest.main()
