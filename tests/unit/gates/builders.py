"""Minimal records on disk for the `vcp next` tests (Tasks 1 to 5 share these).

Everything is written directly, not through the commands that normally write it, so a test can
hold a state the real command would refuse (a claim on an unknown metric, a half-written card).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from helpers import cls_samples, make_card
from vcp.backup.schema import BackupRow
from vcp.core.config import dump_yaml_model
from vcp.core.hashing import sha256_file
from vcp.core.paths import DatasetPaths
from vcp.data.dataset import Dataset
from vcp.data.split import build_plan, parse_subsets, save_plan
from vcp.gates.inputs import GateInputs, load_inputs
from vcp.measure.ledger import JUDGEMENTS_LEDGER, READINGS_LEDGER
from vcp.measure.metrics import params_key
from vcp.measure.runs import save_run
from vcp.measure.schema import (
    Judgement,
    PreRegistration,
    Reading,
    RunCard,
    RunSource,
)
from vcp.submit.schema import LedgerRow, PlatformProfile

TS = "2026-11-01T00:00:00.000Z"
LATER = "2026-11-02T00:00:00.000Z"
SUBSETS = "train:train:0.7,valA:eval:0.1,valB:eval:0.1,holdout:sealed:0.1"


def paths_of(roots, name: str) -> DatasetPaths:
    """DatasetPaths for ``name`` under the test's roots."""
    return DatasetPaths.resolve(name, data_root=roots.data, configs_root=roots.configs)


def _append(path: Path, line: str) -> None:
    """Append one jsonl line, LF only, creating the directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")


def write_dataset(roots, name: str = "demo") -> DatasetPaths:
    """A cls dataset card plus plan ``fixed-v1`` (train / valA / valB eval / holdout sealed)."""
    paths = paths_of(roots, name)
    ds = Dataset.from_parts(
        make_card("cls", name=name, image_root=f"raw/{name}"), cls_samples(40, seed=1)
    )
    ds.save(paths)
    add_plan(paths, "fixed-v1")
    return paths


def add_plan(paths: DatasetPaths, plan_id: str) -> None:
    """Another split plan on an already written dataset."""
    ds = Dataset.load(paths.name, data_root=paths.data_root, configs_root=paths.configs_root)
    save_plan(build_plan(ds, plan_id=plan_id, subsets=parse_subsets(SUBSETS), seed=0), paths)


def write_run(
    roots,
    run_id: str,
    *,
    dataset: str = "demo",
    plan_id: str = "fixed-v1",
    created_at: str = TS,
) -> RunCard:
    """A run card with no predictions under ``<data>/runs/<run_id>/run.yaml``."""
    card = RunCard(
        run_id=run_id,
        dataset=dataset,
        samples_hash="0" * 64,
        plan_id=plan_id,
        trained_on=["train"],
        source=RunSource(),
        created_at=created_at,
    )
    save_run(roots.data, card)
    return card


def write_reading(
    paths: DatasetPaths,
    run_id: str,
    subset: str,
    *,
    metric: str = "accuracy",
    ts: str = TS,
    plan_id: str = "fixed-v1",
    value: float = 0.5,
    params: dict[str, str] | None = None,
) -> Reading:
    """One reading appended to the dataset's readings ledger."""
    reading = Reading(
        reading_id=f"{run_id}-{plan_id}-{subset}-{metric}-{params_key(params or {})}",
        ts=ts,
        run_id=run_id,
        dataset=paths.name,
        samples_hash="0" * 64,
        plan_id=plan_id,
        subset=subset,
        metric=metric,
        metric_version="1",
        params=params or {},
        value=value,
        per_class=None,
        n_samples=10,
        prediction_sha="a" * 64,
    )
    _append(paths.measure_dir / READINGS_LEDGER, reading.model_dump_json())
    return reading


def write_prereg(
    paths: DatasetPaths,
    prereg_id: str,
    *,
    baseline: str,
    candidate: str,
    metric: str = "accuracy",
    subsets: tuple[str, ...] = ("valA", "valB"),
) -> PreRegistration:
    """A claim yaml plus its log line (so it counts as registered), without any metric check."""
    pr = PreRegistration(
        prereg_id=prereg_id,
        claim="c",
        component="x",
        component_class="model",
        baseline_run=baseline,
        candidate_run=candidate,
        metric=metric,
        subsets=list(subsets),
        created_at=TS,
    )
    path = paths.prereg_dir / f"{prereg_id}.yaml"
    dump_yaml_model(pr, path)
    entry = {"prereg_id": prereg_id, "sha256": sha256_file(path), "ts": TS}
    _append(paths.prereg_log, json.dumps(entry))
    return pr


