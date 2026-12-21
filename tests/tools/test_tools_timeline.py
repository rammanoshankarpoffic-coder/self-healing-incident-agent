import json

import pytest

from src.tools import _stubs, common
from src.tools.registry import call_tool, load_bundle


@pytest.fixture(autouse=True)
def _stub():
    _stubs.set_sanitizer_override(_stubs.stub_sanitize)
    common.reset_ids()
    yield
    _stubs.set_sanitizer_override(None)


@pytest.fixture
def b(tmp_path):
    def w(rel, text):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    w("alerts/a.json", json.dumps([{"id": "a1", "time": "2024-05-01T10:10:00Z", "service": "dashboard", "severity": "WARNING", "summary": "table stale"}]))
    w("logs/loader.log", "2024-05-01T10:00:00Z INFO started\n2024-05-01T10:02:00Z ERROR permission denied\n2024-05-01T10:03:00Z WARNING retry\n")
    w("changes/c.jsonl", '{"ts":"2024-05-01T09:30:00Z","service":"warehouse","message":"rotated key"}\n')
    w("runs/r.csv", "pipeline,status,start_time\nloader,success,2024-05-01T08:00:00Z\nloader,failed,2024-05-01T10:01:00Z\n")
    w("repo/commits.jsonl", '{"sha":"abc1234","author":"dev","date":"2024-05-01T09:00:00Z","message":"change role binding","files":["iam.tf"]}\n')
    load_bundle(tmp_path)
    return tmp_path


def test_timeline_merges_sources_in_time_order(b):
    c = call_tool("build_timeline").content
    stamps = [l.split("] ")[1].split(" ")[0] for l in c.splitlines() if l.startswith("[")]
    assert stamps == sorted(stamps)
    for needle in ("commit", "change", "run", "alert", "log"):
        assert f"Z {needle}" in c
    assert "started" not in c                        # INFO log hidden by default
    assert c.index("change role binding") < c.index("rotated key") < c.index("permission denied")


def test_timeline_filters(b):
    c = call_tool("build_timeline", time_range="2024-05-01T10:00:00Z/2024-05-01T10:05:00Z", sources="logs,runs").content
    assert "permission denied" in c and "table stale" not in c and "rotated key" not in c
    assert "started" in call_tool("build_timeline", min_log_severity="INFO", sources="logs").content
    c = call_tool("build_timeline", component="warehouse").content
    assert "rotated key" in c and "permission denied" not in c
    assert "unknown source" in call_tool("build_timeline", sources="nope").content


def test_timeline_limit_keeps_priority(b):
    c = call_tool("build_timeline", limit=3).content
    assert "showing 3" in c.splitlines()[0]
    assert "retry" not in c and "table stale" in c and "started" not in c   # WARNING log dropped; recent high-priority kept


def test_timeline_empty(tmp_path):
    load_bundle(tmp_path)
    assert "no events found" in call_tool("build_timeline").content
