"""build_timeline: merge alerts, logs, changes, run history and commits into one ordered timeline."""
from __future__ import annotations

from collections import Counter

from .base import ToolOutput, tool
from .common import (check_min_severity, clamp, clip_message, echo_filters, in_range, parse_time_range,
                     refs_summary)
from .gitops import history_source, load_commits
from .graph import canon
from .normalize import severity_rank
from .runs import run_status, summary

_SOURCES = ("alerts", "logs", "changes", "runs", "commits")


@tool("build_timeline",
      "Merge events from alerts, logs (WARNING+ by default), changes, run history and commits into one "
      "chronological timeline. When there are too many events, change/commit/alert/failed-run events, "
      "then ERROR logs, WARNING logs, are kept first (most recent first within a level).",
      {"time_range": {"type": "string", "description": "ISO range 'start/end' (either side optional)"},
       "component": {"type": "string", "description": "only events mentioning this text"},
       "sources": {"type": "string", "description": "comma list of: alerts,logs,changes,runs,commits (default all)"},
       "min_log_severity": {"type": "string", "description": "DEBUG|INFO|WARNING|ERROR|CRITICAL (default WARNING)"},
       "limit": {"type": "integer", "description": "events to show (default 60, max 150)"}})
def build_timeline(bundle, time_range=None, component=None, sources=None, min_log_severity="WARNING",
                   limit=60) -> ToolOutput:
    limit = clamp(limit, 1, 150, 60)
    start, end = parse_time_range(time_range)
    want = [s.strip().lower() for s in (sources.split(",") if isinstance(sources, str) else sources or _SOURCES)]
    bad = [s for s in want if s not in _SOURCES]
    if bad:
        raise ValueError(f"unknown source(s) {bad}; use {', '.join(_SOURCES)}")
    log_rank = check_min_severity(min_log_severity)
    comp = str(component).lower() if component else None
    events: list[tuple] = []   # (ts, source, priority, component, severity, text, ref)
    no_ts = 0

    def add(ts, source, prio, c, sev, text, ref, hay):
        nonlocal no_ts
        if comp and comp not in hay.lower() and canon(comp) not in canon(c):
            return
        if (start or end) and ts is None:
            no_ts += 1
            return
        if ts and ((start and ts < start) or (end and ts > end)):
            return
        events.append((ts, source, prio, c, sev, text, ref))

    for src, cat in (("alerts", "alerts"), ("logs", "logs"), ("changes", "changes")):
        if src not in want:
            continue
        for r in bundle.records(cat):
            if src == "logs":
                rank = severity_rank(r.severity)
                if log_rank is not None and rank < log_rank:
                    continue
                prio = 2 if rank >= 3 else 1
            else:
                prio = 3
            add(r.ts, src[:-1] if src != "logs" else "log", prio, r.component, r.severity,
                clip_message(r.message, 160, 2), r.source_ref, r.search_text())
    if "runs" in want:
        for r in bundle.records("runs"):
            kind, status = run_status(r)
            add(r.ts, "run", 3 if kind == "failed" else 0, r.component, "ERROR" if kind == "failed" else "",
                summary(r), r.source_ref, r.search_text())
    if "commits" in want and history_source(bundle):
        for c in load_commits(bundle, start, end, limit=200):
            add(c.ts, "commit", 3, "", "", f"{c.author}: {clip_message(c.subject, 140, 1)}"
                + (f" (files: {', '.join(c.files[:3])})" if c.files else ""), c.ref,
                f"{c.subject} {' '.join(c.files)}")

    flt = echo_filters(time_range=time_range, component=component, sources=sources)
    if not events:
        return ToolOutput(f"build_timeline: no events found. {flt}".strip())
    events.sort(key=lambda e: (e[0] is None, e[0].timestamp() if e[0] else 0))   # time order first
    counts = Counter(e[1] for e in events)
    chosen = events
    if len(events) > limit:
        keep = sorted(range(len(events)), key=lambda i: (-events[i][2], -i))[:limit]   # ties: most recent first
        chosen = [events[i] for i in sorted(keep)]
    head = (f"build_timeline: {len(events)} event(s) ({', '.join(f'{k}={v}' for k, v in counts.items())})"
            + (f", showing {len(chosen)} (highest priority kept)" if len(chosen) < len(events) else "")
            + (f" | {flt}" if flt else ""))
    if no_ts:
        head += f" | {no_ts} event(s) without timestamp skipped"
    lines = [head]
    for ts, source, _p, c, sev, text, ref in chosen:
        stamp = ts.strftime("%Y-%m-%dT%H:%M:%S") + "Z" if ts else "no-ts"
        lines.append(f"[{ref}] {stamp} {source}" + (f" {c}" if c else "") + (f" {sev}" if sev else "") + f": {text}")
    return ToolOutput("\n".join(lines), refs_summary([e[6] for e in chosen]))
