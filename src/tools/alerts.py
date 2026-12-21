"""list_alerts and group_alerts (plain code, no LLM)."""
from __future__ import annotations

import re

from .base import ToolOutput, tool
from .common import (check_min_severity, clamp, echo_filters, fmt_record, in_range, parse_time_range,
                     refs_summary)
from .graph import Graph, canon
from .normalize import Record, severity_rank

_SEV_PROP = {"type": "string", "description": "minimum severity: DEBUG|INFO|WARNING|ERROR|CRITICAL"}
_TR_PROP = {"type": "string", "description": "ISO range 'start/end' (either side optional)"}
MAX_ALERTS_FOR_GROUPING = 1000
_STOP = {"the", "and", "for", "with", "has", "was", "not", "are", "from", "this", "that", "into", "than"}


@tool("list_alerts",
      "List alerts in the bundle (chronological, compact). Filter by minimum severity, component, time range.",
      {"severity": _SEV_PROP, "component": {"type": "string", "description": "substring of component name"},
       "time_range": _TR_PROP, "limit": {"type": "integer", "description": "max alerts (default 30, max 200)"}})
def list_alerts(bundle, severity=None, component=None, time_range=None, limit=30) -> ToolOutput:
    limit = clamp(limit, 1, 200, 30)
    min_rank = check_min_severity(severity)
    start, end = parse_time_range(time_range)
    comp = canon(component) if component else None
    hits: list[Record] = []
    for r in bundle.records("alerts"):
        if comp and comp not in canon(r.component):
            continue
        if min_rank is not None and severity_rank(r.severity) < min_rank:
            continue
        if (start or end) and not in_range(r, start, end):
            continue
        hits.append(r)
    flt = echo_filters(severity=severity, component=component, time_range=time_range)
    total = len(bundle.records("alerts"))
    if not hits:
        return ToolOutput(f"list_alerts: no alerts match ({total} alert(s) in bundle). {flt}".strip())
    shown = hits[:limit]
    head = f"list_alerts: {len(hits)} alert(s)" + (f", showing first {limit}" if len(hits) > limit else "")
    lines = [head + (f" | {flt}" if flt else "")] + [fmt_record(r) for r in shown]
    return ToolOutput("\n".join(lines), refs_summary([r.source_ref for r in shown]))


# ---------------------------------------------------------------- grouping
def _tokens(msg: str) -> set[str]:
    words = re.findall(r"[a-z]{3,}", re.sub(r"[0-9a-f]{8,}", " ", msg.lower()))
    return {w for w in words if w not in _STOP}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


@tool("group_alerts",
      "Cluster related alerts into incident candidates by time window, same/dependent component and "
      "message similarity. Shows the most-upstream component of each group.",
      {"window_minutes": {"type": "integer", "description": "max gap between related alerts (default 15)"},
       "similarity": {"type": "number", "description": "message token overlap 0-1 that links alerts (default 0.5)"},
       "max_groups": {"type": "integer", "description": "groups to show (default 10)"}})
def group_alerts(bundle, window_minutes=15, similarity=0.5, max_groups=10) -> ToolOutput:
    window = clamp(window_minutes, 1, 10_080, 15) * 60
    try:
        sim = min(1.0, max(0.0, float(similarity)))
    except (TypeError, ValueError):
        sim = 0.5
    alerts = bundle.records("alerts")[:MAX_ALERTS_FOR_GROUPING]
    if not alerts:
        return ToolOutput("group_alerts: no alerts in bundle.")
    graph = Graph(bundle.dependency_edges())
    toks = [_tokens(a.message) for a in alerts]
    parent = list(range(len(alerts)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for j, aj in enumerate(alerts):
        for i in range(j):
            ai = alerts[i]
            if ai.ts and aj.ts and abs((aj.ts - ai.ts).total_seconds()) > window:
                continue
            same = bool(ai.component) and canon(ai.component) == canon(aj.component)
            if same or graph.connected(ai.component, aj.component) or _jaccard(toks[i], toks[j]) >= sim:
                parent[find(j)] = find(i)

    groups: dict[int, list[Record]] = {}
    for idx, a in enumerate(alerts):
        groups.setdefault(find(idx), []).append(a)
    ordered = sorted(groups.values(), key=lambda g: (g[0].ts is None, g[0].ts.timestamp() if g[0].ts else 0))

    out = [f"group_alerts: {len(alerts)} alert(s) -> {len(ordered)} group(s) "
           f"(window={window // 60}min, similarity>={sim})"]
    refs: list[str] = []
    shown_groups = clamp(max_groups, 1, 50, 10)
    for n, g in enumerate(ordered[:shown_groups], 1):
        comps: list[str] = []
        for a in g:
            if a.component and a.component not in comps:
                comps.append(a.component)
        sev = max((a.severity for a in g), key=severity_rank, default="")
        stamps = [a.timestamp for a in g if a.timestamp]
        span = f"{stamps[0]} .. {stamps[-1]}" if stamps else "no timestamps"
        upstream = [c for c in comps if graph.has(c) and
                    not any(canon(o) in graph.upstream(c) for o in comps if o != c)]
        out.append(f"G{n}: {len(g)} alert(s), {span}, max severity {sev or 'n/a'}")
        out.append(f"  components (first seen order): {', '.join(comps) or 'n/a'}")
        out.append(f"  earliest component: {g[0].component or 'n/a'}"
                   + (f" | most upstream per dependency map: {', '.join(upstream)}" if upstream and len(comps) > 1 else ""))
        for a in g[:5]:
            out.append("  - " + fmt_record(a, 160))
            refs.append(a.source_ref)
        if len(g) > 5:
            out.append(f"  ... +{len(g) - 5} more")
    if len(ordered) > shown_groups:
        out.append(f"... {len(ordered) - shown_groups} more group(s) not shown")
    return ToolOutput("\n".join(out), refs_summary(refs))
