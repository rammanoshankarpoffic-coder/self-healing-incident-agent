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
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "loader.log").write_text(
        "2024-05-01T10:00:00Z INFO started batch 42\n"
        "2024-05-01T10:01:00Z ERROR Permission denied for service account\n"
        "Traceback (most recent call last):\n"
        '  File "a.py", line 1\n  File "b.py", line 2\n  File "c.py", line 3\n'
        "PermissionError: 403 forbidden\n"
        "2024-05-01T10:02:00Z WARNING retry 1\n")
    (tmp_path / "logs" / "dashboard.log").write_text(
        "2024-05-01T10:05:00Z ERROR table stale: no new rows\n"
        "plain line without timestamp\n")          # merged into the previous record
    (tmp_path / "logs" / "untimed.log").write_text("no timestamp anywhere\n")
    load_bundle(tmp_path)
    return tmp_path


def test_query_terms_all_must_match_case_insensitive(bundle):
    c = call_tool("search_logs", query="PERMISSION denied").content
    assert c.startswith("search_logs: 1 match(es)") and "Permission denied" in c
    assert "stale" not in c


def test_traceback_kept_with_line_range_and_compacted(bundle):
    c = call_tool("search_logs", query="permission").content
    assert "[logs/loader.log:2-7]" in c
    assert "more lines" in c and "PermissionError: 403 forbidden" in c


def test_regex_query_and_bad_regex(bundle):
    assert "batch 42" in call_tool("search_logs", query="re:batch\\s+\\d+").content
    assert "bad regex" in call_tool("search_logs", query="re:(").content


def test_component_filter_matches_file_name(bundle):
    c = call_tool("search_logs", component="dash").content
    assert "table stale" in c and "started batch" not in c


def test_time_range_and_untimed_lines(bundle):
    c = call_tool("search_logs", time_range="2024-05-01T10:01:30Z/2024-05-01T10:03:00Z").content
    assert "retry 1" in c and "Permission denied" not in c
    assert "without timestamp skipped" in c


def test_min_severity(bundle):
    c = call_tool("search_logs", severity="ERROR").content
    assert "retry 1" not in c and "table stale" in c


def test_limit_prefers_severe_but_stays_chronological(bundle):
    c = call_tool("search_logs", query="re:.", limit=2).content
    lines = [l for l in c.splitlines() if l.startswith("[")]
    assert len(lines) == 2 and "showing 2" in c.splitlines()[0]
    assert all("ERROR" in l for l in lines) and "loader.log" in lines[0]


def test_no_match_gives_hints(bundle):
    c = call_tool("search_logs", query="zzzz").content
    assert "no matching log records" in c and "dashboard, loader" in c and "Log time span" in c


def test_source_ref_and_toolresult_fields(bundle):
    r = call_tool("search_logs", query="stale")
    assert r.source_ref == "logs/dashboard.log:1-2" and r.args == {"query": "stale"}

def test_component_without_query_returns_most_recent_lines(bundle):
    c = call_tool("search_logs", component="loader", limit=2).content
    lines = [l for l in c.splitlines() if l.startswith("[")]
    assert "the most recent 2" in c.splitlines()[0] and len(lines) == 2
    assert "retry 1" in lines[-1] and "started batch" not in c


def test_component_filter_is_forgiving(bundle):
    assert "table stale" in call_tool("search_logs", component="dashboard_service").content
    assert "table stale" in call_tool("search_logs", component="DASH").content
    c = call_tool("search_logs", component="loadr").content
    assert "no matching log records" in c and "Did you mean: loader" in c
