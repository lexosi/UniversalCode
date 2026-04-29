from __future__ import annotations

import sys


def main(*, skeleton: bool = False) -> None:
    """Entry point for 'python -m universalcode'.

    When `skeleton` is True, prints `ok` for phase‑1 compatibility
    tests. Otherwise launches the full Textual TUI.
    """
    if skeleton or "--skeleton" in sys.argv:
        print("ok")
    else:
        from universalcode.tui.app import run_app
        run_app()


if __name__ == "__main__":
    main()
