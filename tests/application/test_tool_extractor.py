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


def test_tool_call_without_args_not_dropped() -> None:
    # B1 regression: an argument-less tool call (empty assembled args string)
    # must yield args == {}, not be dropped by json.loads('') -> JSONDecodeError.
    events = [
        ToolCallStart(id="call_1", name="get_time"),
        ToolCallDelta(id="call_1", args_json_chunk=""),
        ToolCallEnd(id="call_1"),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    assert tcs[0].id == "call_1"
    assert tcs[0].name == "get_time"
    assert tcs[0].args == {}


def test_tool_call_with_whitespace_only_args_not_dropped() -> None:
    # B1 regression: whitespace-only assembled args must normalise to {}.
    events = [
        ToolCallStart(id="call_1", name="get_time"),
        ToolCallDelta(id="call_1", args_json_chunk="   "),
        ToolCallEnd(id="call_1"),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    assert tcs[0].id == "call_1"
    assert tcs[0].name == "get_time"
    assert tcs[0].args == {}


def test_malformed_json_args_still_dropped() -> None:
    # Contrast: genuinely malformed JSON is still dropped. The B1 fix only
    # covers the empty/whitespace case, it must NOT swallow invalid JSON.
    events = [
        ToolCallStart(id="call_1", name="get_time"),
        ToolCallDelta(id="call_1", args_json_chunk="{bad"),
        ToolCallEnd(id="call_1"),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 0


def test_valid_chunked_args_still_parsed() -> None:
    # No-regression of the normal path: multi-chunk valid JSON is reassembled
    # and parsed correctly.
    events = [
        ToolCallStart(id="call_1", name="add"),
        ToolCallDelta(id="call_1", args_json_chunk='{"x":'),
        ToolCallDelta(id="call_1", args_json_chunk="1}"),
        ToolCallEnd(id="call_1"),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    assert tcs[0].id == "call_1"
    assert tcs[0].name == "add"
    assert tcs[0].args == {"x": 1}
