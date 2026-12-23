"""search_logs: keyword/regex search over log records with component, time and severity filters."""
from __future__ import annotations

import difflib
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


def _comp_match(want: str, r: Record) -> bool:
    """Forgiving: 'extract' matches 'extract_orders', and 'extract_orders_job' matches 'extract_orders'.
    Checks the record's component and its log file name."""
    for have in (canon(r.component), canon(_file_stem(r.source_ref))):
        if have and (want in have or (len(have) >= 3 and have in want)):
            return True
    return False


@tool("search_logs",
      "Search log records. query: space-separated terms (all must match, case-insensitive; "
      "quote phrases) or 're:<regex>'. Filters: component (substring, forgiving), time_range, minimum "
      "severity. Without a query it lists the most recent lines of the component.",
      {"query": {"type": "string", "description": "terms or 're:<regex>'; omit to list by filters"},
       "component": {"type": "string", "description": "component name or log file name (partial is fine)"},
       "time_range": {"type": "string", "description": "ISO range 'start/end' (either side optional)"},
       "severity": {"type": "string", "description": "minimum severity: DEBUG|INFO|WARNING|ERROR|CRITICAL"},
       "limit": {"type": "integer", "description": "max records (default 20, max 100); with a query the most severe are kept, without one the most recent"}})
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
        if comp and not _comp_match(comp, r):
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
        names = {canon(r.component): r.component for r in recs if r.component}
        names.update({canon(_file_stem(r.source_ref)): _file_stem(r.source_ref) for r in recs})
        comps = sorted(names.values())[:15]
        stamps = [r.timestamp for r in recs if r.timestamp]
        span = f" Log time span: {stamps[0]} .. {stamps[-1]}." if stamps else ""
        close = difflib.get_close_matches(comp, list(names), n=3, cutoff=0.5) if comp else []
        hint = f" Did you mean: {', '.join(names[c] for c in close)}?" if close else ""
        return ToolOutput(f"search_logs: no matching log records ({len(recs)} record(s) searched). {flt}\n"
                          f"Components with logs: {', '.join(comps) or 'none'}.{hint}{span}")

    chosen = hits
    recent_only = False
    if len(hits) > limit and match is None:      # no query: just the most recent lines
        chosen, recent_only = hits[-limit:], True
    elif len(hits) > limit:   # query: keep the most severe, then earliest; show chronologically
        keep = sorted(range(len(hits)), key=lambda i: (-severity_rank(hits[i].severity), i))[:limit]
        chosen = [hits[i] for i in sorted(keep)]
    sev = ", ".join(f"{k or 'n/a'}={v}" for k, v in Counter(r.severity for r in hits).most_common())
    cmp_ = ", ".join(f"{k or 'n/a'}={v}" for k, v in Counter(r.component for r in hits).most_common(5))
    shown = f", showing {'the most recent ' if recent_only else ''}{len(chosen)}" if len(hits) > len(chosen) else ""
    head = (f"search_logs: {len(hits)} match(es){shown} | by severity: {sev} | by component: {cmp_}"
            + (f" | {flt}" if flt else ""))
    if no_ts:
        head += f" | {no_ts} record(s) without timestamp skipped by time_range"
    return ToolOutput("\n".join([head] + [fmt_record(r) for r in chosen]),
                      refs_summary([r.source_ref for r in chosen]))