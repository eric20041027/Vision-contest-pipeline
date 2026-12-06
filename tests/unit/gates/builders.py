"""Records on disk for the `mlverify next` tests, shaped the way the real commands write them.

Everything is written directly, not through the commands that normally write it, so a test can
hold a state the real command would refuse (a claim on an unknown metric, a half-written card).
Each builder still writes the field set its command writes: ``write_run`` is a card ``mlverify eval
ingest`` left (predictions on disk, hashed), ``write_train_run`` one ``mlverify train run`` left (no
predictions yet), ``write_fused_run`` one ``mlverify fuse build`` left (``source.framework`` is
``FUSE_FRAMEWORK``, with its ``fuse.json``); a reading carries the prediction sha and sample count
``mlverify eval measure`` would record; a ``verify`` row has ``dest`` / ``tier`` / ``copies`` and no
``failed``, as ``mlverify backup verify`` writes it; ``write_final`` writes the ``final`` row and
the ``lock`` row after it, as ``mlverify submit final`` does.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from helpers import cls_samples, make_card
from mlverify.backup.schema import BackupRow
from mlverify.core.config import dump_yaml_model, load_yaml_model
from mlverify.core.errors import RegistryError
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths
from mlverify.data.dataset import Dataset
from mlverify.data.split import build_plan, load_plan, parse_subsets, save_plan
from mlverify.fuse.ablate import admit_id, variant_id
from mlverify.fuse.build import default_run_id, load_record, write_record
from mlverify.fuse.recipes import recipe_sha, save_recipe
from mlverify.fuse.schema import FuseRecord, Member, MemberRecord, Recipe, SubsetBuild
from mlverify.gates.inputs import GateInputs, load_inputs
from mlverify.measure.ledger import JUDGEMENTS_LEDGER, READINGS_LEDGER, ReadingsLedger, reading_id
from mlverify.measure.metrics import effective_params, get_metric, params_key
from mlverify.measure.runs import FUSE_FRAMEWORK, load_run, run_dir, save_run
from mlverify.measure.schema import (
    Judgement,
    PredictionFile,
    PreRegistration,
    Reading,
    RunCard,
    RunSource,
    SubsetJudgement,
)
from mlverify.submit.schema import LedgerRow, PlatformProfile

EARLIER = "2026-10-31T00:00:00.000Z"  # before the claims ``write_prereg`` logs
TS = "2026-11-01T00:00:00.000Z"
LATER = "2026-11-02T00:00:00.000Z"
REPLACED = "2026-11-03T00:00:00.000Z"  # when ``replace_predictions`` says it happened
AFTER = "2026-11-05T00:00:00.000Z"
SUBSETS = "train:train:0.7,valA:eval:0.1,valB:eval:0.1,holdout:sealed:0.1"
EVALS = ("valA", "valB")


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


def add_plan(paths: DatasetPaths, plan_id: str, subsets: str = SUBSETS) -> None:
    """Another split plan on an already written dataset."""
    ds = Dataset.load(paths.name, data_root=paths.data_root, configs_root=paths.configs_root)
    save_plan(build_plan(ds, plan_id=plan_id, subsets=parse_subsets(subsets), seed=0), paths)


def _prediction_file(
    data_root: Path, run_id: str, subset: str, at: str, rev: int
) -> PredictionFile:
    """``runs/<run>/predictions/<subset>.jsonl`` written, and its entry on the card."""
    rel = f"predictions/{subset}.jsonl"
    path = run_dir(data_root, run_id) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"run": run_id, "subset": subset, "rev": rev})
    path.write_text(line + "\n", encoding="utf-8", newline="\n")
    return PredictionFile(
        path=rel,
        sha256=sha256_file(path),
        samples=1,
        empty=0,
        format_in="scores_csv",
        format_version="1",
        ingested_at=at,
    )


def write_run(
    roots,
    run_id: str,
    *,
    dataset: str = "demo",
    plan_id: str = "fixed-v1",
    created_at: str = TS,
    trained_on: Sequence[str] = ("train",),
    predictions: Sequence[str] = EVALS,
    framework: str = "",
    config_hash: str | None = None,
) -> RunCard:
    """A run card the way ``mlverify eval ingest`` leaves it: one hashed prediction file per subset
    in ``predictions`` (the eval subsets by default)."""
    card = RunCard(
        run_id=run_id,
        dataset=dataset,
        samples_hash="0" * 64,
        plan_id=plan_id,
        trained_on=list(trained_on),
        source=RunSource(framework=framework, config_hash=config_hash),
        created_at=created_at,
        predictions={
            s: _prediction_file(roots.data, run_id, s, created_at, 0) for s in predictions
        },
    )
    save_run(roots.data, card)
    return card


def write_train_run(roots, run_id: str, **kwargs: Any) -> RunCard:
    """A card the way ``mlverify train run`` leaves it: framework and config hash, no predictions
    until ``mlverify eval ingest`` adds them."""
    kwargs.setdefault("framework", "python")
    kwargs.setdefault("config_hash", "c" * 64)
    return write_run(roots, run_id, predictions=(), **kwargs)


def add_predictions(roots, run_id: str, subset: str) -> RunCard:
    """``mlverify eval ingest`` of one more subset into an existing run."""
    card = load_run(roots.data, run_id)
    entry = _prediction_file(roots.data, run_id, subset, LATER, 0)
    card = card.model_copy(update={"predictions": {**card.predictions, subset: entry}})
    save_run(roots.data, card)
    return card


def replace_predictions(
    roots, run_id: str, subset: str, *, rev: int = 1, ts: str = REPLACED
) -> RunCard:
    """``mlverify eval ingest --replace``: the bytes of revision ``rev`` for one subset
    (``write_run`` writes revision 0, so ``rev=0`` puts the first file back), the old sha into
    history at ``ts`` (after the claims of ``write_prereg`` unless said otherwise)."""
    card = load_run(roots.data, run_id)
    old = card.predictions[subset]
    row = {"event": "replace", "subset": subset, "old_sha256": old.sha256, "ts": ts}
    _append(run_dir(roots.data, run_id) / "history.jsonl", json.dumps(row))
    entry = _prediction_file(roots.data, run_id, subset, LATER, rev)
    card = card.model_copy(update={"predictions": {**card.predictions, subset: entry}})
    save_run(roots.data, card)
    return card


def write_fused_run(
    roots,
    recipe_id: str,
    members: Sequence[str],
    *,
    dataset: str = "demo",
    plan_id: str = "fixed-v1",
    subsets: Sequence[str] = EVALS,
    created_at: str = TS,
) -> RunCard:
    """``mlverify fuse recipe`` + ``mlverify fuse build``: the recipe yaml, then run
    ``fuse-<recipe>`` with ``source.framework == FUSE_FRAMEWORK``, its predictions and its
    ``fuse.json``."""
    paths = paths_of(roots, dataset)
    recipe = Recipe(
        recipe_id=recipe_id,
        dataset=dataset,
        plan_id=plan_id,
        method="mean",
        members=[Member(run=m) for m in members],
        created_at=created_at,
    )
    save_recipe(paths, recipe)
    run_id = default_run_id(recipe_id)
    cards = {
        m: load_run(roots.data, m)
        for m in members
        if (run_dir(roots.data, m) / "run.yaml").is_file()
    }
    trained_on = sorted({t for c in cards.values() for t in c.trained_on}) or ["train"]
    card = write_run(
        roots,
        run_id,
        dataset=dataset,
        plan_id=plan_id,
        created_at=created_at,
        trained_on=trained_on,
        predictions=subsets,
        framework=FUSE_FRAMEWORK,
        config_hash=recipe_sha(paths, recipe_id),
    )
    record = FuseRecord(
        run_id=run_id,
        recipe_id=recipe_id,
        recipe_sha256=recipe_sha(paths, recipe_id),
        method="mean",
        method_version="1",
        params={},
        members=[
            MemberRecord(
                run=m,
                weight=1.0,
                trained_on=list(cards[m].trained_on) if m in cards else ["train"],
            )
            for m in members
        ],
        subsets={
            s: SubsetBuild(
                member_sha256={
                    m: cards[m].predictions[s].sha256
                    if m in cards and s in cards[m].predictions
                    else "0" * 64
                    for m in members
                },
                output_sha256=card.predictions[s].sha256,
                samples=1,
                empty=0,
                built_at=created_at,
            )
            for s in subsets
        },
        mlverify_version="0.18.0",
    )
    write_record(roots.data, run_id, record)
    return card


def rebuild_fused(roots, recipe_id: str, subset: str, *, rev: int = 1, ts: str = REPLACED) -> None:
    """``mlverify fuse build --replace`` of one subset after a member changed: another output file
    (revision ``rev``), the old sha into the fused run's history, and ``fuse.json`` rewritten
    with the files its members hold now."""
    run_id = default_run_id(recipe_id)
    card = replace_predictions(roots, run_id, subset, rev=rev, ts=ts)
    record = load_record(roots.data, run_id)
    built = record.subsets[subset].model_copy(
        update={
            "member_sha256": {
                m.run: load_run(roots.data, m.run).predictions[subset].sha256
                for m in record.members
            },
            "output_sha256": card.predictions[subset].sha256,
            "built_at": ts,
        }
    )
    update = {"subsets": {**record.subsets, subset: built}}
    write_record(roots.data, run_id, record.model_copy(update=update))


def fuse_ablate(
    roots,
    recipe_id: str,
    members: Sequence[str],
    *,
    metric: str = "accuracy",
    bases: Sequence[str] = EVALS,
    dataset: str = "demo",
) -> list[PreRegistration]:
    """``mlverify fuse ablate --recipe R --preregister --metric M``: one variant per member (the
    recipe without it), built, and one admission claim each -- candidate ``fuse-R``, baseline
    ``fuse-R-minus-<member>``, component the member."""
    paths = paths_of(roots, dataset)
    claims: list[PreRegistration] = []
    for m in members:
        others = [x for x in members if x != m]
        write_fused_run(roots, variant_id(recipe_id, m), others, dataset=dataset)
    for m in members:
        claims.append(
            write_prereg(
                paths,
                admit_id(recipe_id, m),
                baseline=default_run_id(variant_id(recipe_id, m)),
                candidate=default_run_id(recipe_id),
                metric=metric,
                subsets=tuple(bases),
                component=m,
            )
        )
    return claims


def _metric_version_and_params(
    metric: str, params: dict[str, str] | None
) -> tuple[str, dict[str, str]]:
    """The version and effective params ``measure`` records; a metric nobody registered (a test
    of an unknown metric) keeps what was given."""
    try:
        m = get_metric(metric)
    except RegistryError:
        return "1", dict(params or {})
    return m.version, effective_params(m, params or {})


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
    n_samples: int | None = None,
) -> Reading:
    """One reading appended to the dataset's readings ledger, as ``mlverify eval measure`` writes
    it: the prediction sha the run card holds now for that subset, the subset's sample count and the
    metric's effective params."""
    sha = "a" * 64
    if (run_dir(paths.data_root, run_id) / "run.yaml").is_file():
        entry = load_run(paths.data_root, run_id).predictions.get(subset)
        sha = entry.sha256 if entry is not None else sha
    n = 10
    if paths.plan_json(plan_id).is_file():
        n = len(load_plan(paths, plan_id).ids_in(subset))
    n = n if n_samples is None else n_samples
    version, params = _metric_version_and_params(metric, params)
    pk = params_key(params)
    reading = Reading(
        reading_id=reading_id(run_id, plan_id, subset, metric, version, pk, sha),
        ts=ts,
        run_id=run_id,
        dataset=paths.name,
        samples_hash="0" * 64,
        plan_id=plan_id,
        subset=subset,
        metric=metric,
        metric_version=version,
        params=params,
        value=value,
        per_class=None,
        n_samples=n,
        prediction_sha=sha,
        provenance="declared",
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
    subsets: tuple[str, ...] = EVALS,
    component: str = "x",
    params: dict[str, str] | None = None,
    ts: str = TS,
) -> PreRegistration:
    """A claim yaml plus its log line at ``ts`` (so it counts as registered, and binds from
    then on), without any metric check."""
    pr = PreRegistration(
        prereg_id=prereg_id,
        claim="c",
        component=component,
        component_class="model",
        baseline_run=baseline,
        candidate_run=candidate,
        metric=metric,
        params=params or {},
        subsets=list(subsets),
        created_at=ts,
    )
    path = paths.prereg_dir / f"{prereg_id}.yaml"
    dump_yaml_model(pr, path)
    entry = {"prereg_id": prereg_id, "sha256": sha256_file(path), "ts": ts}
    _append(paths.prereg_log, json.dumps(entry))
    return pr


