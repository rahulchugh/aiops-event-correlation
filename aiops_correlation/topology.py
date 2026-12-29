"""Service topology: who depends on whom.

Edges point from a caller to the service it depends on (downstream).
Depth is the longest dependency chain from an entry point, so the
deepest alerting service is the natural root-cause candidate: failures
usually propagate upstream, from a dependency to its callers.
"""

from __future__ import annotations

from collections import deque


class Topology:
    def __init__(self, dependencies: dict[str, list[str]]):
        self._downstream: dict[str, set[str]] = {
            svc: set(deps) for svc, deps in dependencies.items()
        }
        for deps in dependencies.values():
            for dep in deps:
                self._downstream.setdefault(dep, set())
        self._depth = self._compute_depths()

    def services(self) -> list[str]:
        return sorted(self._downstream)

    def downstream(self, service: str) -> set[str]:
        """All transitive dependencies of a service."""
        seen: set[str] = set()
        stack = list(self._downstream.get(service, set()))
        while stack:
            svc = stack.pop()
            if svc in seen:
                continue
            seen.add(svc)
            stack.extend(self._downstream.get(svc, set()))
        return seen

    def related(self, a: str, b: str) -> bool:
        """True if one service depends (transitively) on the other."""
        if a == b:
            return True
        return b in self.downstream(a) or a in self.downstream(b)

    def path_to(self, start: str, target: str) -> list[str] | None:
        """Shortest dependency path start -> ... -> target, if one exists."""
        if start == target:
            return [start]
        queue: deque[tuple[str, list[str]]] = deque([(start, [start])])
        seen = {start}
        while queue:
            svc, path = queue.popleft()
            for dep in sorted(self._downstream.get(svc, set())):
                if dep == target:
                    return path + [dep]
                if dep not in seen:
                    seen.add(dep)
                    queue.append((dep, path + [dep]))
        return None

    def depth(self, service: str) -> int:
        return self._depth.get(service, 0)

    def _compute_depths(self) -> dict[str, int]:
        # Depth of a service = 1 + max depth of its callers, entry points 0.
        # Computed by relaxation; the graph here is a small DAG.
        depth = {svc: 0 for svc in self._downstream}
        for _ in range(len(depth) + 1):
            changed = False
            for svc, deps in self._downstream.items():
                for dep in deps:
                    if depth[dep] < depth[svc] + 1:
                        depth[dep] = depth[svc] + 1
                        changed = True
            if not changed:
                break
        return depth


def demo_topology() -> Topology:
    """A small generic commerce-shaped topology. All names are invented."""
    return Topology(
        {
            "edge": ["api"],
            "api": ["auth", "orders", "cache"],
            "auth": ["db", "cache"],
            "orders": ["payments", "inventory", "db"],
            "payments": ["db", "queue"],
            "inventory": ["db"],
            "cache": [],
            "db": [],
            "queue": [],
            # Separate trees: alerts here must never merge with the above.
            "search": ["search-index"],
            "search-index": [],
            "batch-reporter": [],
        }
    )
