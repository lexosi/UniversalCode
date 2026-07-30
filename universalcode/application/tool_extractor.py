from __future__ import annotations

import json
from typing import Any

from universalcode.domain.chat import StreamEvent, ToolCallDelta, ToolCallStart
from universalcode.domain.tool import ToolCall


def extract_tool_calls(events: list[StreamEvent]) -> list[ToolCall]:
    """Return parsed tool calls from a list of stream events."""
    tool_groups: dict[str, dict[str, Any]] = {}
    for ev in events:
        if isinstance(ev, ToolCallStart):
            tool_groups[ev.id] = {"name": ev.name, "args_parts": []}
        elif isinstance(ev, ToolCallDelta):
            if ev.id in tool_groups:
                tool_groups[ev.id]["args_parts"].append(ev.args_json_chunk)
    result: list[ToolCall] = []
    for tc_id, info in tool_groups.items():
        joined = "".join(info["args_parts"]).strip()
        if not joined:
            args: dict[str, Any] = {}
        else:
            try:
                args = json.loads(joined)
            except json.JSONDecodeError:
                continue
        result.append(ToolCall(id=tc_id, name=info["name"], args=args))
    return result
