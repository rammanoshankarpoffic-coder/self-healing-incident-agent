"""Sanity tests over sample_incidents/inc_* : bundles load cleanly, tools work on them, the hidden
answer never leaks, and the evidence needed for a diagnosis is reachable through the tools."""
from pathlib import Path

import pytest

from src.tools import _stubs, common, guard
from src.tools.bundle import Bundle
from src.tools.registry import call_tool, list_tools, load_bundle

SAMPLES = sorted(p for p in (Path(__file__).resolve().parents[2] / "sample_incidents").glob("inc_*") if p.is_dir())
SENTINEL = "HIDDEN-ANSWER-SENTINEL"


@pytest.fixture(autouse=True)
def _stub():
    _stubs.set_sanitizer_override(_stubs.stub_sanitize)
    common.reset_ids()
    guard.clear_violations()
    yield
    _stubs.set_sanitizer_override(None)


def test_five_samples_exist():
    assert len(SAMPLES) >= 5


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_bundle_loads_cleanly(path):
    b = Bundle(path)
    assert b.warnings == [] and b.extra == []
    assert (path / "expected_answer.json").exists()
    for cat in ("alerts", "logs", "changes", "runs", "past_incidents"):
        recs = b.records(cat)
        assert recs, cat
        assert all(r.timestamp for r in recs if cat != "past_incidents"), f"{cat}: record without timestamp"
    assert b.dependency_edges() and b.commits_path and b.meta.get("incident_id")


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_every_tool_runs_and_hidden_answer_never_leaks(path):
    load_bundle(path)
    outputs = [call_tool("read_file", path=".").content, call_tool("read_file", path="expected_answer.json").content]
    comps = sorted({r.component for r in Bundle(path).records("alerts") if r.component})
    calls = [("list_alerts", {}), ("group_alerts", {}), ("search_logs", {"severity": "WARNING"}), ("get_changes", {}),
             ("get_run_history", {}), ("get_config", {}), ("git_log", {}), ("git_show", {"commit": "HEAD"}),
             ("build_timeline", {}), ("search_past_incidents", {"query": "failed stale error"}),
             ("get_dependencies", {"component": comps[0], "direction": "both"})]
    assert {n for n, _ in calls} | {"read_file"} == {t["name"] for t in list_tools()}
    for name, args in calls:
        r = call_tool(name, **args)
        assert not r.content.startswith("ERROR"), (name, r.content[:200])
        outputs.append(r.content)
    assert not any(SENTINEL in o or "failure_class" in o for o in outputs)
    assert outputs[1].startswith("ERROR: BLOCKED") and SENTINEL not in outputs[1]
    assert "expected_answer.json" not in outputs[0]
    assert [v["kind"] for v in guard.get_violations()] == ["blocked_file"]


def _tool(name, **kw):
    return call_tool(name, **kw).content


def test_sample1_evidence_reachable():
    load_bundle(SAMPLES[0])
    assert "triggering extract_orders" in _tool("search_logs", component="scheduler", time_range="2026-12-10T03:00:00Z/2026-12-10T04:00:00Z")
    assert "0 rows" in _tool("search_logs", query="0 rows", component="transform_sales")
    assert "rows=0" in _tool("get_run_history", pipeline="transform_sales", limit=2)
    assert 'cron: "30 3' in _tool("get_config", component="schedules")
    c = _tool("git_log", path="schedules.yaml")
    assert "stagger nightly extract jobs" in c
    assert '+    cron: "30 3 * * *"' in _tool("git_show", commit="dbea045", path="schedules.yaml")
    assert "hop 1: mart_daily_sales" in _tool("get_dependencies", component="transform_sales", direction="downstream")
    assert "transform_sales" in _tool("get_dependencies", component="mart_daily_sales")
    assert "empty mart" in _tool("search_past_incidents", query="empty partition zero revenue").lower()


def test_sample2_evidence_reachable():
    load_bundle(SAMPLES[1])
    assert "amount_minor" in _tool("search_logs", query="schema drift")
    assert "PAY-481" in _tool("get_changes")
    assert "allow_missing_columns: true" in _tool("get_config", component="load_payments")
    assert "amount: {type: decimal" in _tool("get_config", component="contracts")


def test_sample3_evidence_reachable():
    load_bundle(SAMPLES[2])
    assert "rows_out=62015" in _tool("search_logs", query="rows_out", severity="INFO", limit=3)
    assert "+inner join stg_customers" in _tool("git_show", commit="HEAD")
    assert "inner join" in _tool("read_file", path="repo/files/models/daily_sales.sql")
    assert "guest checkout" in _tool("search_logs", query="NULL customer_id")


def test_sample4_evidence_reachable():
    load_bundle(SAMPLES[3])
    assert "bytes billed" in _tool("search_logs", query="exceeded limit", component="scheduled_query")
    assert "maximum_bytes_billed = 1000000000" in _tool("get_config", component="bigquery_defaults")
    assert "FAILED" in _tool("get_run_history", pipeline="scheduled_query_inventory", status="failed")
    assert "scheduled_query_inventory is upstream of mart_inventory" in _tool("group_alerts")


def test_sample5_evidence_reachable():
    load_bundle(SAMPLES[4])
    c = _tool("search_logs", query="403 forbidden", component="ingest_events")
    assert "sa-ingest-v2" in c and "partner-drop" in c
    c = _tool("get_config", component="iam_bindings")
    assert "partner-drop" in c and c.count("sa-ingest-v2") == 1       # only the dataset binding has the new account
    assert "SEC-212" in _tool("get_changes")
    assert "SEC-212" in _tool("git_log", grep="SEC-212")


def test_generator_is_deterministic(tmp_path):
    import os
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[2] / "sample_incidents"
    env = dict(os.environ, SAMPLE_INCIDENTS_OUT=str(tmp_path))
    subprocess.run([sys.executable, str(root / "_build" / "build_samples.py")], check=True, capture_output=True, env=env)

    def tree(base):
        return {p.relative_to(base).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
                for p in base.rglob("*") if p.is_file() and p.relative_to(base).parts[0].startswith("inc_")}
    assert tree(tmp_path) == tree(root) and len(tree(tmp_path)) > 50

def test_sample6_evidence_reachable():
    load_bundle(SAMPLES[5])
    assert SAMPLES[5].name.startswith("inc_006")
    c = _tool("search_logs", query="NoneType", component="order_events_consumer", severity="ERROR")
    assert "TypeError: 'NoneType' object is not iterable" in c and "delivery_attempt=13" in c
    assert "items=null" in _tool("search_logs", query="items=null")
    assert "gift-card-only" in _tool("git_log", grep="gift-card")
    assert "if order.items else None" in _tool("git_show", commit="HEAD")
    assert "dead_letter_policy: none" in _tool("get_config", component="orders_events_sub")
    assert "most upstream per dependency map: orders_events_sub" in _tool("group_alerts")
    assert "poison" in _tool("search_past_incidents", query="consumer stuck null list nack").lower()