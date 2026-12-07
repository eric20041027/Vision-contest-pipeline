"""Run directories: <data_root>/runs/<run_id>/{run.yaml, predictions/<subset>.jsonl, history}."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mlverify.core.atomic import append_whole_line
from mlverify.core.config import dump_yaml_model, load_yaml_model
from mlverify.core.errors import IntegrityError, PlanMismatchError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.legacy import FUSE_FRAMEWORKS
from mlverify.core.paths import run_path, validate_name
from mlverify.core.records import newer_format_message
from mlverify.core.time import stamp
from mlverify.data.schema import DatasetCard
from mlverify.measure.schema import RunCard

# The `source.framework` a run card carries when `mlverify fuse build` wrote it. Owned here, not by
# the fusion layer: the measurement layer must recognise a fused run without importing fusion.
FUSE_FRAMEWORK = "mlverify.fuse"
# The events `history.jsonl` holds; every writer since 0.2 (ingest, train run, fuse build)
# writes `replace`.
HISTORY_EVENTS = frozenset({"replace"})


def is_fused(card: RunCard) -> bool:
    """True for a run card `fuse build` wrote, under either the current or the pre-rename name."""
    return card.source.framework in FUSE_FRAMEWORKS


def is_recorded_fusion(data_root: Path, card: RunCard) -> bool:
    """A run ``fuse build`` actually built: the framework says so AND its fusion record exists.

    ``source.framework`` alone is free text a plain ``eval ingest --framework`` can set, so any
    rule that trusts fused-ness checks the record too, as provenance and the code grade do
    (lazy import: the fusion layer imports this module).
    """
    from mlverify.fuse.build import record_path

    return is_fused(card) and record_path(data_root, card.run_id).is_file()


def run_dir(data_root: Path, run_id: str) -> Path:
    return run_path(data_root, run_id)


def prediction_path(data_root: Path, run_id: str, subset: str) -> Path:
    validate_name(subset)
    return run_dir(data_root, run_id) / "predictions" / f"{subset}.jsonl"


def load_run(data_root: Path, run_id: str) -> RunCard:
    path = run_dir(data_root, run_id) / "run.yaml"
    if not path.is_file():
        raise ValidationFailed(f"not_found: run not found: {path}")
    card = load_yaml_model(path, RunCard)
    if card.run_id != run_id:
        raise ValidationFailed(f"run.yaml run_id {card.run_id!r} != {run_id!r}", location=str(path))
    return card


def save_run(data_root: Path, card: RunCard) -> Path:
    path = run_dir(data_root, card.run_id) / "run.yaml"
    dump_yaml_model(card, path)
    return path


def assert_run_matches(card: RunCard, dataset_card: DatasetCard) -> None:
    """A run must keep pointing at the dataset (by name and content) it was created on.

    Takes the card alone so a caller that never parsed the samples file (spec 6.1) can still
    make the check; one implementation for ingest, measure, fuse, stage and train run.
    """
    if card.dataset != dataset_card.name:
        raise PlanMismatchError(
            f"run {card.run_id!r} belongs to dataset {card.dataset!r}, not {dataset_card.name!r}"
        )
    if card.samples_hash != dataset_card.samples_hash:
        raise PlanMismatchError(
            f"run {card.run_id!r} was created on samples_hash {card.samples_hash[:12]}, "
            f"dataset now has {dataset_card.samples_hash[:12]}"
        )


def verify_prediction(data_root: Path, card: RunCard, subset: str) -> Path:
    """Path of the subset's prediction file after checking its recorded sha256."""
    entry = card.predictions.get(subset)
    if entry is None:
        raise ValidationFailed(f"run {card.run_id!r} has no predictions for subset {subset!r}")
    path = run_dir(data_root, card.run_id) / entry.path
    if not path.is_file():
        raise ValidationFailed(f"prediction file missing: {path}")
    actual = sha256_file(path)
    if actual != entry.sha256:
        raise IntegrityError(
            f"predictions {subset!r} sha256 {actual[:12]} != recorded {entry.sha256[:12]}",
            location=str(path),
        )
    return path


def append_history(data_root: Path, run_id: str, row: dict[str, Any]) -> None:
    path = run_dir(data_root, run_id) / "history.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    append_whole_line(path, json.dumps({**row, "ts": stamp()}, ensure_ascii=False) + "\n")


def replacements(data_root: Path, run_id: str) -> list[tuple[str, str, str]]:
    """Every ``(subset, ts, old_sha256)`` at which this run's predictions for a subset were
    replaced: the sha is the file that was there before the replacement.

    In file order. Only ``replace`` events that name a ``subset`` count: ``train run`` writes
    ``replace`` events for a ``field`` (the weights hash), which touch no prediction file. An
    event is listed even when the new bytes equal the old ones; deciding what changed is the
    caller's business. An event this mlverify does not write is ``newer_format:``: a later
    version may record something here that changes what a replacement means.
    """
    path = run_dir(data_root, run_id) / "history.jsonl"
    if not path.is_file():
        return []
    out: list[tuple[str, str, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise ValidationFailed(f"bad ledger row: {e}", location=f"{path.name}:1") from e
    for lineno, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValidationFailed(f"bad ledger row: {e}", location=f"{path.name}:{lineno}") from e
        if not isinstance(row, dict):
            raise ValidationFailed(
                f"bad ledger row: not a JSON object: {line[:80]!r}",
                location=f"{path.name}:{lineno}",
            )
        event = row.get("event")
        if event is None:  # every released writer names the event
            raise ValidationFailed("bad ledger row: no event", location=f"{path.name}:{lineno}")
        if event not in HISTORY_EVENTS:
            raise ValidationFailed(
                newer_format_message("history row", [f"event {event!r}"]),
                location=f"{path.name}:{lineno}",
            )
        if "subset" not in row:
            continue
        # append_history always stamps the row and both writers record the old sha; without
        # either, the replacement cannot be placed against a claim or a reading, and guessing
        # would hide it.
        for key in ("ts", "old_sha256"):
            if not isinstance(row.get(key), str):
                raise ValidationFailed(
                    f"bad ledger row: replace event has no {key}",
                    location=f"{path.name}:{lineno}",
                )
        out.append((str(row["subset"]), row["ts"], row["old_sha256"]))
    return out
