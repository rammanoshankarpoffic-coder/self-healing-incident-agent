import pytest

from src.tools.loaders import get_loader, load_csv, load_document, load_json, load_jsonl, \
    load_text_log, load_yaml, parse_log_header, register_loader


def test_json_list_wrapper_and_single(tmp_path):
    (tmp_path / "a.json").write_text('{"alerts": [{"id": 1}, {"id": 2}], "x": 1}')
    (tmp_path / "b.json").write_text('{"id": 9, "timeline": [{"t": 1}]}')
    assert [p["id"] for _, p in load_json(tmp_path / "a.json")] == [1, 2]
    assert list(load_json(tmp_path / "b.json"))[0][1]["id"] == 9      # past-incident style kept whole


def test_json_file_that_is_jsonl(tmp_path):
    (tmp_path / "a.json").write_text('{"a": 1}\n{"a": 2}\n')
    assert [p["a"] for _, p in load_json(tmp_path / "a.json")] == [1, 2]


def test_jsonl_keeps_bad_lines(tmp_path):
    (tmp_path / "a.jsonl").write_text('{"a": 1}\n\nnot json\n')
    out = list(load_jsonl(tmp_path / "a.jsonl"))
    assert out == [(":1", {"a": 1}), (":3", "not json")]


def test_csv_semicolon_and_line_refs(tmp_path):
    (tmp_path / "a.csv").write_text("ts;metric;value\n2024-05-01T10:00:00Z;rows;0\n")
    (loc, row), = list(load_csv(tmp_path / "a.csv"))
    assert loc == ":2" and row["metric"] == "rows" and row["value"] == "0"


def test_yaml(tmp_path):
    pytest.importorskip("yaml")
    (tmp_path / "a.yaml").write_text("events:\n  - id: 1\n  - id: 2\n")
    assert [p["id"] for _, p in load_yaml(tmp_path / "a.yaml")] == [1, 2]


def test_log_header_parsing():
    h = parse_log_header("2024-05-01 10:00:00,123 ERROR [orders-etl] load failed: boom")
    assert h == {"timestamp": "2024-05-01 10:00:00,123", "severity": "ERROR",
                 "component": "orders-etl", "message": "load failed: boom"}
    h = parse_log_header("2024-05-01T10:00:00Z [airflow.task] WARNING - retrying")
    assert (h["severity"], h["component"], h["message"]) == ("WARNING", "airflow.task", "retrying")
    h = parse_log_header("2024-05-01T10:00:00Z INFO etl_job: started")
    assert (h["component"], h["message"]) == ("etl_job", "started")
    h = parse_log_header("2024-05-01T10:00:00Z ERROR Timeout: waiting for lock")
    assert h["component"] == "" and h["message"].startswith("Timeout")   # no false component
    assert parse_log_header("Traceback (most recent call last):") is None


def test_text_log_continuation_and_json_lines(tmp_path):
    p = tmp_path / "x.log"
    p.write_text(
        "2024-05-01T10:00:00Z INFO [a] start\n"
        "2024-05-01T10:00:01Z ERROR [a] failed\n"
        "Traceback (most recent call last):\n"
        '  File "x.py", line 3\n'
        "ValueError: bad\n"
        '{"timestamp": "2024-05-01T10:00:02Z", "message": "json line"}\n')
    out = list(load_text_log(p))
    assert [loc for loc, _ in out] == [":1", ":2-5", ":6"]
    assert "ValueError: bad" in out[1][1]["message"]
    assert out[2][1]["message"] == "json line"


def test_text_log_without_timestamps_is_line_per_record(tmp_path):
    p = tmp_path / "x.log"
    p.write_text("first\nsecond\n")
    assert len(list(load_text_log(p))) == 2


def test_document_loader_and_category_routing(tmp_path):
    p = tmp_path / "pm.md"
    p.write_text("# Outage in loader\nDate: 2024-03-02\nroot cause: quota\n")
    (_, doc), = list(load_document(p))
    assert doc["title"] == "Outage in loader" and doc["date"] == "2024-03-02"
    assert get_loader(p, "past_incidents") is load_document
    assert get_loader(tmp_path / "x.txt", "logs") is load_text_log
    assert get_loader(tmp_path / "x.bin", "alerts") is None
    assert get_loader(tmp_path / "x.bin", "logs") is load_text_log


def test_register_custom_loader(tmp_path):
    @register_loader(".zzz")
    def _l(path):
        yield "#1", {"message": "custom"}
    assert list(get_loader(tmp_path / "a.zzz", "alerts")(tmp_path / "a.zzz"))[0][1]["message"] == "custom"
