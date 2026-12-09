"""Telling a record a newer mlverify wrote from a damaged one.

Rows and documents carry no per-row format version. The reader's rule is frozen instead: a
field this mlverify does not know, an event it does not know, or a ``schema_version`` higher
than the one it supports means a newer mlverify wrote the record, and the failure says
``newer_format:``. Every other unreadable record keeps the message it had.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from mlverify import __version__

NEWER_FORMAT = "newer_format"
SUPPORTED_SCHEMA = 1


def supported_schema(value: int) -> int:
    """The ``field_validator("schema_version")`` every versioned model shares."""
    if value != SUPPORTED_SCHEMA:
        raise ValueError(f"schema_version {value} is not {SUPPORTED_SCHEMA}")
    return value


def _unknown(error: dict) -> str | None:
    """What a single pydantic error names as unknown to this mlverify, or None."""
    loc = error.get("loc") or ()
    last = loc[-1] if loc else None
    value = error.get("input")
    if error.get("type") == "extra_forbidden":
        return ".".join(str(part) for part in loc)
    if (
        last == "schema_version"
        and isinstance(value, int)
        and not isinstance(value, bool)
        and value > SUPPORTED_SCHEMA
    ):
        return f"schema_version {value}"
    if last == "event" and error.get("type") in ("literal_error", "union_tag_invalid"):
        return f"event {value!r}"
    return None


def newer_format_message(what: str, unknown: Sequence[str], others: int = 0) -> str:
    """The ``newer_format:`` sentence: ``what`` has ``unknown`` (``"event 'x'"``,
    ``"schema_version 2"``, a field name) that this mlverify does not know. For readers that
    parse a record without a pydantic model; ``newer_format`` builds the same sentence."""
    msg = (
        f"{NEWER_FORMAT}: {what} has {', '.join(unknown)} that mlverify {__version__} does not "
        "know; a newer mlverify wrote it (upgrade this one), or it was edited by hand"
    )
    if others:
        msg += f" ({others} other problem(s))"
    return msg


def newer_format(error: ValidationError, what: str) -> str | None:
    """A ``newer_format:`` message when ``error`` is about something this mlverify does not
    know, else None (the caller keeps its own message)."""
    found = [_unknown(e) for e in error.errors()]
    known = [name for name in found if name is not None]
    if not known:
        return None
    return newer_format_message(what, known, len(found) - len(known))