def _latest(rows: list[Reading], run_id: str, subset: str, metric: str, pk: str) -> Reading | None:
    hits = [
        r
        for r in rows
        if r.run_id == run_id
        and r.subset == subset
        and r.metric == metric
        and params_key(r.params) == pk
    ]
    return max(hits, key=lambda r: r.ts) if hits else None


def write_judgement(
    paths: DatasetPaths, prereg_id: str, verdict: str, *, ts: str = LATER
) -> Judgement:
    """A judgement row for ``prereg_id`` (PASS, FAIL or INVALID), as ``mlverify eval judge`` writes
    it: the claim's runs, metric and params, and the readings it rests on (each run's newest
    reading on each claimed subset)."""
    pr = load_yaml_model(paths.prereg_dir / f"{prereg_id}.yaml", PreRegistration)
    metric = get_metric(pr.metric)
    params = effective_params(metric, pr.params)
    pk = params_key(params)
    rows = ReadingsLedger(paths.measure_dir / READINGS_LEDGER).rows
    used: list[Reading] = []
    per_subset: dict[str, SubsetJudgement] = {}
    for subset in pr.subsets:
        a = _latest(rows, pr.baseline_run, subset, pr.metric, pk)
        b = _latest(rows, pr.candidate_run, subset, pr.metric, pk)
        if a is None or b is None:
            continue
        used.extend([a, b])
        delta = b.value - a.value
        per_subset[subset] = SubsetJudgement(
            baseline=a.value, candidate=b.value, delta=delta, se=0.01, t=delta / 0.01, n=a.n_samples
        )
    j = Judgement(
        prereg_id=prereg_id,
        ts=ts,
        baseline_run=pr.baseline_run,
        candidate_run=pr.candidate_run,
        metric=pr.metric,
        metric_version=metric.version,
        params=params,
        higher_is_better=metric.higher_is_better,
        per_subset=per_subset,
        bases_positive=sum(1 for s in per_subset.values() if s.delta > 0),
        sigma_p=None,
        verdict=verdict,  # type: ignore[arg-type]
        reasons=[],
        reading_ids=[r.reading_id for r in used],
        bootstrap={"resamples": 200, "seed": 0},
        provenance="declared",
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
    sealed: str = "holdout",
    deadline: str | None = None,
    require_code: str = "declared",
    metric: str = "accuracy",
    metric_params: dict[str, str] | None = None,
) -> DatasetPaths:
    """``configs/datasets/<test>/submit.yaml`` for a test dataset, as ``mlverify submit init``
    writes it (``metric_params`` are the metric's effective params); returns the test's paths."""
    paths_t = paths_of(roots, test)
    _, metric_params = _metric_version_and_params(metric, metric_params)
    profile = PlatformProfile(
        dataset=test,
        eval_dataset=eval_dataset,
        plan_id=plan_id,
        sealed_subset=sealed,
        platform=platform,  # type: ignore[arg-type]
        competition="comp" if platform == "kaggle" else None,
        submission_kind=kind,  # type: ignore[arg-type]
        board_rule=board_rule,  # type: ignore[arg-type]
        deadline=deadline,
        writer="csv" if kind == "file" else None,
        metric=metric,
        metric_params=metric_params,
        require_code=require_code,  # type: ignore[arg-type]
        ledger=ledger,  # type: ignore[arg-type]
        created_at=TS,
    )
    dump_yaml_model(profile, paths_t.submit_yaml)
    return paths_t


