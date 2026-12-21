"""get_changes: deployments, config changes and tickets from the bundle's change history."""
from __future__ import annotations

from .base import ToolOutput, tool
from .common import clamp, echo_filters, fmt_record, parse_one, parse_time_range, refs_summary
from .graph import canon


@tool("get_changes",
      "List recent changes (deployments, config changes, tickets) since a time, newest kept if many. "
      "For code commits use git_log.",
      {"since": {"type": "string", "description": "ISO time; changes at/after it"},
       "until": {"type": "string", "description": "ISO time; changes at/before it"},
       "component": {"type": "string", "description": "text that must appear in the change record"},
       "limit": {"type": "integer", "description": "max changes (default 30, max 100)"}})
def get_changes(bundle, since=None, until=None, component=None, limit=30) -> ToolOutput:
    limit = clamp(limit, 1, 100, 30)
    start, end = parse_time_range(since)
    if until:
        end = parse_one(until)
    comp = str(component).lower() if component else None
    allrecs = bundle.records("changes")
    hits = []
    for r in allrecs:
        if (start or end) and r.ts is None:
            continue
        if start and r.ts < start or end and r.ts and r.ts > end:
            continue
        if comp and comp not in r.search_text() and canon(comp) not in canon(r.component):
            continue
        hits.append(r)
    flt = echo_filters(since=since, until=until, component=component)
    if not allrecs:
        hint = " Code commits may exist: try git_log." if bundle.repo_dir else ""
        return ToolOutput("get_changes: no change history in this bundle." + hint)
    if not hits:
        return ToolOutput(f"get_changes: no changes match ({len(allrecs)} change record(s) in bundle). {flt}".strip())
    shown = hits[-limit:]
    head = f"get_changes: {len(hits)} change(s)" + (f", showing latest {limit}" if len(hits) > limit else "")
    return ToolOutput("\n".join([head + (f" | {flt}" if flt else "")] + [fmt_record(r) for r in shown]),
                      refs_summary([r.source_ref for r in shown]))
