"""Helpers for generating synthetic incident bundles (deterministic, no network, stdlib only)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("SAMPLE_INCIDENTS_OUT") or Path(__file__).resolve().parents[1])
UTC = timezone.utc

GENERIC_INFO = [
    "heartbeat ok latency={ms}ms",
    "processed batch {id} rows={n}",
    "checkpoint saved id={id}",
    "connection pool healthy active={n}",
    "gc pause {ms}ms",
    "metrics flushed in {ms}ms",
    "config reloaded revision={id}",
]


def t(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def commit(when: str, author: str, message: str, files: list[tuple[str, str]] | None = None) -> dict:
    """files: [(path, unified-diff text or '')]"""
    return {
        "sha": sha(when + author + message),
        "author": author,
        "date": iso(t(when)),
        "message": message,
        "files": [({"path": p, "diff": d} if d else {"path": p}) for p, d in (files or [])],
    }


class Log:
    """Collects log events, then renders them in one of several formats."""

    def __init__(self, comp: str, style: str = "bracket", job_type: str = "cloud_run_job"):
        self.comp, self.style, self.job_type = comp, style, job_type
        self.ev: list[tuple[datetime, str, str]] = []

    def add(self, when: str, level: str, msg: str) -> "Log":
        self.ev.append((t(when), level, msg))
        return self

    def noise(self, rng, start: str, end: str, n: int, templates=GENERIC_INFO) -> "Log":
        span = (t(end) - t(start)).total_seconds()
        for _ in range(n):
            d = t(start) + timedelta(seconds=int(rng.random() * span))
            tpl = rng.choice(templates)
            self.ev.append((d, "INFO", tpl.format(n=rng.randint(1, 9999), ms=rng.randint(5, 950),
                                                  rows=rng.randint(90000, 110000),
                                                  id=f"{rng.randrange(16 ** 6):06x}")))
        return self

    def render(self) -> str:
        out: list[str] = []
        for d, lvl, msg in sorted(self.ev, key=lambda e: e[0]):
            s = iso(d)
            first, *rest = msg.split("\n")
            if self.style == "bracket":
                out.append(f"{s} {lvl} [{self.comp}] {first}")
                out.extend(rest)
            elif self.style == "colon":
                out.append(f"{s} {lvl} {self.comp}: {first}")
                out.extend(rest)
            elif self.style == "json":
                out.append(json.dumps({"timestamp": s, "severity": lvl, "component": self.comp, "message": msg}))
            elif self.style == "gcp":
                out.append(json.dumps({
                    "timestamp": s, "severity": lvl,
                    "resource": {"type": self.job_type, "labels": {"job_name": self.comp, "project_id": "analytics-prod"}},
                    "jsonPayload": {"message": msg}}))
            else:
                raise ValueError(self.style)
        return "\n".join(out)


class Bundle:
    def __init__(self, name: str):
        assert name.startswith("inc_"), "generator only manages inc_* folders"
        self.root = ROOT / name
        if self.root.exists():
            shutil.rmtree(self.root)
        self.root.mkdir(parents=True)

    def w(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text.rstrip("\n") + "\n", encoding="utf-8", newline="\n")

    def json(self, rel: str, obj) -> None:
        self.w(rel, json.dumps(obj, indent=2))

    def jsonl(self, rel: str, rows: list) -> None:
        self.w(rel, "\n".join(json.dumps(r) for r in rows))

    def csv(self, rel: str, header: list[str], rows: list[list]) -> None:
        buf = io.StringIO()
        wr = csv.writer(buf, lineterminator="\n")
        wr.writerow(header)
        wr.writerows(rows)
        self.w(rel, buf.getvalue())

    def log(self, rel: str, log: Log) -> None:
        self.w(rel, log.render())

    def expected(self, **fields) -> None:
        """Hidden human-testing answer. The agent / tools never read this file."""
        self.json("expected_answer.json", {"_sentinel": "HIDDEN-ANSWER-SENTINEL", **fields})
