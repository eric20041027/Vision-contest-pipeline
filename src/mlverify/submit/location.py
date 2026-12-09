"""Where a test dataset's submissions ledger lives (spec 2026-09-28 §3.1), and the transaction a
write command runs in (§4.2). The submit commands, backup and provenance all ask this module;
none of them builds the ledger's path itself.

``configs`` (the default) keeps ``configs/datasets/<test>/submissions.jsonl`` in git, one per
checkout. ``shared`` keeps ``<data_root>/submit/<test>/submissions.jsonl`` beside the submission
directories, one for every checkout that uses the data root. Only ``mlverify submit ledger adopt``
creates the shared ledger (§4.1): until it has run, every command that asks for it is
``not_adopted:``. Either way a write command takes the ledger's lock and only then reads the
ledger."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mlverify.core.errors import ValidationFailed
from mlverify.core.lock import Holder, file_lock, lock_path
from mlverify.core.paths import DatasetPaths
from mlverify.submit.ledger import SubmissionLedger, ends_whole
from mlverify.submit.schema import PlatformProfile

LEDGER_NAME = "submissions.jsonl"
LOCK_PREFIX = "submissions"


def shared_ledger(paths: DatasetPaths) -> Path:
    """``<data_root>/submit/<test>/submissions.jsonl``."""
    return paths.submit_dir / LEDGER_NAME


def shared_ledgers(data_root: Path) -> list[Path]:
    """Every shared ledger under a data root: what provenance checkpoints besides the configs
    root's ledgers (spec §3.1)."""
    root = Path(data_root) / "submit"
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob(f"*/{LEDGER_NAME}") if p.is_file())


def check_shared_not_directory(shared: Path) -> None:
    """``invalid:`` when the shared ledger's path is a directory (``locate`` and ``adopt``)."""
    if shared.is_dir():
        raise ValidationFailed(
            f"invalid: the shared ledger path {shared} is a directory",
            fields={"ledger": "shared"},
        )


def locate(paths: DatasetPaths, profile: PlatformProfile) -> Path:
    """The ledger ``profile`` names. A ``shared`` ledger that is not a file yet is
    ``not_adopted:``, whatever this checkout's configs ledger holds (spec §4.1): a checkout
    cannot see its siblings' configs ledgers, so starting the shared ledger here would hide
    their history from the quota and the guards, and adopt -- one shot -- could never merge it
    afterwards."""
    if profile.ledger == "configs":
        return paths.configs_submissions_log
    shared = shared_ledger(paths)
    check_shared_not_directory(shared)
    if not shared.is_file():
        raise ValidationFailed(
            f"not_adopted: submit.yaml says ledger: shared, but the shared ledger {shared} does "
            f"not exist yet; run `mlverify submit ledger adopt --dataset {paths.name}` once: it "
            "merges this checkout's configs ledger and every --from ledger into it, or starts "
            "an empty one",
            fields={"ledger": "shared"},
        )
    return shared


def ledger_lock_file(paths: DatasetPaths, ledger: Path) -> Path:
    """``<data_root>/locks/submissions-<hash16>.lock`` for this ledger (spec §3.3)."""
    return lock_path(paths.data_root, LOCK_PREFIX, ledger)


@contextmanager
def ledger_lock(paths: DatasetPaths, ledger: Path, *, command: str) -> Iterator[Holder]:
    """The ledger's lock: ABORT ``locked:`` after the wait. ``adopt`` takes it without
    reading the ledger."""
    with file_lock(ledger_lock_file(paths, ledger), command=command, label=str(ledger)) as me:
        yield me


@contextmanager
def transaction(
    paths: DatasetPaths, profile: PlatformProfile, *, command: str
) -> Iterator[SubmissionLedger]:
    """A write command's whole body (spec §4.2): locate the ledger, take its lock, and only then
    read it, so every check sees what another process wrote a moment ago and nothing appended
    inside interleaves with another writer's rows."""
    ledger = locate(paths, profile)
    with ledger_lock(paths, ledger, command=command):
        if not ends_whole(ledger):
            lines = ledger.read_bytes().count(b"\n") + 1
            raise ValidationFailed(
                "bad ledger row: last line has no newline; a crashed writer or a hand edit left "
                "it unfinished, and appending would glue two rows into one line. Look at that "
                "row, then add the newline yourself (or remove the row); nothing was changed",
                location=f"{ledger.name}:{lines}",
            )
        yield SubmissionLedger(ledger)


def read_only(paths: DatasetPaths, profile: PlatformProfile) -> SubmissionLedger:
    """What ``status``, ``report`` and backup read: no lock, and a last line still being written
    is not a row yet (spec §4.2)."""
    return SubmissionLedger(locate(paths, profile), complete_only=True)
