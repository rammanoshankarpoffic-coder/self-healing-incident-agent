from src.outputs.usage import UsageTracker, declaration_markdown


def test_usage_totals_and_models():
    u = UsageTracker(seed=1).start()
    u.record_model_call("m-a", "1", 100, 10)
    u.record_model_call("m-a", "1", 50, 5)
    u.record_model_call("m-b", "2", 7, 3)
    u.record_tool_call("read_log")
    u.record_tool_call("read_log")
    u.record_tool_call("git_log")
    u.add_external_service("Some API")
    u.add_external_service("Some API")
    d = u.stop_and_declare()
    assert d.input_tokens == 157 and d.output_tokens == 18
    assert d.tool_calls == 3
    assert len(d.models) == 2 and d.models[0]["calls"] == "2"
    assert d.external_services == ["Some API"] and d.seed == 1
    assert d.wall_clock_seconds >= 0


def test_markdown_declaration():
    u = UsageTracker()
    u.record_model_call("m-a", "1", 1, 1)
    md = declaration_markdown(u.declaration())
    assert "Usage declaration" in md and "m-a" in md and "none declared" in md
