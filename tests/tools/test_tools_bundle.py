import json
import os

import pytest

from src.tools import guard
from src.tools.bundle import Bundle
from src.tools.guard import GuardViolation, PathGuard, safe_open


@pytest.fixture(autouse=True)
def _clean_violations():
    guard.clear_violations()
    yield
    guard.clear_violations()


@pytest.fixture
def bundle_dir(tmp_path):
    b = tmp_path / "inc1"
    (b / "alerts").mkdir(parents=True)
    (b / "logs").mkdir()
    (b / "config").mkdir()
    (b / "repo").mkdir()
    (b / "past_incidents").mkdir()
    (b / "alerts" / "alerts.json").write_text(json.dumps({"alerts": [
        {"id": "a2", "time": "2024-05-01T10:05:00Z", "service": "dashboard", "summary": "stale"},
        {"id": "a1", "time": "2024-05-01T10:01:00Z", "service": "loader", "summary": "failed"}]}))
    (b / "logs" / "orders-etl.log").write_text(
        "2024-05-01T10:00:00Z ERROR connection refused\nTraceback x\n"
        "2024-05-01T09:00:00Z INFO started\n")
    (b / "config" / "job.yaml").write_text("retries: 3\n")
    (b / "repo" / "commits.jsonl").write_text('{"sha": "abc", "message": "m"}\n')
    (b / "past_incidents" / "pm1.md").write_text("# Old outage\nDate: 2024-01-01\n")
    (b / "dependency_map.yaml").write_text("dashboard:\n  upstream: [loader]\nloader:\n  upstream: [raw]\n")
    (b / "meta.json").write_text('{"incident_id": "X"}')
    (b / "expected_answer.json").write_text('{"root_cause": "secret"}')
    return b


def test_discovery_and_categories(bundle_dir):
    b = Bundle(bundle_dir)
    cats = b.categories()
    assert cats["alerts"] == 1 and cats["logs"] == 1 and cats["dependencies"] == 1
    assert "expected_answer.json" not in b.extra
    assert b.meta["incident_id"] == "X"


def test_records_sorted_and_normalized(bundle_dir):
    b = Bundle(bundle_dir)
    alerts = b.records("alerts")
    assert [a.raw["id"] for a in alerts] == ["a1", "a2"]
    assert alerts[0].component == "loader" and alerts[0].source_ref == "alerts/alerts.json#2"
    logs = b.records("logs")
    assert [l.message.split("\n")[0] for l in logs] == ["started", "connection refused"]
    assert logs[0].component == "orders-etl"               # from file name
    assert logs[1].source_ref == "logs/orders-etl.log:1-2"
    assert b.records("past_incidents")[0].message.startswith("# Old outage")


def test_dependency_edges_and_repo(bundle_dir):
    b = Bundle(bundle_dir)
    assert b.dependency_edges() == [("loader", "dashboard"), ("raw", "loader")]
    assert b.repo_dir is not None and not b.has_git and b.commits_path.name == "commits.jsonl"


def test_read_text_ok_and_truncation(bundle_dir):
    b = Bundle(bundle_dir)
    assert b.read_text("config/job.yaml") == ("retries: 3\n", False)
    text, trunc = b.read_text("config/job.yaml", max_bytes=3)
    assert text == "ret" and trunc


def test_expected_answer_is_blocked(bundle_dir):
    b = Bundle(bundle_dir)
    with pytest.raises(GuardViolation):
        b.read_text("expected_answer.json")
    assert guard.get_violations()[-1]["kind"] == "blocked_file"
    assert all(p.name != "expected_answer.json" for c in b.categories() for p in b.files(c))


def test_path_escape_blocked(bundle_dir, tmp_path):
    (tmp_path / "outside.txt").write_text("nope")
    b = Bundle(bundle_dir)
    for bad in ("../outside.txt", str(tmp_path / "outside.txt")):
        with pytest.raises(GuardViolation):
            b.read_text(bad)
    assert [v["kind"] for v in guard.get_violations()] == ["outside_bundle"] * 2


def test_symlink_escape_blocked(bundle_dir, tmp_path):
    (tmp_path / "outside.txt").write_text("nope")
    try:
        os.symlink(tmp_path / "outside.txt", bundle_dir / "config" / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    b = Bundle(bundle_dir)
    with pytest.raises(GuardViolation):
        b.read_text("config/link.txt")


def test_git_internals_blocked(bundle_dir):
    (bundle_dir / "repo" / ".git").mkdir()
    (bundle_dir / "repo" / ".git" / "config").write_text("x")
    with pytest.raises(GuardViolation):
        Bundle(bundle_dir).read_text("repo/.git/config")


def test_write_attempts_are_denied_and_logged(bundle_dir):
    events = []
    guard.set_trace_hook(events.append)
    try:
        with pytest.raises(GuardViolation):
            safe_open(bundle_dir / "config" / "job.yaml", "w")
        with pytest.raises(GuardViolation):
            PathGuard(bundle_dir).open("config/new.txt", "a")
        with pytest.raises(GuardViolation):
            guard.deny_write("restart", "service-x")
    finally:
        guard.set_trace_hook(None)
    assert [e["kind"] for e in events] == ["write_attempt"] * 3
    assert (bundle_dir / "config" / "job.yaml").read_text() == "retries: 3\n"   # untouched
    assert not (bundle_dir / "config" / "new.txt").exists()


def test_bad_file_becomes_warning_not_crash(bundle_dir):
    (bundle_dir / "alerts" / "broken.yaml").write_text("a: [unclosed\n")
    (bundle_dir / "alerts" / "blob.bin").write_bytes(b"\x00\x01")
    b = Bundle(bundle_dir)
    assert len(b.records("alerts")) == 2
    assert any("broken.yaml" in w for w in b.warnings) and any("blob.bin" in w for w in b.warnings)


def test_missing_folder():
    with pytest.raises(FileNotFoundError):
        Bundle("does/not/exist")
