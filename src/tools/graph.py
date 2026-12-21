"""Tiny dependency graph (upstream -> downstream) built from Bundle.dependency_edges()."""
from __future__ import annotations

import re
from collections import deque


def canon(name: str) -> str:
    """Case/separator-insensitive component key."""
    return re.sub(r"[\s\-]+", "_", (name or "").strip().lower())


class Graph:
    def __init__(self, edges: list[tuple[str, str]]):
        self.names: dict[str, str] = {}
        self._up: dict[str, set[str]] = {}
        self._down: dict[str, set[str]] = {}
        for a, b in edges:
            ca, cb = canon(a), canon(b)
            self.names.setdefault(ca, a)
            self.names.setdefault(cb, b)
            self._down.setdefault(ca, set()).add(cb)
            self._up.setdefault(cb, set()).add(ca)
        self._cache: dict[tuple[str, str], set[str]] = {}

    def has(self, comp: str) -> bool:
        return canon(comp) in self.names

    def _walk(self, comp: str, table: dict[str, set[str]], tag: str) -> set[str]:
        start = canon(comp)
        key = (tag, start)
        if key not in self._cache:
            seen: set[str] = set()
            queue = deque([start])
            while queue:
                for nxt in table.get(queue.popleft(), ()):
                    if nxt not in seen and nxt != start:
                        seen.add(nxt)
                        queue.append(nxt)
            self._cache[key] = seen
        return self._cache[key]

    def upstream(self, comp: str) -> set[str]:
        return self._walk(comp, self._up, "up")

    def downstream(self, comp: str) -> set[str]:
        return self._walk(comp, self._down, "down")

    def connected(self, a: str, b: str) -> bool:
        """True if one is (transitively) upstream of the other."""
        ca, cb = canon(a), canon(b)
        return bool(ca and cb and ca != cb and (cb in self.upstream(a) or cb in self.downstream(a)))

    def hops(self, comp: str, direction: str) -> dict[str, int]:
        """{component_key: distance} walking 'up' (upstream) or 'down' (downstream)."""
        table = self._up if direction == "up" else self._down
        start = canon(comp)
        dist: dict[str, int] = {}
        queue = deque([(start, 0)])
        while queue:
            node, d = queue.popleft()
            for nxt in table.get(node, ()):
                if nxt != start and nxt not in dist:
                    dist[nxt] = d + 1
                    queue.append((nxt, d + 1))
        return dist
