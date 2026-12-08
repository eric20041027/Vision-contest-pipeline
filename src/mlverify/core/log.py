"""Machine-readable VERDICT lines and JSON-lines logging."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from mlverify.core.atomic import append_whole_line
from mlverify.core.time import stamp

Status = Literal["OK", "WARN", "FAIL", "ABORT"]
STATUS_ORDER: dict[str, int] = {"OK": 0, "WARN": 1, "FAIL": 2, "ABORT": 3}
EXIT_CODES: dict[str, int] = {"OK": 0, "WARN": 0, "FAIL": 1, "ABORT": 2}
FieldValue = str | int | float | bool
_BARE = re.compile(r'[^\s"=]+')


def format_value(v: FieldValue) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v)
    s = str(v)
    return s if _BARE.fullmatch(s) else json.dumps(s, ensure_ascii=False)


class Verdict(BaseModel):
    cmd: str
    status: Status
    fields: dict[str, FieldValue] = Field(default_factory=dict)

    def line(self) -> str:
        parts = [f"VERDICT cmd={self.cmd}", f"status={self.status}"]
        parts += [f"{k}={format_value(v)}" for k, v in self.fields.items()]
        return " ".join(parts)


def worst(*statuses: str) -> Status:
    if not statuses:
        return "OK"
    return max(statuses, key=lambda s: STATUS_ORDER[s])  # type: ignore[return-value]


def exit_code(status: str) -> int:
    return EXIT_CODES[status]


class JsonLinesFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": stamp(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        extra = getattr(record, "mlverify", None)
        if isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, ensure_ascii=False, default=str)


class WholeLineFileHandler(logging.Handler):
    """Appends each record to ``path`` as one whole line, through ``append_whole_line``.

    ``logging.FileHandler`` keeps the file open, writes through a buffer and, when a write
    fails, hands the error to ``handleError`` -- which swallows it and leaves whatever part of
    the line reached the disk. The next record then joins onto that half line, and the daily
    log (``backup verify`` role ``logs``) is reported as ``bad_stamps:`` for ever. Here a record
    that does not fit leaves the file as it was and goes to ``handleError``: logging never
    raises into a command. The file is opened and closed once per record (log volume is small),
    so nothing is held open between records either.

    Like ``FileHandler`` the file is created when the handler is built, so a command that logs
    nothing still leaves the (empty) day file for ``backup manifest`` to list; an existing file
    is not touched (an empty append opens it without bumping its mtime). Lines end in a bare
    ``\\n`` on every platform, as in every other mlverify jsonl. As in the stdlib handlers, a
    ``RecursionError`` is not swallowed.
    """

    def __init__(self, path: Path, level: int = logging.NOTSET) -> None:
        super().__init__(level)
        self.path = path
        append_whole_line(path, "")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            append_whole_line(self.path, self.format(record) + "\n")
        except RecursionError:
            raise
        except Exception:
            self.handleError(record)


def setup_logging(log_dir: Path, *, level: int = logging.INFO) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("mlverify")
    logger.setLevel(level)
    logger.propagate = False
    for handler in list(logger.handlers):
        if isinstance(handler, WholeLineFileHandler):
            logger.removeHandler(handler)
            handler.close()
    path = log_dir / f"mlverify-{stamp()[:10]}.jsonl"
    fh = WholeLineFileHandler(path)
    fh.setFormatter(JsonLinesFormatter())
    logger.addHandler(fh)
    return logger
