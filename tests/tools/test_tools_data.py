import json

import pytest

from src.tools import _stubs, common, guard
from src.tools.registry import call_tool, load_bundle


@pytest.fixture(autouse=True)
def _stub():
    _stubs.set_sanitizer_override(_stubs.stub_sanitize)
    common.reset_ids()
    guard.clear_violations()
    yield
    _stubs.set_sanitizer_override(None)


@pytest.fixture
def b(tmp_path):
    def w(rel, text):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    w("changes/changes.jsonl",
      '{"ts":"2024-04-30T08:00:00Z","type":"deploy","service":"loader","message":"deploy v1.4"}\n'
      '{"ts":"2024-05-01T09:30:00Z","type":"config","service":"warehouse","message":"rotated service account key"}\n')
    w("runs/runs.csv",
      "pipeline,run_id,status,start_time,error\n"
      "orders_etl,r1,success,2024-05-01T01:00:00Z,\n"
      "orders_etl,r2,FAILED,2024-05-01T02:00:00Z,permission denied on bucket\n"
      "orders_etl,r3,failed,2024-05-01T03:00:00Z,permission denied on bucket\n"
      "billing,r9,success,2024-05-01T03:00:00Z,\n")
    w("config/orders_etl.yaml", "name: orders_etl\nretries: 3\nbucket: gs://data-in\ntimeout: 30\n")
    w("config/warehouse.yaml", "name: warehouse\nused_by: orders_etl\n")
    w("config/notes.txt", "nothing relevant\n")
    w("dependencies.yaml", "orders_etl:\n  upstream: [raw_ingest]\n  downstream: [dashboard]\nraw_ingest:\n  upstream: [source_db]\n")
    w("past_incidents/pm1.json", json.dumps({"id": "INC-7", "title": "Loader permission outage", "date": "2024-02-01",
                                              "root_cause": "service account key rotated", "resolution": "re-grant role"}))
    w("past_incidents/pm2.md", "# Slow dashboard\nDate: 2024-03-01\nCaused by an unindexed join.\n")
    w("expected_answer.json", '{"root_cause": "SECRET"}')
    load_bundle(tmp_path)
    return tmp_path


# ---- get_changes
def test_get_changes_filters(b):
    c = call_tool("get_changes").content
    assert "2 change(s)" in c and "deploy v1.4" in c
    c = call_tool("get_changes", since="2024-05-01T00:00:00Z").content
    assert "rotated service account key" in c and "deploy v1.4" not in c
    assert "deploy v1.4" in call_tool("get_changes", component="loader").content
    assert "no changes match" in call_tool("get_changes", component="zzz").content


def test_get_changes_none_in_bundle(tmp_path):
    load_bundle(tmp_path)
    assert "no change history" in call_tool("get_changes").content


# ---- read_file
def test_read_file_numbered_and_ranges(b):
    r = call_tool("read_file", path="config/orders_etl.yaml", start_line=2, end_line=3)
    assert "lines 2-3 of 4" in r.content and "   2| retries: 3" in r.content and "name: orders_etl" not in r.content
    assert r.source_ref == "config/orders_etl.yaml:2-3"


def test_read_file_pagination_hint(b):
    c = call_tool("read_file", path="config/orders_etl.yaml", max_lines=2).content
    assert "lines 1-2 of 4" in c and "start_line=3" in c


def test_read_file_directory_hides_blocked(b):
    c = call_tool("read_file", path=".").content
    assert "config/orders_etl.yaml" in c and "expected_answer" not in c


def test_read_file_guard(b):
    r = call_tool("read_file", path="expected_answer.json")
    assert r.content.startswith("ERROR: BLOCKED") and "SECRET" not in r.content
    assert call_tool("read_file", path="../outside.txt").content.startswith("ERROR: BLOCKED")
    assert [v["kind"] for v in guard.get_violations()] == ["blocked_file", "outside_bundle"]
    assert call_tool("read_file", path="nope.txt").content.startswith("ERROR:")


