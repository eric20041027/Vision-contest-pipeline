"""Shared by the submission-layer tests: an eval dataset with a sealed holdout, an unlabeled
test dataset, and helpers that ingest runs on either side and judge claims. A plain module (not
a conftest) so tests outside tests/unit/submit can build the same fixture."""

from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace

from helpers import (
    CATS,
    cls_samples,
    make_card,
    noisy_predictions,
    perfect_predictions,
    write_images,
)
from mlverify.code.grade import code_info
from mlverify.code.scan import scan_root
from mlverify.code.snapshot import code_ref, write_snapshot
from mlverify.core.config import dump_yaml_model
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import stamp
from mlverify.data.dataset import Dataset
from mlverify.data.evidence_ref import add_refs
from mlverify.data.source_audit import write_source_audit
from mlverify.data.split import DEFAULT_SUBSETS, build_plan, parse_subsets, save_plan
from mlverify.measure.ingest import IngestSpec, ingest
from mlverify.measure.judge import JudgeSpec, judge_prereg
from mlverify.measure.ledger import READINGS_LEDGER, ReadingsLedger, append_row
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.predictions import write_predictions
from mlverify.measure.prereg import PreregLogEntry, create_prereg, prereg_path
from mlverify.measure.runs import load_run, save_run
from mlverify.measure.schema import Prediction, PreRegistration
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.schema import Gate, LedgerRow, PlatformProfile

EVAL = "beach"
TEST = "beach-test"
STAMP = "2026-09-05T00:00:00.000Z"
# What CLI 2.2.4 printed on stdout ahead of its JSON in RSNA's last week (2026-10), once the
# server knew a newer CLI; the wording is approximate, the version numbers made up.
OUTDATED_WARNING = (
    "Warning: Looks like you're using an outdated `kaggle` version (installed: 2.2.4), "
    "please consider upgrading to the latest version (2.2.5)"
)


def random_scores(samples, *, seed: int) -> list[Prediction]:
    """Class-probability rows for unlabeled samples (a test set has no gold to copy)."""
    rng = random.Random(seed)
    names = [c.name for c in CATS]
    out = []
    for s in samples:
        raw = [rng.random() for _ in names]
        total = sum(raw)
        scores = {n: v / total for n, v in zip(names, raw, strict=True)}
        out.append(Prediction(sample_id=s.sample_id, scores=scores))
    return out


def make_pair(roots, tmp_path) -> SimpleNamespace:
    """Eval dataset ``beach`` (cls, 200 gold samples, plan fixed-v1 with sealed ``holdout``) and
    test dataset ``beach-test`` (cls, 50 unlabeled samples); two weights files. No profile yet."""
    eval_paths = DatasetPaths.resolve(EVAL, data_root=roots.data, configs_root=roots.configs)
    eval_samples = cls_samples(200, seed=1)
    write_images(roots.data / "raw" / EVAL, eval_samples)
    eval_ds = Dataset.from_parts(
        make_card("cls", name=EVAL, image_root=f"raw/{EVAL}"), eval_samples
    )
    eval_ds.save(eval_paths)
    write_source_audit(eval_paths, eval_ds.card, data_root=roots.data)
    eval_plan = build_plan(
        eval_ds, plan_id="fixed-v1", subsets=parse_subsets(DEFAULT_SUBSETS), seed=0
    )
    save_plan(eval_plan, eval_paths)
    test_paths = DatasetPaths.resolve(TEST, data_root=roots.data, configs_root=roots.configs)
    test_samples = cls_samples(50, seed=2, gold_frac=0.0)
    write_images(roots.data / "raw" / TEST, test_samples)
    test_ds = Dataset.from_parts(
        make_card("cls", name=TEST, image_root=f"raw/{TEST}"), test_samples
    )
    test_ds.save(test_paths)
    write_source_audit(test_paths, test_ds.card, data_root=roots.data)
    weights = {}
    for name in ("good", "bad"):
        p = tmp_path / f"{name}.pt"
        p.write_bytes(name.encode())
        weights[name] = p
    return SimpleNamespace(
        roots=roots,
        tmp=tmp_path,
        eval_ds=eval_ds,
        eval_plan=eval_plan,
        eval_paths=eval_paths,
        test_ds=test_ds,
        test_paths=test_paths,
        weights=weights,
    )


