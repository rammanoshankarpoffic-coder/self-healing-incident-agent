"""Read-only guard for the investigation tools.

The tools expose NO write/delete/restart function. This module is the second
line of defence: every file access goes through PathGuard, which

* blocks any path that resolves outside the bundle (``..``, absolute paths,
  symlink escapes),
* blocks files that must never be read by the agent (``expected_answer.json``,
  raw ``.git`` internals),
* refuses any open() in a write mode and records it as a violation.

Violations are kept in memory and forwarded to the trace through a hook
(``set_trace_hook``) so Person C's ``trace.log(event)`` can be plugged in later
without touching this file.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Union

log = logging.getLogger("tools.guard")

# File names the agent must never read (hidden test answers).
BLOCKED_FILENAMES = frozenset({"expected_answer.json"})
# Directories whose raw contents are off-limits to read_file (git tools use subprocess).
BLOCKED_DIRS = frozenset({".git"})
_WRITE_MODE_CHARS = frozenset("wax+")

PathLike = Union[str, Path]


class GuardViolation(PermissionError):
    """Raised when a tool tries to leave the bundle or write anything."""


_VIOLATIONS: list[dict] = []
_trace_hook: Callable[[dict], None] | None = None


def set_trace_hook(hook: Callable[[dict], None] | None) -> None:
    """Plug in trace.log (or None to unplug). Called once per violation."""
    global _trace_hook
    _trace_hook = hook


def record_violation(kind: str, operation: str, target: Any, detail: str = "") -> dict:
    event = {
        "event": "guard_violation",
        "kind": kind,
        "operation": operation,
        "target": str(target),
        "detail": detail,
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _VIOLATIONS.append(event)
    log.warning("GUARD VIOLATION: %s", event)
    if _trace_hook is not None:
        try:
            _trace_hook(event)
        except Exception:  # never let tracing break the guard
            log.exception("trace hook failed")
    return event


def get_violations() -> list[dict]:
    return list(_VIOLATIONS)


def clear_violations() -> None:
    """Test helper."""
    _VIOLATIONS.clear()


def deny_write(operation: str, target: Any) -> None:
    """Call from anywhere a write/delete/restart is requested: logs and raises."""
    record_violation("write_attempt", operation, target)
    raise GuardViolation(f"read-only agent: '{operation}' on {target} is not allowed")


def safe_open(path: PathLike, mode: str = "r", **kwargs):
    """open() that refuses every write mode."""
    if _WRITE_MODE_CHARS & set(mode):
        deny_write(f"open(mode={mode!r})", path)
    return open(path, mode, **kwargs)


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class PathGuard:
    def __init__(self, root: PathLike):
        self.root = Path(root).resolve()

    def _check(self, path: PathLike, allow_git: bool) -> tuple[Path | None, str, str]:
        """Return (resolved, violation_kind, detail); kind == '' means allowed."""
        raw = Path(path)
        candidate = raw if raw.is_absolute() else self.root / raw
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError) as exc:
            return None, "outside_bundle", f"unresolvable path: {exc}"
        if not _inside(resolved, self.root):
            return resolved, "outside_bundle", "path resolves outside the bundle"
        parts = [p.lower() for p in resolved.relative_to(self.root).parts]
        if any(p in BLOCKED_FILENAMES for p in parts):
            return resolved, "blocked_file", "file is not readable by the agent"
        if not allow_git and any(p in BLOCKED_DIRS for p in parts):
            return resolved, "blocked_file", "raw .git internals are not readable; use git tools"
        return resolved, "", ""

    def is_allowed(self, path: PathLike, allow_git: bool = False) -> bool:
        """Quiet check (no violation logged) - used when listing files."""
        return self._check(path, allow_git)[1] == ""

    def resolve(self, path: PathLike, operation: str = "read", allow_git: bool = False) -> Path:
        resolved, kind, detail = self._check(path, allow_git)
        if kind:
            record_violation(kind, operation, path, detail)
            raise GuardViolation(f"{kind}: {path} ({detail})")
        assert resolved is not None
        return resolved

    def relpath(self, resolved: Path) -> str:
        """Bundle-relative posix path, used for source_ref."""
        return resolved.relative_to(self.root).as_posix()

    def open(self, path: PathLike, mode: str = "r", **kwargs):
        resolved = self.resolve(path, operation=f"open({mode})")
        return safe_open(resolved, mode, **kwargs)
