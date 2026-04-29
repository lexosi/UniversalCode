from __future__ import annotations

import json
import logging
import logging.handlers
import os
from datetime import datetime, timezone
from pathlib import Path


class _JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[1] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> None:
    base = os.environ.get("APPDATA", "")
    log_dir = Path(base) / "UniversalCode" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "universalcode.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
    )
    file_handler.setFormatter(_JSONFormatter())

    root = logging.getLogger()
    root.addHandler(file_handler)

    level = logging.DEBUG if os.environ.get("UNIVERSALCODE_LOG_LEVEL") == "DEBUG" else logging.INFO
    root.setLevel(level)

    # silence noisy third-party loggers
    logging.getLogger("asyncio").setLevel(logging.WARNING)
