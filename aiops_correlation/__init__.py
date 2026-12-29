"""Explainable AIOps event correlation: dedup, flap suppression, and
topology-based incident grouping with a written reason for every alert."""

from .alerts import Alert, CorrelationResult, DedupedAlert, Incident, Severity
from .engine import CorrelationEngine, EngineConfig
from .scenarios import synthetic_stream
from .topology import Topology, demo_topology

__all__ = [
    "Alert",
    "CorrelationEngine",
    "CorrelationResult",
    "DedupedAlert",
    "EngineConfig",
    "Incident",
    "Severity",
    "Topology",
    "demo_topology",
    "synthetic_stream",
]
