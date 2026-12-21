"""git_log and git_show - read-only history, from a real repo/.git or a repo/commits.* file.

Safety: only the allow-listed subcommands `log` and `show` are ever run, via subprocess with
shell=False; user values are validated; external diff/textconv/fsmonitor/pager are disabled.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath

from . import loaders
from .base import ToolOutput, tool
from .common import clamp, clip_message, echo_filters, parse_one, parse_time_range, refs_summary
from .guard import deny_write
from .normalize import TS_KEYS, find_field, parse_ts, to_iso

ALLOWED_GIT_SUBCOMMANDS = frozenset({"log", "show"})
_SAFE_TEXT = re.compile(r"^[\w .@+\-]{1,80}$")
_SAFE_REV = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._/~^\-]{0,80}$")
_SHA_KEYS = ("sha", "hash", "commit", "commit_hash", "commit_id", "rev", "id")
_TS_KEYS = ("author_date", "authored_date", "commit_date", "committed_date", "committed_at") + TS_KEYS


@dataclass
class Commit:
    sha: str
    author: str
    ts: datetime | None
    subject: str
    body: str = ""
    files: list[str] = field(default_factory=list)
    diffs: dict[str, str] = field(default_factory=dict)
    diff_text: str = ""
    source: str = ""

    @property
    def timestamp(self) -> str:
        return to_iso(self.ts)

    @property
    def ref(self) -> str:
        return f"git:{self.sha[:7]}"


# ---------------------------------------------------------------- git subprocess
def _run_git(bundle, args: list[str], timeout: int = 20) -> str:
    if not args or args[0] not in ALLOWED_GIT_SUBCOMMANDS:
        deny_write(f"git {' '.join(args[:1])}", bundle.root)
    cmd = ["git", "-c", "safe.directory=*", "-c", "core.fsmonitor=false", "-c", "core.pager=cat",
           "--no-pager", "-C", str(bundle.repo_dir)] + list(args)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat", LC_ALL="C")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, shell=False)
    except FileNotFoundError as exc:
        raise ValueError("git executable not found on this machine") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("git timed out") from exc
    if p.returncode != 0:
        first = (p.stderr.strip().splitlines() or ["unknown error"])[0]
        raise ValueError(f"git error: {first[:200]}")
    return p.stdout


def _repo_path(path: str) -> str:
    pp = PurePosixPath(str(path).replace("\\", "/"))
    if pp.is_absolute() or ".." in pp.parts or ".git" in pp.parts or str(path).startswith("-"):
        raise ValueError(f"path not allowed: {path}")
    return pp.as_posix()


def _log_real(bundle, start, end, author, path, grep, limit) -> list[Commit]:
    args = ["log", f"-n{limit}", "--no-color", "--name-only", "--format=%x1e%H%x1f%an%x1f%aI%x1f%s"]
    if start:
        args.append(f"--since={to_iso(start)}")
    if end:
        args.append(f"--until={to_iso(end)}")
    if author:
        if not _SAFE_TEXT.match(author):
            raise ValueError("author contains unsupported characters")
        args.append(f"--author={author}")
    if grep:
        if not _SAFE_TEXT.match(grep):
            raise ValueError("grep contains unsupported characters")
        args += ["-i", "--fixed-strings", f"--grep={grep}"]
    if path:
        args += ["--", _repo_path(path)]
    commits = []
    for block in _run_git(bundle, args).split("\x1e"):
        lines = block.strip("\n").split("\n")
        head = lines[0].split("\x1f")
        if len(head) < 4 or not head[0].strip():
            continue
        commits.append(Commit(sha=head[0].strip(), author=head[1], ts=parse_ts(head[2]),
                              subject="\x1f".join(head[3:]), files=[ln.strip() for ln in lines[1:] if ln.strip()],
                              source="git"))
    return commits


def _show_real(bundle, rev: str, path: str | None) -> str:
    if not _SAFE_REV.match(rev) or ".." in rev:
        raise ValueError(f"unsupported commit reference: {rev}")
    args = ["show", "--no-color", "--no-ext-diff", "--no-textconv", "--stat", "--patch",
            "--format=commit %H%nAuthor: %an%nDate:   %aI%n%n%B", rev]
    if path:
        args += ["--", _repo_path(path)]
    return _run_git(bundle, args)


# ---------------------------------------------------------------- commits.* file backend
def _split_files(v) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(v, str):
        return [(x, "") for x in re.split(r"[;,\s]+", v) if x]
    if isinstance(v, list):
        for it in v:
            if isinstance(it, str):
                out.append((it, ""))
            elif isinstance(it, dict):
                p = find_field(it, ("path", "filename", "file", "name"), 0)
                d = find_field(it, ("diff", "patch", "changes"), 0)
                if p is not None:
                    out.append((str(p), str(d) if d is not None else ""))
    return out


def _from_payload(payload: dict, source: str) -> Commit | None:
    sha = find_field(payload, _SHA_KEYS, 0)
    msg = find_field(payload, ("message", "subject", "msg", "title", "summary"), 1)
    if sha is None and msg is None:
        return None
    author = payload.get("author")
    if isinstance(author, dict):
        author = author.get("name") or author.get("login") or author.get("email")
    if author is None:
        author = find_field(payload, ("author_name", "committer", "user"), 1)
    files = _split_files(payload.get("files") or payload.get("changed_files") or payload.get("paths") or [])
    diff = payload.get("diff") or payload.get("patch") or ""
    subject, _, body = str(msg or "").partition("\n")
    return Commit(sha=str(sha or "unknown"), author=str(author or "unknown"),
                  ts=parse_ts(find_field(payload, _TS_KEYS, 1)), subject=subject.strip(), body=body.strip(),
                  files=[f for f, _ in files], diffs={f: d for f, d in files if d},
                  diff_text=diff if isinstance(diff, str) else "", source=source)


def _commits_file(bundle) -> list[Commit]:
    p = bundle.commits_path
    if p is None:
        return []
    loader = loaders.get_loader(p, "changes")
    out: list[Commit] = []
    if loader is None:
        return out
    try:
        for loc, payload in loader(p):
            if isinstance(payload, dict):
                c = _from_payload(payload, f"{bundle.rel(p)}{loc}")
                if c:
                    out.append(c)
    except Exception as exc:
        bundle.warnings.append(f"{bundle.rel(p)}: {type(exc).__name__}: {exc}")
    return out


def history_source(bundle) -> str:
    if bundle.has_git:
        return "git repository"
    return "commits file" if bundle.commits_path else ""


def load_commits(bundle, start=None, end=None, author=None, path=None, grep=None, limit=50) -> list[Commit]:
    """Newest first. Real git when repo/.git exists (falls back to commits file if git is unusable)."""
    if bundle.has_git:
        try:
            return _log_real(bundle, start, end, author, path, grep, limit)
        except ValueError:
            if not bundle.commits_path:
                raise
    cs = _commits_file(bundle)
    out = []
    for c in cs:
        if (start or end) and c.ts is None:
            continue
        if start and c.ts < start or end and c.ts and c.ts > end:
            continue
        if author and author.lower() not in c.author.lower():
            continue
        if path and not any(path.lower() in f.lower() for f in c.files):
            continue
        if grep and grep.lower() not in f"{c.subject}\n{c.body}\n{' '.join(c.files)}".lower():
            continue
        out.append(c)
    out.sort(key=lambda c: (c.ts is None, -(c.ts.timestamp() if c.ts else 0)))
    return out[:limit]


# ---------------------------------------------------------------- tools
@tool("git_log",
      "Commit history of the bundle's repository (newest first) with changed files. Filter by time, "
      "author, file path, or text in the commit message.",
      {"path": {"type": "string", "description": "only commits touching this file/folder"},
       "since": {"type": "string", "description": "ISO time (or 'start/end' range)"},
       "until": {"type": "string", "description": "ISO time"},
       "author": {"type": "string", "description": "author name substring"},
       "grep": {"type": "string", "description": "text in commit message / file names"},
       "limit": {"type": "integer", "description": "commits (default 15, max 100)"}})
def git_log(bundle, path=None, since=None, until=None, author=None, grep=None, limit=15) -> ToolOutput:
    src = history_source(bundle)
    if not src:
        return ToolOutput("git_log: no repository history in this bundle (no repo/.git and no repo/commits.*).")
    limit = clamp(limit, 1, 100, 15)
    start, end = parse_time_range(since)
    if until:
        end = parse_one(until)
    commits = load_commits(bundle, start, end, author, path, grep, limit)
    flt = echo_filters(path=path, since=since, until=until, author=author, grep=grep)
    if not commits:
        return ToolOutput(f"git_log: no commits match (source: {src}). {flt}".strip())
    out = [f"git_log: {len(commits)} commit(s) (source: {src}, newest first)" + (f" | {flt}" if flt else "")]
    for c in commits:
        files = ", ".join(c.files[:4]) + (f" +{len(c.files) - 4} more" if len(c.files) > 4 else "")
        out.append(f"[{c.ref}] {c.timestamp or 'no-date'} {c.author}: {clip_message(c.subject, 160, 1)}"
                   + (f" | files: {files}" if files else ""))
    return ToolOutput("\n".join(out), refs_summary([c.ref for c in commits]))


@tool("git_show",
      "Show one commit (message, changed files and diff). commit = full/short hash, or HEAD / HEAD~1. "
      "Optional path limits the diff to a file.",
      {"commit": {"type": "string", "description": "commit hash (4+ chars), HEAD, HEAD~N"},
       "path": {"type": "string", "description": "only this file's diff"},
       "max_lines": {"type": "integer", "description": "lines of output (default 150, max 400)"}},
      required=["commit"])
def git_show(bundle, commit, path=None, max_lines=150) -> ToolOutput:
    src = history_source(bundle)
    if not src:
        return ToolOutput("git_show: no repository history in this bundle.")
    cap = clamp(max_lines, 10, 400, 150)
    ref = None
    if bundle.has_git:
        try:
            text = _show_real(bundle, str(commit).strip(), path)
            m = re.match(r"commit ([0-9a-f]{7,40})", text)
            ref = f"git:{m.group(1)[:7]}" if m else "git"
        except ValueError:
            if not bundle.commits_path:
                raise
            text = None
    else:
        text = None
    if text is None:
        cs = _commits_file(bundle)
        cs.sort(key=lambda c: (c.ts is None, -(c.ts.timestamp() if c.ts else 0)))
        rev = str(commit).strip()
        if rev.upper() == "HEAD" and cs:
            c = cs[0]
        elif len(rev) >= 4 and rev.upper() != "HEAD":
            c = next((x for x in cs if x.sha.lower().startswith(rev.lower())), None)
        else:
            c = None
        if c is None:
            recent = ", ".join(x.sha[:7] for x in cs[:5])
            raise ValueError(f"commit '{commit}' not found. Recent commits: {recent or 'none'}")
        diffs = c.diffs
        if path:
            diffs = {f: d for f, d in diffs.items() if path.lower() in f.lower()}
        body = "\n".join(f"    {ln}" for ln in (c.subject + ("\n" + c.body if c.body else "")).split("\n"))
        parts = [f"commit {c.sha}", f"Author: {c.author}", f"Date:   {c.timestamp or 'unknown'}", "", body, "",
                 f"Files changed ({len(c.files)}): {', '.join(c.files) or 'unknown'}"]
        for f, d in diffs.items():
            parts += ["", f"--- {f}", d.rstrip()]
        if not diffs and c.diff_text:
            parts += ["", c.diff_text.rstrip()]
        text = "\n".join(parts)
        ref = c.ref
    lines = text.replace("\r\n", "\n").split("\n")
    if len(lines) > cap:
        lines = lines[:cap] + [f"... {len(text.splitlines()) - cap} more line(s) not shown (use path= or max_lines=)"]
    ref = ref or "git"
    return ToolOutput("\n".join(lines), f"{ref}:{path}" if path else ref)