def ledger_path(paths_t: DatasetPaths, profile: PlatformProfile) -> Path:
    """Where this profile's submissions ledger lives (configs or shared)."""
    if profile.ledger == "configs":
        return paths_t.configs_submissions_log
    return paths_t.submit_dir / "submissions.jsonl"


def _event_fields(event: str, profile: PlatformProfile, fields: dict[str, Any]) -> dict[str, Any]:
    """The fields the command that writes ``event`` fills in (``mlverify submit stage``, ``upload``
    / ``record``, ``score``, ``sync``, ``final``, ``select``, ``lock`` / ``unlock``)."""
    is_file = profile.submission_kind == "file"
    if event == "staged":
        kind = fields.get("kind", "candidate")
        if kind == "candidate":
            gate = {"admission": "PASS", "judgements": ["p1"], "reason": ""}
        else:
            gate = {"admission": "waived", "judgements": [], "reason": "r"}
        out: dict[str, Any] = {
            "kind": kind,
            "eval_run": "e",
            "gate": gate,
            "profile_sha256": "p" * 64,
        }
        if is_file:
            out.update(test_run="t", sha256="s" * 64, md5="m" * 32)
        return out
    if event == "uploaded":
        out = {"at": TS, "source": "manual", "confirmed": True, "profile_sha256": "p" * 64}
        if is_file:
            out["sha256"] = "s" * 64
        return out
    if event == "scored":
        return {"source": "manual", "public": 0.5}
    if event == "errored":
        return {"source": "platform", "at": TS, "platform_ref": "1", "platform_status": "error"}
    if event == "final":
        chosen = fields.get("chosen", [])
        table = [
            {"submission_id": c, "eligible": True, "why": "", "sealed_value": 0.5, "staged_at": TS}
            for c in chosen
        ]
        return {
            "rule": "best_sealed",
            "slots": max(1, len(chosen)),
            "chosen": chosen,
            "table": table,
            "metric": profile.metric,
            "params": dict(profile.metric_params),
            "holdout_unseals": 1,
            "profile_sha256": "p" * 64,
        }
    if event == "selected":
        return {"chosen": [], "source": "manual"}
    if event in ("lock", "unlock"):
        return {"reason": "final" if event == "lock" else "reopen"}
    return {}


