"""Shared CLI plumbing: VERDICT-terminated command runner and common option types."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any

import typer

from mlverify.core.errors import MLverifyError, ValidationFailed
from mlverify.core.log import FieldValue, Status, Verdict, exit_code, setup_logging
from mlverify.core.paths import logs_dir, resolve_data_root
from mlverify.measure.judge import PREDICTION_REPLACED, replaced_field

CmdResult = tuple[Status, dict[str, FieldValue], Any, list[str]]

JsonOpt = Annotated[bool, typer.Option("--json", help="JSON result to stdout, VERDICT to stderr")]
DataRootOpt = Annotated[
    Path | None, typer.Option("--data-root", help="override MLVERIFY_DATA_ROOT")
]
ConfigsRootOpt = Annotated[
    Path | None, typer.Option("--configs-root", help="override MLVERIFY_CONFIGS_ROOT")
]
NameOpt = Annotated[str, typer.Option("--name", "--dataset", help="dataset name")]


def parse_opts(opts: list[str] | None, option: str = "--opt") -> dict[str, str]:
    out: dict[str, str] = {}
    for item in opts or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValidationFailed(f"{option} expects key=value, got {item!r}")
        out[key] = value
    return out


def parse_csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def render_table(table: dict[str, dict[str, int]], counts: dict[str, int]) -> str:
    subsets = list(table)
    labels = sorted({label for row in table.values() for label in row})
    header = ["label", *subsets]
    rows = [["(total)", *[str(counts.get(s, 0)) for s in subsets]]]
    rows += [[label, *[str(table[s].get(label, 0)) for s in subsets]] for label in labels]
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]

    def fmt(row: list[str]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))

    return "\n".join([fmt(header), *(fmt(r) for r in rows)])


def replaced_report(
    dataset: str, cells: Mapping[str, Sequence[str]]
) -> tuple[dict[str, FieldValue], list[str]]:
    """What a command that replaced predictions adds when claims had readings on them: the
    VERDICT field (the claim ids, comma-joined, under the word the judge will use) and one line
    per ``<run>/<subset>``. Both empty when ``cells`` is: nothing a claim rests on went away.

    Said at the replacement because that is when it can still be undone; the line sends the
    reader to `mlverify next`, which knows whether putting the file back is safe for every claim.
    """
    if not cells:
        return {}, []
    lines = [
        f"{PREDICTION_REPLACED}: {cell} held predictions that claim(s) {', '.join(found)} were "
        f"measured on; `mlverify eval judge` now judges them INVALID. Run `mlverify next --dataset "
        f"{dataset}` before measuring the new file: it says whether the measured one can be put "
        "back, and how."
        for cell, found in sorted(cells.items())
    ]
    return {PREDICTION_REPLACED: replaced_field(cells)}, lines


def _logger(data_root: Path | None) -> logging.Logger:
    try:
        return setup_logging(logs_dir(resolve_data_root(data_root)))
    except Exception:
        # No data root to log under (the command will fail on the same refusal and say so in
        # its VERDICT). A logger with no handler would print every record's traceback through
        # the logging module's last-resort handler, so it gets one that drops them.
        logger = logging.getLogger("mlverify")
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())
        return logger


def _error_fields(e: BaseException) -> dict[str, FieldValue]:
    """The machine-readable VERDICT fields a failure carries (``MLverifyError.fields``).

    Anything else -- including a third-party exception that happens to have a ``fields``
    attribute of some other shape -- contributes prose only: a VERDICT must still be printable
    when the command has already failed.
    """
    fields = getattr(e, "fields", None)
    return dict(fields) if isinstance(fields, dict) else {}


def run_command(
    cmd: str,
    json_mode: bool,
    data_root: Path | None,
    fn: Callable[[], CmdResult],
    *,
    context: dict[str, FieldValue] | None = None,
) -> None:
    """``context`` is the command's own identifying fields (``dataset=``, ``manifest=``, ...):
    merged under a success's own fields (which win) and after ``reason=`` on a failure, so a
    VERDICT the command never got to build itself still says what it was about."""
    logger = _logger(data_root)
    payload: Any = None
    human: list[str] = []
    try:
        status, fields, payload, human = fn()
        fields = {**(context or {}), **fields}
    except MLverifyError as e:
        # `reason` first: it is what a human reads. The error's own fields follow it.
        # An error class that claims anything but FAIL or ABORT must not end a command with exit 0.
        status = e.status if e.status in ("FAIL", "ABORT") else "ABORT"
        fields = {"reason": f"{type(e).__name__}: {e}", **(context or {}), **_error_fields(e)}
        logger.error("command failed", exc_info=True, extra={"mlverify": {"cmd": cmd}})
    except Exception as e:
        status = "ABORT"
        fields = {"reason": f"{type(e).__name__}: {e}", **(context or {}), **_error_fields(e)}
        logger.error("command aborted", exc_info=True, extra={"mlverify": {"cmd": cmd}})
    except KeyboardInterrupt:
        # 5-4: a BaseException, so the clause above never saw it -- Ctrl+C during a long hash or
        # upload ended the command with no VERDICT at all. Iron rule 2 holds for Ctrl+C too.
        status = "ABORT"
        fields = {"reason": "interrupted", **(context or {})}
        logger.error("command interrupted", exc_info=True, extra={"mlverify": {"cmd": cmd}})
    verdict = Verdict(cmd=cmd, status=status, fields=fields)
    logger.info(verdict.line(), extra={"mlverify": {"cmd": cmd, "status": status}})
    if json_mode:
        doc = {"cmd": cmd, "status": status, "fields": fields, "result": payload}
        try:
            typer.echo(json.dumps(doc, ensure_ascii=False, default=str))
        except UnicodeEncodeError:
            typer.echo(json.dumps(doc, ensure_ascii=True, default=str))  # same JSON, \u escapes
        for line in human:
            if line.startswith("VERDICT "):
                echo_line(line, err=True)
        echo_line(verdict.line(), err=True)
    else:
        for line in human:
            echo_line(line)
        echo_line(verdict.line())
    raise typer.Exit(code=exit_code(status))


def echo_line(line: str, *, err: bool = False) -> None:
    """``typer.echo`` that cannot cost a command its VERDICT. A piped Windows stdout encodes with
    the locale code page, so a name it has no character for (a simplified-Chinese run id on
    cp950) raised after the work was done; such a line is written with ASCII escapes instead.
    The encoder fails before anything is written, so the retry never duplicates output."""
    try:
        typer.echo(line, err=err)
    except UnicodeEncodeError:
        typer.echo(line.encode("ascii", errors="backslashreplace").decode("ascii"), err=err)
