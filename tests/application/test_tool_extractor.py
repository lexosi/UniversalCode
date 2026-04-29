from __future__ import annotations

from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import Done, ToolCallDelta, ToolCallEnd, ToolCallStart


def test_extract_single_tool_call() -> None:
    events = [
        ToolCallStart(id="1", name="read_file"),
        ToolCallDelta(id="1", args_json_chunk='{"path": "hello.txt"}'),
        Done(),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    assert tcs[0].id == "1"
    assert tcs[0].name == "read_file"
    assert tcs[0].args == {"path": "hello.txt"}


def test_extract_multiple_tool_calls() -> None:
    events = [
        ToolCallStart(id="a", name="propose_diff"),
        ToolCallDelta(id="a", args_json_chunk='{"path":"f","unified_diff":"...diff..."}'),
        ToolCallEnd(id="a"),
        ToolCallStart(id="b", name="read_file"),
        ToolCallDelta(id="b", args_json_chunk='{"path":"data.txt"}'),
        ToolCallEnd(id="b"),
        Done(),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 2
    # order is preserved (first tool call added first)
    assert tcs[0].name == "propose_diff"
    assert tcs[1].name == "read_file"


def test_ignore_incomplete_tool_call() -> None:
    events = [
        ToolCallStart(id="x", name="read_file"),
        ToolCallDelta(id="x", args_json_chunk='{"path":"incomplete"}'),
        # missing ToolCallEnd is ok; extraction still works
        Done(),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    assert tcs[0].args == {"path": "incomplete"}
