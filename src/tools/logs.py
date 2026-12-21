"""search_logs: keyword/regex search over log records with component, time and severity filters."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import PurePosixPath

from .base import ToolOutput, tool
from .common import (check_min_severity, clamp, echo_filters, fmt_record, in_range, parse_time_range,
                     refs_summary)
from .graph import canon
from .normalize import Record, severity_rank


def _matcher(query):
    if not query or not str(query).strip():
        return None
    q = str(query).strip()
    if q.lower().startswith("re:"):
        try:
            rx = re.compile(q[3:], re.I)
        except re.error as exc:
            raise ValueError(f"bad regex: {exc}") from exc
        return lambda r: bool(rx.search(r.message) or rx.search(r.search_text()))
    terms = [(a or b).lower() for a, b in re.findall(r'"([^"]+)"|(\S+)', q)]
    return lambda r: all(t in r.search_text() for t in terms)


def _file_stem(ref: str) -> str:
    return PurePosixPath(re.split(r"[:#]", ref, maxsplit=1)[0]).stem


@tool("search_logs",
      "Search log records. query: space-separated terms (all must match, case-insensitive; "
      "quote phrases) or 're:<regex>'. Filters: component (substring), time_range, minimum severity.",
      {"query": {"type": "string", "description": "terms or 're:<regex>'; omit to list by filters"},
       "component": {"type": "string", "description": "substring of component / log file name"},
       "time_range": {"type": "string", "description": "ISO range 'start/end' (either side optional)"},
       "severity": {"type": "string", "description": "minimum severity: DEBUG|INFO|WARNING|ERROR|CRITICAL"},
       "limit": {"type": "integer", "description": "max records (default 20, max 100); higher severity kept first"}})
def search_logs(bundle, query=None, component=None, time_range=None, severity=None, limit=20) -> ToolOutput:
    limit = clamp(limit, 1, 100, 20)
    min_rank = check_min_severity(severity)
    start, end = parse_time_range(time_range)
    match = _matcher(query)
    comp = canon(component) if component else None
    recs = bundle.records("logs")
    hits: list[Record] = []
    no_ts = 0
    for r in recs:
        if comp and comp not in canon(r.component) and comp not in canon(_file_stem(r.source_ref)):
            continue
        if start or end:
            if r.ts is None:
                no_ts += 1
                continue
            if not in_range(r, start, end):
                continue
        if min_rank is not None and severity_rank(r.severity) < min_rank:
            continue
        if match and not match(r):
            continue
        hits.append(r)
    flt = echo_filters(query=query, component=component, time_range=time_range, severity=severity)

    if not hits:
        comps = sorted({r.component for r in recs if r.component})[:15]
        stamps = [r.timestamp for r in recs if r.timestamp]
        span = f" Log time span: {stamps[0]} .. {stamps[-1]}." if stamps else ""
        return ToolOutput(f"search_logs: no matching log records ({len(recs)} record(s) searched). {flt}\n"
                          f"Components with logs: {', '.join(comps) or 'none'}.{span}")

    chosen = hits
    if len(hits) > limit:   # keep the most severe, then earliest; show chronologically
        keep = sorted(range(len(hits)), key=lambda i: (-severity_rank(hits[i].severity), i))[:limit]
        chosen = [hits[i] for i in sorted(keep)]
    sev = ", ".join(f"{k or 'n/a'}={v}" for k, v in Counter(r.severity for r in hits).most_common())
    cmp_ = ", ".join(f"{k or 'n/a'}={v}" for k, v in Counter(r.component for r in hits).most_common(5))
    head = (f"search_logs: {len(hits)} match(es)" + (f", showing {len(chosen)}" if len(hits) > len(chosen) else "")
            + f" | by severity: {sev} | by component: {cmp_}" + (f" | {flt}" if flt else ""))
    if no_ts:
        head += f" | {no_ts} record(s) without timestamp skipped by time_range"
    return ToolOutput("\n".join([head] + [fmt_record(r) for r in chosen]),
                      refs_summary([r.source_ref for r in chosen]))
