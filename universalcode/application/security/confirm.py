"""Security gate for AI-initiated shell commands.

Pure regex check: does the command match any user-configured dangerous pattern?
Patterns are compiled per-call (the list is short, so compile cost is negligible
and we avoid the headache of caching invalidation when config is edited at runtime).

Invalid regex strings in the user's config are silently skipped here; the caller
is responsible for logging them. This module is in the application layer and
must remain free of framework imports and side effects.
"""

from __future__ import annotations

import re
from collections.abc import Sequence


def is_dangerous(command: str, patterns: Sequence[str]) -> bool:
    """Return True if `command` matches any of `patterns` (case-insensitive)."""
    for pattern in patterns:
        try:
            if re.search(pattern, command, re.IGNORECASE):
                return True
        except re.error:
            continue
    return False
