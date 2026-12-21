from datetime import timezone

from src.tools.normalize import (edges_from_dependency_data, edges_from_text, normalize_record,
                                 normalize_severity, parse_ts, to_iso)


def test_parse_ts_variants():
    assert to_iso(parse_ts("2024-05-01T10:00:00Z")) == "2024-05-01T10:00:00Z"
    assert to_iso(parse_ts("2024-05-01 10:00:00,250")) == "2024-05-01T10:00:00.250Z"
    assert to_iso(parse_ts("2024-05-01T15:30:00+05:30")) == "2024-05-01T10:00:00Z"
    assert to_iso(parse_ts("2024-05-01T10:00:00+0000")) == "2024-05-01T10:00:00Z"
    assert to_iso(parse_ts("2024-05-01")) == "2024-05-01T00:00:00Z"
    assert to_iso(parse_ts(1714557600)) == "2024-05-01T10:00:00Z"
    assert to_iso(parse_ts("1714557600000")) == "2024-05-01T10:00:00Z"
    assert parse_ts("not a time") is None and parse_ts(None) is None and parse_ts("") is None
    assert parse_ts("2024-05-01 10:00:00").tzinfo == timezone.utc


def test_severity():
    assert normalize_severity("warn") == "WARNING"
    assert normalize_severity("Fatal") == "CRITICAL"
    assert normalize_severity(None) == ""


def test_normalize_flat_and_alias_fields():
    r = normalize_record({"ts": 1714557600, "service": "etl", "level": "err", "msg": "boom"},
                         "logs/a.json#1", "logs")
    assert (r.timestamp, r.component, r.severity, r.message) == ("2024-05-01T10:00:00Z", "etl", "ERROR", "boom")
    assert r.source_ref == "logs/a.json#1"


def test_normalize_nested_gcp_style():
    raw = {"timestamp": "2024-05-01T10:00:00Z", "severity": "ERROR",
           "resource": {"labels": {"service_name": "bq-loader"}},
           "jsonPayload": {"message": "quota exceeded"}}
    r = normalize_record(raw, "x", "logs")
    assert r.component == "bq-loader" and r.message == "quota exceeded"


def test_fallback_message_and_default_component():
    r = normalize_record({"metric": "row_count", "value": "0"}, "m.csv:2", "metrics", "orders")
    assert "metric=row_count" in r.message and r.component == "orders" and r.timestamp == ""


def test_search_text_includes_raw():
    r = normalize_record({"message": "hi", "extra": "SecretToken42"}, "x", "logs")
    assert "secrettoken42" in r.search_text()


def test_edges_mapping_forms():
    assert edges_from_dependency_data({"b": {"upstream": ["a"], "downstream": ["c"]}}) == [("a", "b"), ("b", "c")]
    assert edges_from_dependency_data({"c": ["a", "b"]}) == [("a", "c"), ("b", "c")]
    assert edges_from_dependency_data({"b": {"depends_on": "a"}}) == [("a", "b")]


def test_edges_edge_list_forms():
    assert edges_from_dependency_data({"edges": [{"from": "a", "to": "b"}]}) == [("a", "b")]
    assert edges_from_dependency_data([{"source": "a", "target": "b"}, ["b", "c"], "c -> d"]) == \
        [("a", "b"), ("b", "c"), ("c", "d")]
    assert edges_from_dependency_data(
        {"nodes": [{"name": "x", "upstream": ["w"]}, {"id": "y", "feeds": ["z"]}]}) == [("w", "x"), ("y", "z")]


def test_edges_text_chain_and_mermaid():
    assert edges_from_text("a -> b -> c") == [("a", "b"), ("b", "c")]
    assert edges_from_text("A[Raw] --> B[Clean]\nB --> C;") == [("A", "B"), ("B", "C")]