def ingest_run(
    pair,
    run_id: str,
    dataset: Dataset,
    plan_id: str,
    subset: str,
    preds: list[Prediction],
    *,
    weights: Path | None,
    trained_on: tuple[str, ...] = (),
    replace: bool = False,
) -> None:
    src = pair.tmp / f"{run_id}-{subset}.jsonl"
    write_predictions(src, preds)
    ingest(
        IngestSpec(
            run_id=run_id,
            dataset=dataset.card.name,
            plan_id=plan_id,
            subset=subset,
            format="jsonl",
            src=src,
            trained_on=list(trained_on),
            weights=weights,
            replace=replace,
            data_root=pair.roots.data,
            configs_root=pair.roots.configs,
        )
    )


def seed_eval_runs(pair) -> None:
    """Run ``good`` (perfect) and ``bad`` (noisy) on valA, valB and holdout, each with its own
    weights file, trained on ``train``."""
    ds, plan = pair.eval_ds, pair.eval_plan
    for subset in ("valA", "valB", "holdout"):
        samples = ds.subset(
            subset, plan, unseal=subset == "holdout", reason="fixture", paths=pair.eval_paths
        )
        ingest_run(
            pair,
            "good",
            ds,
            "fixed-v1",
            subset,
            perfect_predictions(samples, ds.card),
            weights=pair.weights["good"],
            trained_on=("train",),
        )
        ingest_run(
            pair,
            "bad",
            ds,
            "fixed-v1",
            subset,
            noisy_predictions(samples, ds.card, seed=3, flip=0.6),
            weights=pair.weights["bad"],
            trained_on=("train",),
        )


def seed_test_runs(pair, plan_id: str = "all-v1", subset: str = "test") -> None:
    """Test-side runs: ``good.test`` / ``bad.test`` carry their eval twin's weights;
    ``bad.mismatch`` carries good's weights under bad's name (an identity failure)."""
    ds = pair.test_ds
    samples = list(ds.samples)
    for run_id, seed, weights in (
        ("good.test", 10, "good"),
        ("bad.test", 11, "bad"),
        ("bad.mismatch", 12, "good"),
    ):
        ingest_run(
            pair,
            run_id,
            ds,
            plan_id,
            subset,
            random_scores(samples, seed=seed),
            weights=pair.weights[weights],
        )


def code_snapshot(pair, name: str = "src", body: bytes = b"A = 1") -> str:
    """A ``code_snapshot`` of a small directory of the test's own. The id follows the bytes, so
    the same ``body`` gives the same snapshot whatever the ``name``."""
    src = pair.tmp / name
    src.mkdir(parents=True, exist_ok=True)
    (src / "a.py").write_bytes(body)
    outcome = write_snapshot(
        pair.roots.data, scan_root(src, kind="dir", keep="capped"), command="test.submit"
    )
    assert outcome.state in ("created", "reused"), outcome
    return outcome.snapshot_id


def tie_code(pair, run: str, snapshot_id: str) -> None:
    """``run`` carries ``code.cwd`` pinned to the snapshot, as ``eval ingest --code`` binds it;
    its code grade is ``snapshot`` from here on."""
    card = load_run(pair.roots.data, run)
    ref = code_ref(pair.roots.data, "cwd", snapshot_id, attempt=None, binding="manual")
    save_run(pair.roots.data, card.model_copy(update={"evidence": add_refs(card.evidence, [ref])}))
    assert code_info(pair.roots.data, run).grade == "snapshot"


def seed_judgements(pair, *, bad_claim: bool = True) -> None:
    """Claims ``p-good`` (good beats bad -> PASS) and ``p-bad`` (bad beats good -> FAIL), both
    class model on accuracy over valA / valB. Both are registered before either candidate is
    measured, as the measurement layer demands. ``bad_claim=False`` registers only ``p-good``
    (both runs are still measured), so ``bad`` is nobody's failed candidate."""
    readings = ReadingsLedger(pair.eval_paths.measure_dir / READINGS_LEDGER)
    claims = [("p-good", "good", "bad")]
    if bad_claim:
        claims.append(("p-bad", "bad", "good"))
    for pid, cand, base in claims:
        create_prereg(
            pair.eval_paths,
            PreRegistration(
                prereg_id=pid,
                claim=f"{cand} beats {base}",
                component=cand,
                component_class="model",
                baseline_run=base,
                candidate_run=cand,
                metric="accuracy",
                subsets=["valA", "valB"],
                created_at=STAMP,
            ),
            readings,
        )
    for run in ("good", "bad"):
        measure_run(
            MeasureSpec(
                run_id=run,
                metrics=["accuracy"],
                subsets=["valA", "valB"],
                data_root=pair.roots.data,
                configs_root=pair.roots.configs,
            )
        )
    for pid, _cand, _base in claims:
        judge_prereg(
            JudgeSpec(
                dataset=EVAL,
                prereg_id=pid,
                resamples=50,
                seed=0,
                data_root=pair.roots.data,
                configs_root=pair.roots.configs,
            )
        )