def write_ledger_row(
    paths_t: DatasetPaths,
    profile: PlatformProfile,
    event: str,
    submission_id: str | None,
    **fields: Any,
) -> LedgerRow:
    """One submissions-ledger row, with the fields its command writes."""
    base: dict[str, Any] = {"event": event, "ts": TS, "submission_id": submission_id}
    base.update(_event_fields(event, profile, fields))
    base.update(fields)
    row = LedgerRow.model_validate(base)
    _append(ledger_path(paths_t, profile), row.model_dump_json(exclude_none=True))
    return row


def write_final(
    paths_t: DatasetPaths, profile: PlatformProfile, chosen: Sequence[str], *, ts: str = TS
) -> LedgerRow:
    """``mlverify submit final``: the ``final`` row, then the ``lock`` row it always writes."""
    row = write_ledger_row(paths_t, profile, "final", None, chosen=list(chosen), ts=ts)
    write_ledger_row(paths_t, profile, "lock", None, ts=ts)
    return row


def _backup_fields(event: str, fields: dict[str, Any]) -> dict[str, Any]:
    """The fields ``mlverify backup manifest`` / ``push`` / ``verify`` write."""
    if event == "manifest":
        return {
            "conclusion": "all",
            "files": 1,
            "bytes_by_tier": {"1": 1, "2": 0, "3": 0},
            "missing": 0,
            "remote_copies": 0,
        }
    if event == "push":
        return {
            "dest": "d",
            "tier": 1,
            "pushed": 1,
            "skipped": 0,
            "verified": 1,
            "failed": [],
            "bytes": 1,
        }
    if event == "verify":
        if fields.get("dest", "d") is None:  # verify without --dest: the copies layer is off
            return {"drift": 0, "bad_stamps": 0}
        return {
            "dest": "d",
            "tier": 3,
            "copies": {"ok": 1, "missing": 0, "mismatch": 0, "absent": 0},
            "drift": 0,
            "bad_stamps": 0,
        }
    return {}


def write_backup_row(
    paths_t: DatasetPaths, event: str, manifest_id: str, **fields: Any
) -> BackupRow:
    """One backup.log.jsonl row, with the fields its command writes (stamped after the final
    pick by default: a backup follows it)."""
    base: dict[str, Any] = {"event": event, "ts": LATER, "manifest_id": manifest_id}
    base.update(_backup_fields(event, fields))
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
