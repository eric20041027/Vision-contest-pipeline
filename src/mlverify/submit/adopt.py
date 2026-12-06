"""``mlverify submit ledger adopt`` (spec 2026-09-28 §4.1): the shared ledger's first content,
merged once from checkouts' configs ledgers inside the shared ledger's lock -- and the only way the
shared ledger comes to exist, empty when there is no history. The sources are left as they are;
mlverify stops reading them once ``ledger: shared`` is set, and whether git keeps them is a person's
call."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from mlverify.core.atomic import write_once_text
from mlverify.core.errors import ValidationFailed
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import parse_stamp
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.location import check_shared_not_directory, ledger_lock, shared_ledger
from mlverify.submit.profile import load_profile
from mlverify.submit.schema import LedgerRow
from mlverify.submit.stage import load_staged, stage_json


@dataclass(frozen=True)
class AdoptResult:
    path: Path
    rows: int
    sources: int
    duplicates: int


def merge_ledgers(sources: list[list[LedgerRow]]) -> tuple[list[LedgerRow], int]:
    """Every source's rows; a row identical in every field is kept once (checkouts share the
    history git gave them). Rows are concatenated in source order -- this checkout's configs
    ledger first, then ``--from`` order -- then stably sorted by ``ts``: two rows with equal
    ``ts`` therefore keep source order first, and the order within a source second. Two
    different ``staged`` rows of one id are ``ledger_conflict:``. Returns ``(rows, duplicates
    dropped)``."""
    seen: set[str] = set()
    merged: list[LedgerRow] = []
    for rows in sources:
        for row in rows:
            key = row.model_dump_json(exclude_none=True)
            if key not in seen:
                seen.add(key)
                merged.append(row)
    duplicates = sum(len(rows) for rows in sources) - len(merged)
    staged: dict[str, int] = {}
    for row in merged:
        if row.event == "staged" and row.submission_id:
            staged[row.submission_id] = staged.get(row.submission_id, 0) + 1
    conflicts = sorted(sid for sid, n in staged.items() if n > 1)
    if conflicts:
        raise ValidationFailed(
            f"ledger_conflict: {len(conflicts)} id(s) staged differently in the sources: "
            f"{', '.join(conflicts)}; nothing was written"
        )
    return sorted(merged, key=lambda r: parse_stamp(r.ts)), duplicates


def _source(path: Path) -> list[LedgerRow]:
    """A ledger file that parses whole: a torn row fails here too (``bad ledger row``)."""
    if not path.is_file():
        raise ValidationFailed(f"not_found: ledger source {path}")
    return SubmissionLedger(path).rows


def _check_staged_here(paths: DatasetPaths, source: Path, rows: list[LedgerRow]) -> None:
    """A ``--from`` ledger may only stage ids that are staged submissions of this dataset: adopt
    runs once, so another contest's ledger merged by mistake could never be taken out."""
    for row in rows:
        sid = row.submission_id
        if row.event != "staged" or not sid:
            continue
        here = stage_json(paths, sid).is_file() and load_staged(paths, sid).dataset == paths.name
        if not here:
            raise ValidationFailed(
                f"invalid: ledger source {source} stages {sid!r}, which is not a staged "
                f"submission of {paths.name!r}",
                fields={"id": sid},
            )


def _file_key(path: Path) -> str:
    """One key per file however its path is spelled -- the key its lock is named by."""
    return os.path.normcase(str(Path(path).resolve()))


def _source_paths(paths: DatasetPaths, froms: list[Path], target: Path) -> list[Path]:
    """This checkout's configs ledger when it is a file, then each ``--from`` in the order given,
    each file once. Always this checkout's own: leaving it out would lose its history for good,
    and content dedup makes naming it again harmless. A source that is the shared ledger itself
    is ``invalid:`` before any lock is taken -- adopt holds that lock, so asking for it again
    could only fail."""
    candidates = [paths.configs_submissions_log] if paths.configs_submissions_log.is_file() else []
    candidates += [Path(p) for p in froms]
    target_key = _file_key(target)
    seen: set[str] = set()
    out: list[Path] = []
    for p in candidates:
        key = _file_key(p)
        if key == target_key:
            raise ValidationFailed(f"invalid: --from {p} is the shared ledger itself")
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def adopt(
    dataset: str,
    *,
    sources: list[Path] | None = None,
    data_root: Path | None = None,
    configs_root: Path | None = None,
) -> AdoptResult:
    """Every check before the one write: ``not_shared:``, a source that is the target itself
    (``invalid:``), ``exists:``, sources that parse, no ``ledger_conflict:``; then ``.tmp`` and
    one rename (``write_once_text``) -- an empty file when no source has a row, or there is no
    source at all. The merged ``ts`` never runs backwards, so ``backup verify`` has nothing to
    say about it.

    Each source is read under its own lock too -- ``lock_path(data_root, "submissions", p)``,
    the very file a sibling checkout's own transaction on that source computes (the hash is of
    the source's own resolved path, and the lock lives under the shared data root, so it does
    not matter which checkout takes it): without that lock, a sibling still writing its
    ``configs`` ledger could hand adopt a torn row or a snapshot silently missing one, and adopt
    only gets one shot -- a retry is ``exists:``. One source is locked, read and released before
    the next, never two at once; a deadlock is therefore impossible because every multi-lock
    holder here takes the target lock first."""
    paths = DatasetPaths.resolve(dataset, data_root=data_root, configs_root=configs_root)
    profile, _ = load_profile(paths)
    if profile.ledger != "shared":
        raise ValidationFailed(
            f"not_shared: submit.yaml says ledger: {profile.ledger}; adopt makes the shared "
            "ledger, so set ledger: shared first",
            fields={"ledger": profile.ledger},
        )
    target = shared_ledger(paths)
    froms = _source_paths(paths, list(sources or []), target)
    own_key = _file_key(paths.configs_submissions_log)
    with ledger_lock(paths, target, command="submit.ledger.adopt"):
        check_shared_not_directory(target)
        if target.exists():
            raise ValidationFailed(
                f"exists: {target}; the shared ledger is adopted once", location=str(target)
            )
        parsed: list[list[LedgerRow]] = []
        for p in froms:
            # Lock order: the target above, then one source at a time -- never two locks held
            # at once, so this can never deadlock against another command's own transaction.
            with ledger_lock(paths, p, command="submit.ledger.adopt"):
                rows_of_p = _source(p)
            if _file_key(p) != own_key:
                _check_staged_here(paths, p, rows_of_p)
            parsed.append(rows_of_p)
        rows, duplicates = merge_ledgers(parsed)
        write_once_text(target, "".join(r.model_dump_json(exclude_none=True) + "\n" for r in rows))
    return AdoptResult(target, len(rows), len(froms), duplicates)