# ---- get_config
def test_get_config_by_name_and_key(b):
    c = call_tool("get_config", component="orders_etl").content
    assert "file name matches" in c and "retries: 3" in c and "warehouse.yaml" not in c
    c = call_tool("get_config", component="orders_etl", key="retries").content
    assert "retries: 3" in c and "gs://data-in" in c      # +1 line context
    assert "timeout" not in c


def test_get_config_by_content_and_list_and_miss(b):
    c = call_tool("get_config", component="used_by").content
    assert "mentions" in c and "warehouse.yaml" in c
    assert "3 config file(s)" in call_tool("get_config").content
    assert "no config file matches" in call_tool("get_config", component="zzzz").content


# ---- get_run_history
def test_run_history_summary_and_streak(b):
    c = call_tool("get_run_history", pipeline="orders_etl").content
    assert "orders_etl: 3 runs (success=1, failed=2)" in c
    assert "last success: 2024-05-01T01:00:00Z" in c
    assert "failing streak at end: 2 run(s), first failing run 2024-05-01T02:00:00Z" in c
    assert "status=FAILED" in c and "permission denied on bucket" in c and "billing" not in c


def test_run_history_status_filter_and_errors(b):
    c = call_tool("get_run_history", status="success").content
    assert c.count("status=success") == 2 and "status=FAILED" not in c.split("latest")[1]
    assert "status must be" in call_tool("get_run_history", status="weird").content
    assert "no runs match" in call_tool("get_run_history", pipeline="zzz").content


# ---- get_dependencies
def test_dependencies_hops(b):
    c = call_tool("get_dependencies", component="orders_etl").content
    assert "hop 1: raw_ingest" in c and "hop 2: source_db" in c and "dashboard" not in c
    c = call_tool("get_dependencies", component="raw_ingest", direction="both").content
    assert "upstream" in c and "downstream" in c and "hop 2: dashboard" in c
    assert "hop 2" not in call_tool("get_dependencies", component="orders_etl", depth=1).content


def test_dependencies_unknown_component_suggests(b):
    c = call_tool("get_dependencies", component="orders-etl2").content
    assert "not in the dependency map" in c and "orders_etl" in c
    assert "direction must be" in call_tool("get_dependencies", component="orders_etl", direction="sideways").content


# ---- search_past_incidents
def test_past_incidents_ranking_and_snippet(b):
    c = call_tool("search_past_incidents", query="permission outage service account").content
    first = c.splitlines()[1]
    assert "Loader permission outage" in first and "matched 4/4" in first
    assert "root cause: service account key rotated" in c and "resolution: re-grant role" in c


def test_past_incidents_markdown_and_misses(b):
    c = call_tool("search_past_incidents", query="unindexed join dashboard").content
    assert "Slow dashboard" in c and "2024-03-01" in c
    assert "no past incident matches" in call_tool("search_past_incidents", query="kubernetes").content
    assert "no usable keywords" in call_tool("search_past_incidents", query="a b").content

def test_read_file_finds_short_repo_paths_and_suggests(b):
    (b / "repo" / "files" / "svc").mkdir(parents=True)
    (b / "repo" / "files" / "svc" / "client.py").write_text("x = 1\n")
    for p in ("repo/files/svc/client.py", "svc/client.py", "client.py", "/svc/client.py", "svc\\client.py"):
        c = call_tool("read_file", path=p).content
        assert "repo/files/svc/client.py" in c.splitlines()[0] and "x = 1" in c, p
    c = call_tool("read_file", path="svc/clent.py").content
    assert c.startswith("ERROR: file not found") and "repo/files/svc/client.py" in c
    assert call_tool("read_file", path="../outside.txt").content.startswith("ERROR: BLOCKED")
    assert call_tool("read_file", path="expected_answer.json").content.startswith("ERROR: BLOCKED")
