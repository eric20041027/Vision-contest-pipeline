"""Kaggle through its own CLI (spec 10.2). mlverify never sees a credential: the CLI reads its own
config, the subprocess inherits the environment unrecorded, and every byte it prints is
redacted before it can reach a ledger, a log or a VERDICT (spec 11).

``fileName``, ``status`` and ``submittedBy`` are redacted the moment they are parsed (spec
11.4): a file name made of 32+ token characters therefore comes back as ``<redacted>`` and
can never be matched by ``sync``'s file-and-time rule -- the staged artifact names mlverify itself
writes (``submission.csv``) are always short enough to survive redaction.

An upload the CLI's answer does not confirm is read back from the submissions list (VCP-037):
CLI 2.2.4 answers a code submission with the server's message alone -- no success phrase, no
ref -- so the answer alone never confirmed one. The same CLI exits 0 on a file upload that
failed before anything was submitted; its words for that are a FAIL here, not a WARN.

A CLI that exits non-zero is read back too (VCP-047): it can lose its answer after the platform
took the upload. Every read-back looks past the refs the ledger already holds, and every call
for the list gets ``LIST_TIMEOUT`` seconds -- the list is read while the ledger's lock is held.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mlverify.core.errors import MLverifyError, PlatformError, PlatformTimeout, ValidationFailed
from mlverify.core.hashing import sha256_text
from mlverify.core.proc import last_line, resolve_program, run_as, timed_runner
from mlverify.core.time import parse_stamp, stamp, utc_now
from mlverify.submit.ledger import check_platform_ref
from mlverify.submit.matching import leads
from mlverify.submit.platforms.base import (
    PlatformList,
    PlatformSubmission,
    Readback,
    Runner,
    UploadResult,
    default_runner,
    merge_warnings,
    redact,
)
from mlverify.submit.schema import PlatformProfile, Staged

log = logging.getLogger("mlverify")

SUCCESS = "successfully submitted"
# CLI 2.2.4 exits 0 when a file upload fails before anything was submitted, and says this.
UPLOAD_FAILED = "could not submit to competition"
# CLIs after 2.2.4 print the new submission's ref ahead of the server's message.
PRINTED_REF = re.compile(r"(?m)^\s*Submission ref:\s*([0-9]+)\s*$")
# What CLI 2.2.4 prints for a competition without submissions, whatever --format asked for.
NO_SUBMISSIONS = "No submissions found"
# CLI 2.2.4 prints ``Warning: Looks like you're using an outdated ...`` on stdout ahead of its
# answer once the server knows a newer CLI (RSNA, 2026-10).
WARNING_PREFIX = "Warning:"
# Seconds before each look at the list when the CLI's answer confirms nothing. The platform
# usually lists a submission by the time the CLI returns, so the first look is at once.
READBACK_DELAYS = (0.0, 2.0, 5.0, 10.0)
# How far the platform's clock may sit from ours. Tighter than sync's MATCH_WINDOW on purpose:
# an earlier upload of the same id, listed while this one is not yet, must not pass for it.
READBACK_SKEW = timedelta(minutes=2)
PAGE_SIZE = "200"
MAX_PAGES = 100
# Seconds one call for the submissions list may take (spec 2026-10-04 §6.3): such calls run
# while the ledger's lock is held. An upload itself has no limit -- a big file can take long.
LIST_TIMEOUT = 120.0
_EMPTY = {"", "none", "null", "nan"}


def _command(
    profile: PlatformProfile, runner: Runner | None, *, timeout: float | None = None
) -> tuple[list[str], Runner]:
    """The CLI and the runner to call it with; ``timeout`` bounds each call of the real CLI (an
    injected runner keeps its own time)."""
    if runner is None:
        exe = profile.kaggle_command[0]
        program = resolve_program(exe)
        if program is None:
            raise MLverifyError(
                f"kaggle_not_found: {exe!r} is not on PATH; set kaggle_command in submit.yaml",
                fields={"command": exe},
            )
        runner = run_as(program, default_runner if timeout is None else timed_runner(timeout))
    return list(profile.kaggle_command), runner


def _cli_error(proc: subprocess.CompletedProcess[str]) -> str:
    """The redacted last line a failed CLI printed: stderr first, else stdout."""
    return last_line((proc.stderr or "").strip() or (proc.stdout or ""))


def _failed(proc: subprocess.CompletedProcess[str]) -> PlatformError:
    return PlatformError(
        f"kaggle CLI failed (exit {proc.returncode}): {_cli_error(proc)}",
        fields={"exit_code": proc.returncode},
    )


def parse_score(value: Any, key: str) -> float | None:
    if value is None or str(value).strip().lower() in _EMPTY:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValidationFailed(
            f"platform_response: unparsable score {redact(str(value))!r}",
            fields={"key": key},
        ) from None


def parse_date(value: Any) -> str:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValidationFailed(
            f"platform_response: unparsable date {redact(str(value))!r}",
            fields={"key": "date"},
        ) from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return stamp(dt)


def is_errored(status: str, public: float | None, private: float | None) -> bool:
    """spec 2026-10-09 §3.1: the last ``.``-separated word of the status, lower-cased, is
    ``error``, or ``complete`` with neither score -- CLI 2.2.4 lists a code submission whose
    hidden rerun failed as ``SubmissionStatus.COMPLETE`` with empty scores and no error field.
    An entry with a score is never errored, whatever its status says."""
    if public is not None or private is not None:
        return False
    return status.rsplit(".", 1)[-1].lower() in ("error", "complete")


def _past_warnings(text: str) -> tuple[str, tuple[str, ...]]:
    """The CLI's answer past the ``Warning:`` lines (and blank lines) it printed first, and those
    lines: each redacted, logged, and returned for the command's VERDICT (spec 2026-10-30 §4.1).
    Nothing else is dropped, so an error the CLI printed is still not JSON."""
    lines = text.splitlines(keepends=True)
    start = 0
    warnings: list[str] = []
    while start < len(lines) and (
        not lines[start].strip() or lines[start].lstrip().startswith(WARNING_PREFIX)
    ):
        if lines[start].strip():
            warning = redact(lines[start].strip())
            log.warning("kaggle CLI: %s", warning)
            warnings.append(warning)
        start += 1
    return "".join(lines[start:]), tuple(warnings)


def parse_submissions(text: str) -> tuple[list[PlatformSubmission], str | None, tuple[str, ...]]:
    """One page of ``competitions submissions --format json``: a bare list, or an object holding
    the list plus a ``nextPageToken`` -- or the CLI's plain-text word that there are none --
    after any warning lines the CLI printed ahead of it, which come back (redacted) as the
    third item. A page that cannot be parsed raises with those lines in ``cli_warnings`` (spec
    2026-11-01 §4.1): they are a fact the command learned before the page failed."""
    text, warnings = _past_warnings(text)
    try:
        out, token = _page_entries(text)
    except MLverifyError as e:
        e.cli_warnings = merge_warnings(warnings, e.cli_warnings)
        raise
    return out, token, warnings


def _page_entries(text: str) -> tuple[list[PlatformSubmission], str | None]:
    """The entries and next-page token of one page, past its warning lines."""
    if text.strip() == NO_SUBMISSIONS:
        return [], None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValidationFailed(
            f"platform_response: not JSON ({redact(str(e))})", fields={"key": "json"}
        ) from None
    token: str | None = None
    if isinstance(data, dict):
        token = str(data["nextPageToken"]) if data.get("nextPageToken") else None
        lists = [v for v in data.values() if isinstance(v, list)]
        data = lists[0] if lists else []
    if not isinstance(data, list):
        raise ValidationFailed(
            "platform_response: expected a list of submissions", fields={"key": "json"}
        )
    out: list[PlatformSubmission] = []
    for item in data:
        for key in ("fileName", "date"):
            if not isinstance(item, dict) or key not in item:
                raise ValidationFailed(
                    f"platform_response: key {key!r} missing", fields={"key": key}
                )
        at = parse_date(item["date"])
        ref = item.get("ref")
        if ref in (None, ""):
            platform_ref = sha256_text(f"{item['fileName']}|{at}")[:16]
        else:
            if why := check_platform_ref(str(ref)):
                raise ValidationFailed(f"platform_response: ref {why}", fields={"key": "ref"})
            platform_ref = str(ref)
        public = parse_score(item.get("publicScore"), "publicScore")
        private = parse_score(item.get("privateScore"), "privateScore")
        status = redact(str(item.get("status") or ""))
        out.append(
            PlatformSubmission(
                platform_ref=platform_ref,
                file_name=redact(str(item["fileName"])),
                at=at,
                description=redact(str(item.get("description") or "")),
                public=public,
                private=private,
                status=status,
                submitted_by=redact(str(item["submittedBy"])) if item.get("submittedBy") else None,
                errored=is_errored(status, public, private),
            )
        )
    return out, token


class KagglePlatform:
    name = "kaggle"

    def upload(
        self,
        staged: Staged,
        artifact: Path | None,
        message: str,
        profile: PlatformProfile,
        runner: Runner | None,
        *,
        known_refs: frozenset[str] = frozenset(),
    ) -> UploadResult:
        """``known_refs``: the refs the ledger already holds; a read-back looks past them (spec
        2026-10-04 §6.1)."""
        base, run = _command(profile, runner)
        cmd = [*base, "competitions", "submit"]
        if staged.artifact.kind == "kernel":
            cmd += ["-k", str(staged.artifact.kernel), "-v", str(staged.artifact.version)]
            cmd += ["-f", str(staged.artifact.output)]
        else:
            cmd += ["-f", str(artifact)]
        cmd += ["-m", message, "-q", str(profile.competition)]
        started = utc_now()
        proc = run(cmd)
        if proc.returncode != 0:
            return self._after_failure(
                proc, staged.submission_id, started, profile, runner, known_refs
            )
        detail = last_line(proc.stdout)
        if UPLOAD_FAILED in proc.stdout.lower():
            raise PlatformError(
                f"upload_failed: the kaggle CLI exited 0 but submitted nothing: {detail}",
                fields={"exit_code": 0},
            )
        printed = PRINTED_REF.search(proc.stdout)
        if printed:
            return UploadResult(confirmed=True, platform_ref=printed.group(1), detail=detail)
        if SUCCESS in proc.stdout.lower():
            return UploadResult(confirmed=True, platform_ref=None, detail=detail)
        ref, outcome, seen = self._read_back(
            staged.submission_id, started, profile, runner, known_refs
        )
        return UploadResult(ref is not None, ref, detail, readback=outcome, cli_warnings=seen)

    def _after_failure(
        self,
        proc: subprocess.CompletedProcess[str],
        submission_id: str,
        started: datetime,
        profile: PlatformProfile,
        runner: Runner | None,
        known: frozenset[str],
    ) -> UploadResult:
        """spec 2026-10-04 §6: the CLI can lose its answer after the platform took the upload,
        so a non-zero exit is read back too -- the same window and matching, inside the same
        ledger transaction. A match is the upload (recorded; the command WARNs); anything else
        fails without a row: ``upload_failed:`` when nothing for the id was listed,
        ``upload_unconfirmed:`` when mlverify cannot tell."""
        head = f"kaggle CLI failed (exit {proc.returncode}): {_cli_error(proc)}"
        ref, outcome, seen = self._read_back(submission_id, started, profile, runner, known)
        if ref is not None:
            return UploadResult(
                True,
                ref,
                _cli_error(proc),
                readback=outcome,
                exit_code=proc.returncode,
                cli_warnings=seen,
            )
        fields = {"exit_code": proc.returncode, "readback": outcome}
        if outcome == "not_listed":
            raise PlatformError(
                f"upload_failed: {head}; for {sum(READBACK_DELAYS):g} s the platform listed no "
                f"submission whose description opens with {submission_id}, so it may be sent "
                "again: the next upload reads the list first and stops at already_uploaded: if "
                "it shows up late -- under --no-sync, look at the platform first",
                fields=fields,
                cli_warnings=seen,
            )
        raise PlatformError(
            f"upload_unconfirmed: {head}; read-back {outcome}: mlverify cannot tell whether the "
            "platform took this upload. Before sending it again, look on the platform for a "
            f"{submission_id} submission near {stamp(started)}; if one is there, "
            "`mlverify submit sync` records it",
            fields=fields,
            cli_warnings=seen,
        )

    def _read_back(
        self,
        submission_id: str,
        started: datetime,
        profile: PlatformProfile,
        runner: Runner | None,
        known: frozenset[str] = frozenset(),
    ) -> tuple[str | None, Readback, tuple[str, ...]]:
        """The ref of the submission this upload just made, how the looks went, and the warning
        lines the CLI printed in them (each once, those of the looks before one that broke
        included; spec 2026-10-30 §4.1). The outcome is ``matched`` (one listed entry opens with
        the id, is stamped between the moment the CLI started and the moment it returned, give
        or take ``READBACK_SKEW``, and is not a ref the ledger holds -- an earlier upload of the
        id, still listed, is looked past: spec 2026-10-04 §6.1), ``ambiguous`` (two),
        ``known_ref`` (only refs the ledger holds), ``not_listed``, ``failed`` or
        ``interrupted``. Nothing here raises: a look that breaks only ends the wait."""
        earliest, latest = started - READBACK_SKEW, utc_now() + READBACK_SKEW
        seen_known = False
        warnings: tuple[str, ...] = ()
        for delay in READBACK_DELAYS:
            try:
                time.sleep(delay)
                listed = self.list_submissions(profile, runner)
                warnings = merge_warnings(warnings, listed.warnings)
                refs = {
                    s.platform_ref
                    for s in listed.submissions
                    if leads(s.description, submission_id)
                    and earliest <= parse_stamp(s.at) <= latest
                }
            except KeyboardInterrupt:
                return None, "interrupted", warnings  # Ctrl+C stops the wait; the row is written
            except Exception as e:  # anything at all: the upload happened, its row must follow
                log.warning("kaggle read-back failed: %s", redact(f"{type(e).__name__}: {e}"))
                # a look that read some pages before it broke carries their warning lines
                warnings = merge_warnings(warnings, getattr(e, "cli_warnings", ()))
                return None, "failed", warnings
            fresh = refs - known
            seen_known = seen_known or len(fresh) < len(refs)
            if len(fresh) == 1:
                return next(iter(fresh)), "matched", warnings
            if fresh:
                return None, "ambiguous", warnings  # two uploads of this id: which is it?
        return None, "known_ref" if seen_known else "not_listed", warnings

    def list_submissions(self, profile: PlatformProfile, runner: Runner | None) -> PlatformList:
        """Every page of the list, with the warning lines the CLI printed ahead of the pages (each
        line once; spec 2026-10-30 §4.1); each call of the real CLI gets ``LIST_TIMEOUT`` seconds
        (spec 2026-10-04 §6.3), then ``PlatformTimeout``."""
        base, run = _command(profile, runner, timeout=LIST_TIMEOUT)
        cmd = [*base, "competitions", "submissions", "--format", "json", "--page-size", PAGE_SIZE]
        cmd.append(str(profile.competition))
        out: list[PlatformSubmission] = []
        warnings: tuple[str, ...] = ()
        token: str | None = None
        try:
            for _ in range(MAX_PAGES):
                try:
                    proc = run(cmd + (["--page-token", token] if token else []))
                except subprocess.TimeoutExpired:
                    raise PlatformTimeout(
                        "kaggle CLI timed out: no answer to `competitions submissions` within "
                        f"{LIST_TIMEOUT:g} s"
                    ) from None
                if proc.returncode != 0:
                    raise _failed(proc)
                page, token, page_warnings = parse_submissions(proc.stdout)
                out.extend(page)
                warnings = merge_warnings(warnings, page_warnings)
                if not token:
                    return PlatformList(out, warnings)
            raise PlatformError(f"kaggle CLI kept paging past {MAX_PAGES} pages")
        except MLverifyError as e:
            # The warning lines of the pages already read are facts the command learned; they
            # go with the failure instead of being lost with the half-read list. The count in
            # ``fields`` is the command's to write, once every page has been heard
            # (``with_cli_warnings``).
            e.cli_warnings = merge_warnings(warnings, e.cli_warnings)
            raise
