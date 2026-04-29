from __future__ import annotations

from universalcode.application.security.confirm import is_dangerous

DEFAULT_PATTERNS = [
    r"\brm\s+-rf",
    r"Remove-Item.*-Recurse",
    r"\bformat\s+[A-Z]:",
    r"\bdel\s+/[FQS]",
    r"\bshutdown\b",
    r"\breg\s+delete\b",
    r"Set-ExecutionPolicy",
    r"Invoke-WebRequest.*\|.*Invoke-Expression",
    r"\biex\s",
    r"\bdiskpart\b",
    r"\bcipher\b.*\/w",
]


def test_matches_rm_rf() -> None:
    assert is_dangerous("rm -rf /tmp/foo", DEFAULT_PATTERNS) is True


def test_matches_remove_item_recurse_case_insensitive() -> None:
    assert (
        is_dangerous("REMOVE-ITEM C:\\foo -RECURSE -Force", DEFAULT_PATTERNS) is True
    )


def test_does_not_match_safe_command() -> None:
    assert is_dangerous("dir", DEFAULT_PATTERNS) is False
    assert is_dangerous("Get-ChildItem", DEFAULT_PATTERNS) is False


def test_empty_pattern_list_is_never_dangerous() -> None:
    assert is_dangerous("rm -rf /", []) is False


def test_invalid_regex_is_skipped() -> None:
    # An unclosed character class would raise re.error; the function must
    # silently skip it and continue checking the rest.
    patterns = ["[unclosed", r"\bdiskpart\b"]
    assert is_dangerous("diskpart now", patterns) is True
    assert is_dangerous("safe command", patterns) is False


def test_partial_match_is_enough() -> None:
    # is_dangerous uses re.search, not re.match — a pattern can hit anywhere.
    assert is_dangerous("echo hi; shutdown /s /t 0", DEFAULT_PATTERNS) is True
