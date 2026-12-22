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
def bundle(tmp_path):
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "alerts.json").write_text(json.dumps({"alerts": [
        {"id": "a4", "time": "2024-05-02T09:00:00Z", "service": "loader", "severity": "ERROR", "summary": "load failed again"},
        {"id": "a2", "time": "2024-05-01T10:05:00Z", "service": "dashboard", "severity": "WARNING", "summary": "table stale"},
        {"id": "a3", "time": "2024-05-01T10:03:00Z", "service": "billing", "severity": "ERROR", "summary": "disk almost full"},
        {"id": "a1", "time": "2024-05-01T10:01:00Z", "service": "loader", "severity": "CRITICAL", "summary": "load failed"}]}))
    (tmp_path / "dependency_map.yaml").write_text("loader:\n  upstream: [raw_ingest]\ndashboard:\n  upstream: [loader]\n")
    load_bundle(tmp_path)
    return tmp_path


def test_list_alerts_chronological_with_ids(bundle):
    c = call_tool("list_alerts").content
    assert c.splitlines()[0].startswith("list_alerts: 4 alert(s)")
    assert [c.index(i) for i in ("id=a1", "id=a3", "id=a2", "id=a4")] == sorted(c.index(i) for i in ("id=a1", "id=a3", "id=a2", "id=a4"))


def test_list_alerts_filters(bundle):
    c = call_tool("list_alerts", severity="ERROR").content
    assert "id=a2" not in c and "id=a1" in c            # WARNING filtered out
    assert "id=a3" not in call_tool("list_alerts", component="load").content
    c = call_tool("list_alerts", time_range="2024-05-02T00:00:00Z/").content
    assert "id=a4" in c and "id=a1" not in c
    assert "no alerts match" in call_tool("list_alerts", component="zzz").content


def test_list_alerts_limit(bundle):
    r = call_tool("list_alerts", limit=2)
    assert "showing first 2" in r.content and r.content.count("[alerts/") == 2


def test_group_alerts_clusters_by_time_and_dependency(bundle):
    c = call_tool("group_alerts").content
    assert "4 alert(s) -> 3 group(s)" in c
    g1 = c.split("G2:")[0]
    assert "loader, dashboard" in g1 and "most upstream per dependency map: loader" in g1
    assert "billing" not in g1                        # unrelated component, own group
    assert "G3:" in c and "load failed again" in c.split("G3:")[1]   # next day -> separate


def test_group_alerts_window_merges_days(bundle):
    c = call_tool("group_alerts", window_minutes=2000).content
    assert "3 group" not in c and "-> 2 group(s)" in c


def test_group_alerts_message_similarity(tmp_path):
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "a.jsonl").write_text(
        '{"ts":"2024-05-01T10:00:00Z","service":"a","msg":"connection timeout to warehouse host"}\n'
        '{"ts":"2024-05-01T10:02:00Z","service":"b","msg":"connection timeout to warehouse host retry"}\n')
    load_bundle(tmp_path)
    assert "-> 1 group(s)" in call_tool("group_alerts").content


def test_group_alerts_empty(tmp_path):
    load_bundle(tmp_path)
    assert "no alerts in bundle" in call_tool("group_alerts").content
