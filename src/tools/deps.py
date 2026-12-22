"""get_dependencies: upstream causes / downstream blast radius from the dependency map."""
from __future__ import annotations

import difflib

from .base import ToolOutput, tool
from .common import clamp
from .graph import Graph, canon


@tool("get_dependencies",
      "Dependencies of a component. upstream = what it depends on (possible root causes); "
      "downstream = what depends on it (blast radius). Shows hop distance.",
      {"component": {"type": "string", "description": "component name as in the dependency map"},
       "direction": {"type": "string", "enum": ["upstream", "downstream", "both"], "description": "default upstream"},
       "depth": {"type": "integer", "description": "max hops (default: all)"}},
      required=["component"])
def get_dependencies(bundle, component, direction="upstream", depth=None) -> ToolOutput:
    d = str(direction or "upstream").lower()
    if d not in ("upstream", "downstream", "both"):
        raise ValueError("direction must be 'upstream', 'downstream' or 'both'")
    edges = bundle.dependency_edges()
    if not edges:
        return ToolOutput("get_dependencies: no dependency map found in this bundle.")
    g = Graph(edges)
    files = bundle.files("dependencies")
    ref = bundle.rel(files[0]) if files else "n/a"
    if not g.has(component):
        close = difflib.get_close_matches(canon(component), list(g.names), n=5, cutoff=0.5)
        known = ", ".join(sorted(g.names.values())[:30])
        hint = f" Did you mean: {', '.join(g.names[c] for c in close)}?" if close else ""
        return ToolOutput(f"get_dependencies: '{component}' is not in the dependency map.{hint}\nKnown components: {known}", ref)
    maxd = clamp(depth, 1, 50, 50)
    out = [f"get_dependencies: {g.names[canon(component)]} (map has {len(edges)} edge(s))"]
    for label, key, meaning in (("upstream", "up", "it depends on"), ("downstream", "down", "depends on it")):
        if d not in (label, "both"):
            continue
        hops = {c: n for c, n in g.hops(component, key).items() if n <= maxd}
        if not hops:
            out.append(f"{label} ({meaning}): none")
            continue
        out.append(f"{label} ({meaning}):")
        for n in sorted(set(hops.values())):
            names = sorted(g.names[c] for c, h in hops.items() if h == n)
            out.append(f"  hop {n}: {', '.join(names)}")
    return ToolOutput("\n".join(out), ref)
