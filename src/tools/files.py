"""read_file and get_config (read-only, guarded)."""
from __future__ import annotations

import difflib

from .base import ToolOutput, tool
from .common import clamp, numbered, refs_summary
from .graph import canon


def _lines(text: str) -> list[str]:
    ls = text.split("\n")
    if ls and ls[-1] == "":
        ls.pop()
    return ls


def _visible_files(bundle) -> list[str]:
    return [bundle.rel(p) for p in sorted(bundle.root.rglob("*"))
            if p.is_file() and not any(x.startswith(".") for x in p.relative_to(bundle.root).parts)
            and bundle.guard.is_allowed(p)]


def _locate(bundle, path: str) -> str:
    """Forgiving lookup. Paths from commit file lists are repo-relative (e.g. 'shipment_enricher/client.py'),
    so also try under repo/files/ and repo/, then a unique match by path suffix. A path that is not found
    (or is blocked) is returned unchanged so the guard and the normal error handling still apply."""
    p = str(path).replace("\\", "/").strip().lstrip("/")
    if not p or ".." in p.split("/"):
        return path
    for cand in (p, f"repo/files/{p}", f"repo/{p}"):
        q = bundle.root / cand
        if q.exists() and bundle.guard.is_allowed(q):
            return cand
    matches = [f for f in _visible_files(bundle) if f == p or f.endswith("/" + p)]
    return matches[0] if len(matches) == 1 else path


def _not_found(bundle, path: str) -> str:
    files = _visible_files(bundle)
    close = difflib.get_close_matches(str(path), files, n=5, cutoff=0.4)
    base = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    close += [f for f in files if f.endswith("/" + base) and f not in close][:3]
    hint = f" Did you mean: {', '.join(close[:5])}?" if close else ""
    return f"file not found in bundle: {path} (paths are relative to the bundle root, e.g. repo/files/<path>, config/<file>).{hint}"


@tool("read_file",
      "Read a file from the incident bundle with line numbers (paths are relative to the bundle root; "
      "short paths such as shipment_enricher/client.py are also found under repo/files/). "
      "A directory path lists its files. Use start_line/end_line for large files.",
      {"path": {"type": "string", "description": "bundle-relative path, e.g. config/job.yaml"},
       "start_line": {"type": "integer", "description": "first line (default 1)"},
       "end_line": {"type": "integer", "description": "last line"},
       "max_lines": {"type": "integer", "description": "cap on lines returned (default 120, max 400)"}},
      required=["path"])
def read_file(bundle, path, start_line=None, end_line=None, max_lines=120) -> ToolOutput:
    resolved = bundle.guard.resolve(_locate(bundle, path), operation="read_file")   # GuardViolation if not allowed
    if not resolved.exists():
        raise FileNotFoundError(_not_found(bundle, path))
    rel = bundle.rel(resolved)
    if resolved.is_dir():
        entries = []
        for p in sorted(resolved.rglob("*")):
            if p.is_file() and not any(x.startswith(".") for x in p.relative_to(bundle.root).parts) \
                    and bundle.guard.is_allowed(p):
                entries.append(f"  {bundle.rel(p)} ({p.stat().st_size} bytes)")
        shown = entries[:100]
        head = f"read_file: directory {rel} - {len(entries)} file(s)" + (" (first 100)" if len(entries) > 100 else "")
        return ToolOutput("\n".join([head] + shown), rel)
    text, truncated = bundle.read_text(resolved)
    if "\x00" in text[:4000]:
        return ToolOutput(f"read_file: {rel} looks like a binary file; content not shown.", rel)
    lines = _lines(text)
    total = len(lines)
    cap = clamp(max_lines, 1, 400, 120)
    a = clamp(start_line, 1, max(total, 1), 1)
    b = min(total, clamp(end_line, a, 10**9, a + cap - 1), a + cap - 1)
    head = f"read_file: {rel} lines {a}-{b} of {total}" + (" (file truncated at 2 MB)" if truncated else "")
    out = [head] + numbered(lines[a - 1:b], a)
    if b < total:
        out.append(f"... {total - b} more line(s); call again with start_line={b + 1}")
    return ToolOutput("\n".join(out), f"{rel}:{a}-{b}")


@tool("get_config",
      "Show configuration for a component. Matches config files by name; if none match, finds config "
      "files that mention the component. Optional key narrows to lines containing it. Without component, "
      "lists config files.",
      {"component": {"type": "string", "description": "component / pipeline / service name"},
       "key": {"type": "string", "description": "only lines containing this text (+1 line context)"},
       "max_files": {"type": "integer", "description": "files to show (default 3)"}})
def get_config(bundle, component=None, key=None, max_files=3) -> ToolOutput:
    files = bundle.files("config")
    if not files:
        return ToolOutput("get_config: no config files in this bundle (try read_file on a directory).")
    if not component:
        rows = [f"  {bundle.rel(p)} ({p.stat().st_size} bytes)" for p in files[:100]]
        return ToolOutput("\n".join([f"get_config: {len(files)} config file(s)"] + rows), bundle.rel(files[0]))
    comp = canon(component)
    by_name = [p for p in files if comp in canon(bundle.rel(p))]
    how = "file name matches"
    texts = {p: bundle.read_text(p)[0] for p in (by_name or files)}
    chosen = by_name
    if not chosen:
        how = "file content mentions"
        chosen = [p for p, t in texts.items() if str(component).lower() in t.lower()]
    if not chosen:
        names = ", ".join(bundle.rel(p) for p in files[:15])
        return ToolOutput(f"get_config: no config file matches or mentions '{component}'. Config files: {names}")
    limit = clamp(max_files, 1, 10, 3)
    out = [f"get_config: {len(chosen)} file(s) whose {how} '{component}'"
           + (f" (showing {limit})" if len(chosen) > limit else "")]
    refs: list[str] = []
    for p in chosen[:limit]:
        lines = _lines(texts[p].replace("\r\n", "\n"))
        rel = bundle.rel(p)
        if key:
            idx = sorted({j for i, ln in enumerate(lines) if str(key).lower() in ln.lower()
                          for j in (i - 1, i, i + 1) if 0 <= j < len(lines)})
            if not idx:
                out.append(f"--- {rel}: no line contains '{key}'")
                continue
            out.append(f"--- {rel} (lines containing '{key}')")
            out.extend(f"{j + 1:>4}| {lines[j][:400]}" for j in idx[:60])
            refs.append(f"{rel}:{idx[0] + 1}-{idx[-1] + 1}")
        else:
            shown = lines[:60]
            out.append(f"--- {rel} ({len(lines)} lines)")
            out.extend(numbered(shown))
            if len(lines) > 60:
                out.append(f"... {len(lines) - 60} more line(s); use read_file for the rest")
            refs.append(f"{rel}:1-{len(shown)}")
    return ToolOutput("\n".join(out), refs_summary(refs))