def log_claim(pair, pid: str, candidate: str, baseline: str) -> None:
    """A claim on accuracy over valA / valB written into the prereg directory and log without
    ``create_prereg``'s refusals: what a claim registered after its candidate was measured
    looks like on disk."""
    claim = PreRegistration(
        prereg_id=pid,
        claim=f"{candidate} beats {baseline}",
        component=candidate,
        component_class="model",
        baseline_run=baseline,
        candidate_run=candidate,
        metric="accuracy",
        subsets=["valA", "valB"],
        created_at=STAMP,
    )
    path = prereg_path(pair.eval_paths, pid)
    dump_yaml_model(claim, path)
    append_row(
        pair.eval_paths.prereg_log,
        PreregLogEntry(prereg_id=pid, sha256=sha256_file(path), ts=stamp()),
    )


# Ledger rows without the ceremony: the least each event must carry
# (mlverify.submit.schema._REQUIRED), so a test says only what it is about. ``ts`` is the moment the
# row is built.
PROFILE_SHA = "p" * 64


def staged_row(sid: str) -> LedgerRow:
    return LedgerRow(
        event="staged",
        ts=stamp(),
        submission_id=sid,
        kind="candidate",
        eval_run="good",
        gate=Gate(admission="PASS"),
        profile_sha256=PROFILE_SHA,
    )


def uploaded_row(sid: str, at: str, *, ref: str | None = None) -> LedgerRow:
    return LedgerRow(
        event="uploaded",
        ts=stamp(),
        submission_id=sid,
        at=at,
        source="manual",
        platform_ref=ref,
        confirmed=True,
        profile_sha256=PROFILE_SHA,
    )


def scored_row(
    sid: str, *, at: str | None = None, ref: str | None = None, public: float = 0.5
) -> LedgerRow:
    """A score the platform gave (what ``sync`` writes); ``at`` and ``ref`` are left out unless
    given, as a ``mlverify submit score`` row would leave them."""
    return LedgerRow(
        event="scored",
        ts=stamp(),
        submission_id=sid,
        source="platform",
        at=at,
        platform_ref=ref,
        public=public,
    )


def errored_row(sid: str, *, at: str, ref: str) -> LedgerRow:
    """An entry the platform finished without a score (spec 2026-10-09 §3.2)."""
    return LedgerRow(
        event="errored",
        ts=stamp(),
        submission_id=sid,
        source="platform",
        at=at,
        platform_ref=ref,
        platform_status="SubmissionStatus.ERROR",
    )


def foreign_row(ref: str, at: str) -> LedgerRow:
    return LedgerRow(event="foreign", ts=stamp(), platform_ref=ref, file_name="x.csv", at=at)


def final_row(chosen: list[str], slots: int) -> LedgerRow:
    return LedgerRow(
        event="final",
        ts=stamp(),
        rule="best_sealed",
        slots=slots,
        chosen=list(chosen),
        table=[],
        metric="accuracy",
        params={},
        holdout_unseals=0,
        profile_sha256=PROFILE_SHA,
    )


def selected_row(chosen: list[str], *, ts: str | None = None) -> LedgerRow:
    return LedgerRow(
        event="selected", ts=stamp() if ts is None else ts, chosen=list(chosen), source="manual"
    )


def ledger_of(directory: Path, *rows: LedgerRow) -> SubmissionLedger:
    """A ledger file in ``directory`` holding ``rows`` (appended in order)."""
    ledger = SubmissionLedger(directory / "submissions.jsonl")
    for row in rows:
        ledger.append(row)
    return ledger


def seed_ledger(roots, profile: PlatformProfile, *rows: LedgerRow) -> DatasetPaths:
    """``profile`` as the test dataset's ``submit.yaml`` and ``rows`` in its configs ledger."""
    paths = DatasetPaths.resolve(profile.dataset, data_root=roots.data, configs_root=roots.configs)
    dump_yaml_model(profile, paths.submit_yaml)
    ledger = SubmissionLedger(paths.configs_submissions_log)
    for row in rows:
        ledger.append(row)
    return paths
