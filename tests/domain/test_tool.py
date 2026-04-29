from __future__ import annotations

from universalcode.domain.tool import Tool, ToolCall


def test_tool_creation() -> None:
    t = Tool(
        name="read_file",
        description="Reads a file",
        parameters_json_schema={"path": {"type": "string"}},
    )
    assert t.name == "read_file"


def test_tool_call_roundtrip() -> None:
    tc = ToolCall(id="c1", name="run_command", args={"shell": "cmd", "command": "dir"})
    assert tc.args["shell"] == "cmd"
