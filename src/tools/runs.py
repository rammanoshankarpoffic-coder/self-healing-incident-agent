"""get_run_history: pipeline/job executions with last-success and failure-streak summary."""
from __future__ import annotations

from collections import OrderedDict

from .base import ToolOutput, tool
from .common import clamp, clip_message, echo_filters, refs_summary
from .graph import canon
from .normalize import Record, find_field

_FAIL = {"failed", "failure", "fail", "error", "errored", "timeout", "timed_out", "cancelled",
         "canceled", "aborted", "crashed", "killed", "unhealthy"}
_OK = {"success", "succeeded", "successful", "ok", "completed", "complete", "done", "passed",
       "finished", "healthy"}
_STATUS_KEYS = ("status", "state", "result", "outcome", "conclusion", "run_state")


def run_status(r: Record) -> tuple[str, str]:
    """('failed'|'success'|'other', raw status text)."""
    v = find_field(r.raw, _STATUS_KEYS, 1) if isinstance(r.raw, dict) else None
    text = str(v) if v is not None else ""
    n = canon(text)
    if n in _FAIL or n.startswith(("fail", "error")):
        return "failed", text
    if n in _OK:
        return "success", text
    return "other", text


def summary(r: Record) -> str:
    """Compact one-line run description: status, run id, row/byte counts, duration, error."""
    kind, status = run_status(r)
    raw = r.raw if isinstance(r.raw, dict) else {}
    parts = [f"status={status or '?'}"]
    for label, keys in (("run_id", ("run_id", "execution_id", "job_id", "id")),
                        ("rows", ("rows_written", "rows", "rows_loaded", "rows_processed")),
                        ("bytes_billed", ("bytes_billed", "bytes_processed")),
                        ("end", ("end_time", "ended_at", "finished_at", "completed_at")),
                        ("duration", ("duration", "duration_seconds", "elapsed", "runtime"))):
        v = find_field(raw, keys, 1)
        if v is not None:
            parts.append(f"{label}={v}")
    err = find_field(raw, ("error_message", "error", "exception", "reason", "failure_reason"), 1)
    tail = f" | {clip_message(str(err), 200, 2)}" if err is not None and kind != "success" else ""
    return " ".join(parts) + tail


def _line(r: Record) -> str:
    return f"[{r.source_ref}] {r.timestamp or 'no-ts'} {r.component or '?'} " + summary(r)


@tool("get_run_history",
      "Run history of a pipeline/job (newest runs shown) with per-pipeline summary: last success, "
      "current failure streak and the first failing run of that streak.",
      {"pipeline": {"type": "string", "description": "substring of pipeline/job name; omit for all"},
       "status": {"type": "string", "description": "only 'failed' or 'success' runs"},
       "limit": {"type": "integer", "description": "runs to show (default 15, max 100)"}})
def get_run_history(bundle, pipeline=None, status=None, limit=15) -> ToolOutput:
    limit = clamp(limit, 1, 100, 15)
    want = str(status).lower() if status else None
    if want and want not in ("failed", "success"):
        raise ValueError("status must be 'failed' or 'success'")
    allruns = bundle.records("runs")
    if not allruns:
        return ToolOutput("get_run_history: no run metadata in this bundle.")
    pl = str(pipeline).lower() if pipeline else None
    runs = [r for r in allruns if not pl or pl in r.search_text() or canon(pl) in canon(r.component)]
    flt = echo_filters(pipeline=pipeline, status=status)
    if not runs:
        names = sorted({r.component for r in allruns if r.component})[:15]
        return ToolOutput(f"get_run_history: no runs match. {flt}\nPipelines with runs: {', '.join(names) or 'unknown'}")

    by_pipe: "OrderedDict[str, list[Record]]" = OrderedDict()
    for r in runs:
        by_pipe.setdefault(r.component or "?", []).append(r)
    out = [f"get_run_history: {len(runs)} run(s) across {len(by_pipe)} pipeline(s)" + (f" | {flt}" if flt else "")]
    for name, rs in list(by_pipe.items())[:8]:
        kinds = [run_status(r)[0] for r in rs]
        ok = [r for r, k in zip(rs, kinds) if k == "success"]
        streak = 0
        for k in reversed(kinds):
            if k == "failed":
                streak += 1
            else:
                break
        s = f"  {name}: {len(rs)} runs (success={kinds.count('success')}, failed={kinds.count('failed')})"
        s += f" | last success: {ok[-1].timestamp or 'unknown'}" if ok else " | no successful run in bundle"
        if streak:
            s += f" | failing streak at end: {streak} run(s), first failing run {rs[len(rs) - streak].timestamp or 'unknown'}"
        out.append(s)
    pool = [r for r in runs if not want or run_status(r)[0] == want]
    shown = pool[-limit:]
    out.append(f"latest {len(shown)} run(s)" + (f" of {len(pool)}" if len(pool) > len(shown) else "") + ":")
    out.extend(_line(r) for r in shown)
    return ToolOutput("\n".join(out), refs_summary([r.source_ref for r in shown]))
