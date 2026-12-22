"""Incident bundle: a folder of evidence, discovered by convention, never modified.

See src/tools/README.md for the assumed layout. Discovery is by folder/file
*name aliases* (add yours in CATEGORY_ALIASES); unknown content is still
reachable through read_file.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import loaders
from .guard import GuardViolation, PathGuard, PathLike
from .normalize import Record, edges_from_dependency_data, edges_from_text, normalize_record

CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "alerts": ("alerts", "alert", "alarms", "incidents_raw"),
    "logs": ("logs", "log", "application_logs", "app_logs"),
    "metrics": ("metrics", "metric", "monitoring"),
    "runs": ("runs", "run_metadata", "run_history", "pipeline_runs", "executions", "jobs"),
    "changes": ("changes", "change_history", "changelog", "deployments", "deploys", "tickets"),
    "config": ("config", "configs", "configuration", "conf", "settings"),
    "repo": ("repo", "repository", "git", "source", "code"),
    "past_incidents": ("past_incidents", "postmortems", "incident_history", "history", "kb"),
    "dependencies": ("dependencies", "dependency_map", "dependency", "deps", "lineage", "topology"),
    "meta": ("meta", "metadata", "manifest", "incident_meta"),
}
RECORD_CATEGORIES = ("alerts", "logs", "metrics", "runs", "changes", "past_incidents")
COMPONENT_FROM_FILENAME = frozenset({"logs"})   # logs/orders-etl.log -> component "orders-etl"
MAX_FILE_BYTES = 200 * 1024 * 1024
_COMMIT_FILES = ("commits.jsonl", "commits.json", "commits.csv", "history.jsonl", "git_log.json")


class Bundle:
    def __init__(self, root: PathLike):
        root_path = Path(root)
        if not root_path.is_dir():
            raise FileNotFoundError(f"bundle folder not found: {root}")
        self.guard = PathGuard(root_path)
        self.root = self.guard.root
        self.warnings: list[str] = []
        self.extra: list[str] = []          # top-level entries we did not recognise
        self._entries: dict[str, list[Path]] = {c: [] for c in CATEGORY_ALIASES}
        self._records: dict[str, list[Record]] = {}
        self._meta: dict | None = None
        self._edges: list[tuple[str, str]] | None = None
        self._discover()

    # ------------------------------------------------------------ discovery
    def _discover(self) -> None:
        alias_index = {a: cat for cat, aliases in CATEGORY_ALIASES.items() for a in aliases}
        for child in sorted(self.root.iterdir(), key=lambda p: p.name.lower()):
            if child.name.startswith(".") or not self.guard.is_allowed(child):
                continue
            key = (child.name if child.is_dir() else child.stem).lower().replace("-", "_").replace(" ", "_")
            cat = alias_index.get(key)
            if cat:
                self._entries[cat].append(child)
            else:
                self.extra.append(child.name)

    def categories(self) -> dict[str, int]:
        """{category: number of files}, only for categories that exist."""
        return {c: len(self.files(c)) for c in CATEGORY_ALIASES if self._entries[c]}

    def files(self, category: str) -> list[Path]:
        """Absolute, guard-approved files of a category, sorted."""
        out: list[Path] = []
        for entry in self._entries.get(category, []):
            if entry.is_file():
                out.append(entry.resolve())
            else:
                for p in sorted(entry.rglob("*")):
                    rel_parts = p.relative_to(self.root).parts
                    if p.is_file() and not any(x.startswith(".") for x in rel_parts) \
                            and self.guard.is_allowed(p):
                        out.append(p.resolve())
        return out

    def rel(self, path: Path) -> str:
        return self.guard.relpath(path.resolve())

    # ------------------------------------------------------------ records
    def records(self, category: str) -> list[Record]:
        """Normalized records of a category, sorted by timestamp (unknown ts last, file order kept)."""
        if category in self._records:
            return self._records[category]
        recs: list[Record] = []
        if category in RECORD_CATEGORIES:
            for path in self.files(category):
                recs.extend(self._load_file(path, category))
        recs.sort(key=lambda r: (r.ts is None, r.ts.timestamp() if r.ts else 0.0))
        self._records[category] = recs
        return recs

    def _load_file(self, path: Path, category: str) -> list[Record]:
        rel = self.rel(path)
        if path.stat().st_size > MAX_FILE_BYTES:
            self.warnings.append(f"{rel}: skipped (larger than {MAX_FILE_BYTES // 2**20} MB)")
            return []
        loader = loaders.get_loader(path, category)
        if loader is None:
            self.warnings.append(f"{rel}: no loader for '{path.suffix}' (still readable via read_file)")
            return []
        default_comp = ""
        if category in COMPONENT_FROM_FILENAME:
            parent = path.parent
            default_comp = path.stem if parent == self.root or parent.name.lower() in \
                CATEGORY_ALIASES[category] else parent.name
        out: list[Record] = []
        try:
            for loc, payload in loader(path):
                out.append(normalize_record(payload, f"{rel}{loc}", category, default_comp))
        except Exception as exc:  # one bad file must not kill the investigation
            self.warnings.append(f"{rel}: {type(exc).__name__}: {exc}")
        return out

    # ------------------------------------------------------------ text / structured access
    def read_text(self, path: PathLike, max_bytes: int = 2_000_000) -> tuple[str, bool]:
        """Guarded read -> (text, truncated). Raises GuardViolation if not allowed."""
        resolved = self.guard.resolve(path)
        if not resolved.is_file():
            raise FileNotFoundError(f"not a file in bundle: {path}")
        with self.guard.open(resolved, "rb") as f:
            data = f.read(max_bytes + 1)
        text = data[:max_bytes].decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
        return text, len(data) > max_bytes

    @property
    def meta(self) -> dict:
        if self._meta is None:
            self._meta = {}
            for p in self.files("meta"):
                try:
                    data = loaders.load_structured(p)
                    if isinstance(data, dict):
                        self._meta.update(data)
                except Exception as exc:
                    self.warnings.append(f"{self.rel(p)}: {exc}")
        return self._meta

    def dependency_edges(self) -> list[tuple[str, str]]:
        """Sorted (upstream, downstream) pairs from any dependency-map file(s)."""
        if self._edges is None:
            edges: set[tuple[str, str]] = set()
            for p in self.files("dependencies"):
                try:
                    if p.suffix.lower() in (".txt", ".md", ".mmd", ".dot", ".gv"):
                        edges.update(edges_from_text(self.read_text(p)[0]))
                    else:
                        edges.update(edges_from_dependency_data(loaders.load_structured(p)))
                except Exception as exc:
                    self.warnings.append(f"{self.rel(p)}: {type(exc).__name__}: {exc}")
            self._edges = sorted(edges)
        return self._edges

    # ------------------------------------------------------------ repo
    @property
    def repo_dir(self) -> Path | None:
        for e in self._entries["repo"]:
            if e.is_dir():
                return e.resolve()
        return None

    @property
    def has_git(self) -> bool:
        d = self.repo_dir
        return bool(d and (d / ".git").exists())

    @property
    def commits_path(self) -> Path | None:
        d = self.repo_dir
        if d:
            for name in _COMMIT_FILES:
                if (d / name).is_file():
                    return d / name
        return None


__all__: list[Any] = ["Bundle", "GuardViolation", "CATEGORY_ALIASES"]
