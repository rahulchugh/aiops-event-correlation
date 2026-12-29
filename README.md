# AIOps Event Correlation (reference demo)

When a database falls over, the pager does not get one alert. It gets
dozens: the database, everything that calls it, everything that calls
those, each duplicated by every monitor watching. The operator's first
job is not fixing anything, it is figuring out which of those alerts
are the same incident and where it actually started.

This is a small, finished reference implementation of that correlation
step: **deduplicate, suppress flapping, group by topology and time,
name a root-cause candidate, and explain every grouping decision in
plain language.** It runs on a deterministic synthetic alert stream
with invented service names. It is a demo of the pattern, built from
years of building AIOps products, not a production system and not any
employer's system.

## Run it (under 5 minutes, no dependencies)

Python 3 standard library only.

```bash
python3 -m demo
python3 -m unittest discover -s tests
```

The demo plants a database failure cascading upstream through a small
service topology, a flapping cache check, and unrelated noise, then
prints the correlated incidents. Headline result:

```
Summary: 22 raw alert events -> 11 deduped -> 4 incidents + 1 suppressed
Operator reads 5 items instead of 22 (77.3% noise reduction)
```

The cascade incident reads like this (trimmed):

```
INC-1  severity=critical  root-cause candidate: db
  affected services: api, auth, db, edge, inventory, orders, payments
  alerts: 11 raw -> 7 deduped
  - db/connection_pool_exhausted (x3 from monitor-a, monitor-b, duplicates
    collapsed): root-cause candidate - deepest downstream alerting
    service (depth 4), failures propagate upstream from here
  - payments/payment_timeouts (x2 ...): depends on db via payments -> db;
    fired 3 min after the root-cause candidate
  - edge/edge_5xx: depends on db via edge -> api -> auth -> db;
    fired 9 min after the root-cause candidate
```

A search latency warning fired during the same window stays its own
incident, because `search` shares no dependency path with the cascade.
That separation matters as much as the grouping.

## Architecture

```
 raw alert events (multiple monitors, duplicates, flapping, noise)
        |
        v
 +-------------------+   toggling firing/resolved >= threshold
 | 1. Flap detection | --------------------------------------+
 +-------------------+                                       |
        |                                                    v
        v                                          suppressed list
 +-------------------+   same service+check inside    (listed with a
 | 2. Deduplication  |   the dedup window collapses,   reason, never
 +-------------------+   count + sources kept          silently dropped;
        |                                          critical flapping
        v                                          still pages)
 +------------------------+
 | 3. Topology correlation|  related in the dependency graph AND
 +------------------------+  close in time -> one incident
        |
        v
 incidents: severity rollup, affected services, root-cause
 candidate (deepest downstream failure), one explanation
 line per alert
```

Topology is a plain dependency graph (`edge -> api -> orders ->
payments -> db`, and so on). Depth is the longest chain from an entry
point, so "deepest downstream alerting service" is a computed fact,
not a heuristic score.

## Design decisions and tradeoffs

**Explainable rules before ML.** Every grouping decision produces a
sentence an operator can audit: the dependency path, the time delta,
the duplicate count. A learned model can rank root causes better at
scale, but if it cannot say why two alerts grouped, operators stop
trusting it and go back to reading raw alerts. Deterministic rules
earn trust first; ML belongs on top, with the explanations kept.

**Topology quality is the real bottleneck.** Correlation is only as
good as the dependency graph. Hand-maintained topology rots within a
quarter. In production this graph has to be learned continuously from
traces and traffic, with the hand-written version as a seed and a
sanity check. Most "our correlation does not work" postmortems are
really "our topology was wrong."

**Time windows are a tuning knob with failure modes on both sides.**
Too wide and two unrelated incidents merge into one misleading story;
too narrow and a slow cascade splits into three pages. The windows
here (5 min dedup, 15 min correlation) are config, not constants,
because the right values depend on how fast failures propagate in a
given system. Chained grouping (A joins B, B joins C) is deliberate:
cascades unfold over time, but it is also how false grouping creeps
in, which is why the topology-relatedness check gates every join.

**Suppression must be visible.** Flapping checks are listed with the
reason and the transition count, not dropped. Silent suppression is
how a real intermittent failure hides for a month. Critical flapping
is never suppressed at all: a database toggling is an incident, not
noise.

**Root-cause candidate, not root cause.** Deepest downstream failure
is the best first place to look, and the output says "candidate"
because that is all correlation can honestly claim. Confirming cause
needs metrics, logs, and change history, which is the next system
over.

## What production would add

- Streaming ingestion with late/out-of-order alert handling, instead
  of a batch list.
- Learned topology from distributed traces, refreshed continuously,
  with confidence per edge.
- A feedback loop: operator confirms or splits incidents, and those
  decisions tune windows and thresholds per service.
- Change correlation: deploys and config changes as first-class
  events next to alerts, often the actual root cause.
- Ticketing and paging integration: one incident, one page, updates
  appended instead of new pages.
- Suppression policies with expiry and ownership, so a muted check
  resurfaces instead of being forgotten.

## Layout

```
aiops_correlation/
  alerts.py      data model: Alert, DedupedAlert, Incident, result
  topology.py    dependency graph, depth, paths, relatedness
  engine.py      flap detection, dedup, topology correlation, explanations
  scenarios.py   deterministic synthetic stream with planted incidents
demo.py          CLI demo
tests/           12 unittest cases: dedup, cascade grouping and
                 root-cause pick, flap suppression (warning vs
                 critical), unrelated alerts staying separate,
                 explanation presence, headline noise numbers
```

## License

MIT. See [LICENSE](LICENSE).
