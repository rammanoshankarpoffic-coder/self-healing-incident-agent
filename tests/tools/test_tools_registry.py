import json
import sys
import types

import pytest

from src.schemas.models import ToolResult
from src.tools import _stubs, common, guard
from src.tools.registry import call_tool, list_tools, load_bundle


@pytest.fixture(autouse=True)
def _clean():
    _stubs.set_sanitizer_override(_stubs.stub_sanitize)   # isolate from Person C's real sanitizer
    common.reset_ids()
    guard.clear_violations()
    yield
    _stubs.set_sanitizer_override(None)


@pytest.fixture
def bundle(tmp_path):
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "a.json").write_text(json.dumps([
        {"id": "a1", "time": "2024-05-01T10:00:00Z", "service": "loader", "severity": "ERROR", "summary": "load failed"}]))
    load_bundle(tmp_path)
    return tmp_path


def test_list_tools_schema_and_read_only():
    tools = list_tools()
    names = {t["name"] for t in tools}
    assert {"list_alerts", "group_alerts", "search_logs"} <= names
    for t in tools:
        assert set(t) == {"name", "description", "args_schema"} and t["args_schema"]["type"] == "object"
    bad = ("write", "delete", "remove", "restart", "deploy", "commit", "push", "apply", "chmod", "exec")
    assert not [n for n in names if any(b in n for b in bad)]


def test_call_tool_returns_valid_toolresult(bundle):
    r = call_tool("list_alerts")
    assert isinstance(r, ToolResult)
    assert r.tool_call_id == "tc-0001" and r.tool == "list_alerts"
    assert "load failed" in r.content and r.source_ref == "alerts/a.json#1"
    assert r.injection_flags == [] and r.timestamp.endswith("Z")


def test_null_args_are_dropped(bundle):
    assert "load failed" in call_tool("list_alerts", severity=None, component=None).content


def test_errors_never_raise(bundle):
    assert call_tool("nope").content.startswith("ERROR: unknown tool")
    assert "bad arguments" in call_tool("list_alerts", bogus=1).content
    assert "cannot parse time" in call_tool("list_alerts", time_range="garbage/also").content
    assert "unknown severity" in call_tool("search_logs", severity="LOUD").content


def test_no_bundle_loaded():
    from src.tools import registry
    registry._state["bundle"] = None
    assert "no incident bundle loaded" in call_tool("list_alerts").content


def test_sanitizer_is_applied_and_flags_returned(bundle):
    _stubs.set_sanitizer_override(lambda t: (t.replace("load failed", "[MASKED]"), ["possible_injection"]))
    r = call_tool("list_alerts")
    assert "[MASKED]" in r.content and "load failed" not in r.content
    assert r.injection_flags == ["possible_injection"]


def test_real_sanitizer_autodetected_and_fails_closed(bundle, monkeypatch):
    _stubs.set_sanitizer_override(None)
    fake = types.ModuleType("src.safety")
    fake.sanitize = lambda text: types.SimpleNamespace(text=text.upper(), masked_count=0, injection_flags=["x"])
    monkeypatch.setitem(sys.modules, "src.safety", fake)
    r = call_tool("list_alerts")
    assert "LOAD FAILED" in r.content and r.injection_flags == ["x"]

    def boom(text):
        raise RuntimeError("bug")
    fake.sanitize = boom
    _stubs.set_sanitizer_override(None)
    r = call_tool("list_alerts")
    assert r.content == "[content withheld: sanitizer error]" and r.injection_flags == ["sanitizer_error"]


def test_output_is_clipped(tmp_path):
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "a.json").write_text(json.dumps(
        [{"id": i, "time": "2024-05-01T10:00:00Z", "service": f"s{i}", "summary": "x" * 250} for i in range(200)]))
    load_bundle(tmp_path)
    r = call_tool("list_alerts", limit=200)
    assert len(r.content) <= common.MAX_CONTENT_CHARS + 60 and "truncated" in r.content


def test_parse_time_range_forms():
    f = common.parse_time_range
    a, b = f("2024-05-01T10:00:00Z/2024-05-01T11:00:00Z")
    assert a < b
    assert f({"start": "2024-05-01"})[1] is None
    assert f("2024-05-01T10:00:00Z .. ")[1] is None
    assert f(["2024-05-02", "2024-05-01"])[0] < f(["2024-05-02", "2024-05-01"])[1]   # swapped
    assert f(None) == (None, None)
    with pytest.raises(ValueError):
        f(["only-one"])
