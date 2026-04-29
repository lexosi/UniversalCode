"""Use case: format a captured terminal command + output as a chat-input block.

Pure formatting — no IO, no framework imports. Implements spec §5.6 mode A:
when the user presses Ctrl+Shift+L while a terminal pane has focus, the most
recent ``CommandCapture`` is rendered as a multi-line block and inserted into
the chat input::

    [Captured from <Shell>]
    $ <command>
    <output>

If the captured output is empty, the trailing ``<output>`` line is omitted.
The shell label is title-cased (``PowerShell``, ``CMD``) regardless of the
lower-case domain key.
"""

from __future__ import annotations

from universalcode.domain.terminal import CommandCapture

_SHELL_LABELS: dict[str, str] = {
    "powershell": "PowerShell",
    "cmd": "CMD",
}


class BridgeToChatUseCase:
    """Format a CommandCapture as a chat-input block."""

    def execute(self, capture: CommandCapture) -> str:
        label = _SHELL_LABELS.get(capture.shell, capture.shell)
        lines = [
            f"[Captured from {label}]",
            f"$ {capture.command}",
        ]
        if capture.output:
            lines.append(capture.output)
        return "\n".join(lines)