def write_judgement(paths: DatasetPaths, prereg_id: str, verdict: str) -> Judgement:
    """A judgement row for ``prereg_id`` (PASS, FAIL or INVALID)."""
    j = Judgement(
        prereg_id=prereg_id,
        ts=LATER,
        baseline_run="base",
        candidate_run="cand",
        metric="accuracy",
        metric_version="1",
        params={},
        higher_is_better=True,
        per_subset={},
        bases_positive=0,
        sigma_p=None,
        verdict=verdict,  # type: ignore[arg-type]
        reasons=[],
        reading_ids=[],
        bootstrap={},
    )
    _append(paths.measure_dir / JUDGEMENTS_LEDGER, j.model_dump_json())
    return j


def write_profile(
    roots,
    test: str,
    *,
    eval_dataset: str,
    plan_id: str = "fixed-v1",
    platform: str = "manual",
    ledger: str = "configs",
    board_rule: str = "last",
    kind: str = "file",
) -> DatasetPaths:
    """``configs/datasets/<test>/submit.yaml`` for a test dataset; returns the test's paths."""
    paths_t = paths_of(roots, test)
    profile = PlatformProfile(
        dataset=test,
        eval_dataset=eval_dataset,
        plan_id=plan_id,
        sealed_subset="holdout",
        platform=platform,  # type: ignore[arg-type]
        competition="comp" if platform == "kaggle" else None,
        submission_kind=kind,  # type: ignore[arg-type]
        board_rule=board_rule,  # type: ignore[arg-type]
        writer="csv" if kind == "file" else None,
        metric="accuracy",
        ledger=ledger,  # type: ignore[arg-type]
        created_at=TS,
    )
    dump_yaml_model(profile, paths_t.submit_yaml)
    return paths_t


def ledger_path(paths_t: DatasetPaths, profile: PlatformProfile) -> Path:
    """Where this profile's submissions ledger lives (configs or shared)."""
    if profile.ledger == "configs":
        return paths_t.submissions_log
    return paths_t.submit_dir / "submissions.jsonl"


def write_ledger_row(
    paths_t: DatasetPaths,
    profile: PlatformProfile,
    event: str,
    submission_id: str | None,
    **fields: Any,
) -> LedgerRow:
    """One submissions-ledger row, with the fields its event requires filled in sensibly."""
    base: dict[str, Any] = {"event": event, "ts": TS, "submission_id": submission_id}
    if event == "staged":
        base.update(kind="candidate", eval_run="e", gate={"admission": "PASS"}, profile_sha256="p")
    elif event == "uploaded":
        base.update(at=TS, source="manual", confirmed=True, profile_sha256="p")
    elif event == "scored":
        base.update(source="manual", public=0.5)
    elif event == "final":
        base.update(
            rule="best_sealed",
            slots=1,
            chosen=[],
            table=[],
            metric="accuracy",
            params={},
            holdout_unseals=0,
            profile_sha256="p",
        )
    elif event == "selected":
        base.update(chosen=[], source="manual")
    base.update(fields)
    row = LedgerRow.model_validate(base)
    _append(ledger_path(paths_t, profile), row.model_dump_json(exclude_none=True))
    return row


def write_backup_row(
    paths_t: DatasetPaths, event: str, manifest_id: str, **fields: Any
) -> BackupRow:
    """One backup.log.jsonl row, with the fields its event requires filled in sensibly."""
    base: dict[str, Any] = {"event": event, "ts": TS, "manifest_id": manifest_id}
    if event == "manifest":
        base.update(conclusion="all", files=1, bytes_by_tier={}, missing=0, remote_copies=0)
    elif event == "push":
        base.update(dest="d", tier=1, pushed=1, skipped=0, verified=1, failed=[], bytes=1)
    elif event == "verify":
        base.update(drift=0, bad_stamps=0, failed=[])
    base.update(fields)
    row = BackupRow.model_validate(base)
    _append(paths_t.backup_log, row.model_dump_json(exclude_none=True))
    return row


def write_audit(paths: DatasetPaths, *, groups: dict[str, str] | None = None) -> None:
    """``cache/audit/summary.json``, and ``groups.json`` when ``groups`` is given."""
    out = paths.cache_dir / "audit"
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text("{}\n", encoding="utf-8", newline="\n")
    if groups is not None:
        (out / "groups.json").write_text(json.dumps(groups), encoding="utf-8", newline="\n")


def inputs_for(roots, dataset: str = "demo", **kwargs: Any) -> GateInputs:
    """``load_inputs`` for ``dataset`` under the test's roots (plan_id and test default to None)."""
    kwargs.setdefault("plan_id", None)
    kwargs.setdefault("test", None)
    return load_inputs(paths_of(roots, dataset), **kwargs)
