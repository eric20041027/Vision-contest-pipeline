import errno
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from helpers import (
    det_samples,
    det_with_runs,
    make_card,
    noisy_predictions,
    perfect_predictions,
    write_coco_results,
    write_images,
)
from mlverify.cli import app
from mlverify.cli_eval import _delta_line, _judge_lines, load_plugins
from mlverify.code.scan import scan_root
from mlverify.code.snapshot import write_snapshot
from mlverify.core import atomic
from mlverify.core.errors import MLverifyError
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import stamp
from mlverify.data.access.access import DatasetAccess
from mlverify.data.dataset import Dataset
from mlverify.data.schema import Box, Labels, Sample, View
from mlverify.data.split import DEFAULT_SUBSETS, build_plan, parse_subsets, save_plan
from mlverify.fuse.build import write_record
from mlverify.fuse.schema import FuseRecord, MemberRecord
from mlverify.measure.ingest import IngestSpec, ingest
from mlverify.measure.ledger import ReadingsLedger
from mlverify.measure.predictions import write_predictions
from mlverify.measure.runs import FUSE_FRAMEWORK, load_run, save_run
from mlverify.measure.schema import RunCard, RunSource, SubsetJudgement

runner = CliRunner()


def test_eval_failure_preserves_command_identity(roots, tmp_path):
    for extra in ([], ["--json"]):
        result = runner.invoke(
            app,
            [
                "eval",
                "ingest",
                "--dataset",
                "absent",
                "--run",
                "trial",
                "--plan",
                "p1",
                "--subset",
                "valA",
                "--format",
                "scores_csv",
                "--src",
                str(tmp_path / "scores.csv"),
                *extra,
            ],
        )
        assert result.exit_code == 1, result.output
        verdict = (
            result.stderr.strip().splitlines()[-1]
            if extra
            else result.stdout.strip().splitlines()[-1]
        )
        assert verdict.startswith("VERDICT cmd=eval.ingest status=FAIL")
        assert all(
            field in verdict for field in ("dataset=absent", "run=trial", "plan=p1", "subset=valA")
        )
        if extra:
            assert json.loads(result.stdout)["fields"]["run"] == "trial"


def _last_verdict(output: str) -> str:
    lines = [line for line in output.splitlines() if line.startswith("VERDICT ")]
    assert lines, output
    return lines[-1]


def seed_det(roots, name="tiny", n=40, seed=0):
    """Saved det dataset + fixed-v1 plan under the isolated roots; returns (ds, plan, paths)."""
    paths = DatasetPaths.resolve(name, data_root=roots.data, configs_root=roots.configs)
    samples = det_samples(n, seed=seed)
    write_images(roots.data / "raw" / name, samples)
    ds = Dataset.from_parts(make_card("det", name=name, image_root=f"raw/{name}"), samples)
    ds.save(paths)
    plan = build_plan(ds, plan_id="fixed-v1", subsets=parse_subsets(DEFAULT_SUBSETS), seed=0)
    save_plan(plan, paths)
    return ds, plan, paths


def ingest_perfect(roots, tmp_path, ds, plan, run_id, subset, *, drop=0, extra=(), unseal=False):
    paths = DatasetPaths.resolve(ds.card.name, data_root=roots.data, configs_root=roots.configs)
    sub = ds.subset(subset, plan, unseal=unseal, reason="fixture", paths=paths)
    preds = perfect_predictions(sub, ds.card)
    # 3-14: a negative bound wraps round in Python -- `preds[:-3]` on a 2-row subset is empty,
    # but `preds[:len-drop]` with drop > len silently slices from the START. A caller asking to
    # drop more rows than exist has miscounted its fixture; say so instead of measuring
    # something else.
    assert 0 <= drop <= len(preds), f"drop={drop} but the subset has {len(preds)} predictions"
    src = tmp_path / f"{run_id}-{subset}.jsonl"
    write_predictions(src, preds[: len(preds) - drop] if drop else preds)
    return runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            run_id,
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            subset,
            "--format",
            "jsonl",
            "--src",
            str(src),
            "--trained-on",
            "train",
            *extra,
        ],
    )


def test_eval_ingest_cli(roots, tmp_path):
    ds, plan, _ = seed_det(roots)
    r = ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA", drop=1)
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert v.startswith("VERDICT cmd=eval.ingest status=OK") and "run=m1" in v and "empty=1" in v
    # M1: the subset's size is `in_subset=`, never `samples=`. run.yaml's PredictionFile.samples
    # is the number of rows WRITTEN, and one name may not mean two quantities across the
    # machine-readable interface (the same rule that made report's field `rows=`).
    assert "in_subset=" in v and "samples=" not in v
    r = ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA")
    assert r.exit_code == 1 and "replace" in _last_verdict(r.output)
    r = ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA", extra=["--replace", "--json"])
    assert r.exit_code == 0
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["fields"]["replaced"] is True and doc["result"]["run"]["run_id"] == "m1"
    assert "VERDICT" not in r.stdout and "VERDICT cmd=eval.ingest" in r.stderr
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "m1",
            "--dataset",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "valB",
            "--format",
            "nope",
            "--src",
            "x",
        ],
    )
    assert r.exit_code == 2 and "RegistryError" in _last_verdict(r.output)


def test_ingest_that_cannot_write_run_yaml_aborts_with_the_oserror_text(
    roots, tmp_path, monkeypatch
):
    """C2: only `train run` turns a full disk into `disk_full:`; every other command that
    rewrites a yaml keeps its contract, an ABORT carrying the OSError's own text."""
    ds, plan, _ = seed_det(roots)
    real_replace = atomic.os.replace

    def replace(src, dst):
        if Path(dst).name == "run.yaml":
            raise OSError(errno.ENOSPC, "No space left on device")
        real_replace(src, dst)

    monkeypatch.setattr(atomic.os, "replace", replace)
    r = ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA")
    v = _last_verdict(r.output)
    assert r.exit_code == 2 and "status=ABORT" in v
    assert "OSError: [Errno 28] No space left on device" in v
    assert "disk_evidence" not in v and "disk_full" not in v


def test_eval_ingest_coco_results_against_a_real_coco_export_cli(roots, tmp_path):
    """spec 13.1: each of the four formats succeeds once, end to end.

    ``coco_results`` was the one that had never been driven through ``mlverify eval ingest`` at all
    -- only its converter, called directly -- so nothing pinned the seam between a real
    ``mlverify data export --format coco`` directory (which is where the image ids come from) and
    the run card the command writes. A detector's results file names only the images it found
    something in, so ``predicted=`` and ``empty=`` split the subset between them.
    """
    ds, plan, _ = seed_det(roots)
    export = tmp_path / "coco-valA"
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "valA",
            "--format",
            "coco",
            "--out",
            str(export),
            "--opt",
            "copy=true",
        ],
    )
    assert r.exit_code == 0, r.output
    val = ds.subset("valA", plan)
    preds = perfect_predictions(val, ds.card)
    boxed = [p for p in preds if p.boxes]
    # The interesting shape: some images have detections and some have none. Without both, the
    # predicted/empty split below would be pinned by nothing.
    assert 0 < len(boxed) < len(val)
    results = tmp_path / "results.json"
    assert write_coco_results(results, export, preds) > 0
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "cocorun",
            "--dataset",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "valA",
            "--format",
            "coco_results",
            "--src",
            str(results),
            "--export-manifest",
            str(export),
            "--trained-on",
            "train",
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "format=coco_results" in v
    assert f"in_subset={len(val)}" in v and f"predicted={len(boxed)}" in v
    assert f"empty={len(val) - len(boxed)}" in v
    card = load_run(roots.data, "cocorun")
    assert card.predictions["valA"].format_in == "coco_results"
    assert card.predictions["valA"].export_manifest_sha


def test_eval_ingest_missing_source_file_fails(roots, tmp_path):
    """A missing --src file is a user-actionable FAIL, not a crash."""
    ds, plan, _ = seed_det(roots)
    missing = tmp_path / "nope.jsonl"
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "m1",
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            "valA",
            "--format",
            "jsonl",
            "--src",
            str(missing),
        ],
    )
    assert r.exit_code == 1
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "ValidationFailed" in v and "not found" in v


def test_eval_ingest_malformed_source_fails(roots, tmp_path):
    """A source file in the wrong shape (not even valid JSON per line) is a located FAIL."""
    ds, plan, _ = seed_det(roots)
    bad = tmp_path / "bad.jsonl"
    bad.write_text("not-json\n", encoding="utf-8", newline="\n")
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "m1",
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            "valA",
            "--format",
            "jsonl",
            "--src",
            str(bad),
        ],
    )
    assert r.exit_code == 1
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "bad.jsonl:1" in v


def test_eval_ingest_unknown_subset_aborts(roots, tmp_path):
    """A subset name the plan does not have is a structural mismatch, not a data-validation FAIL."""
    ds, plan, _ = seed_det(roots)
    src = tmp_path / "p.jsonl"
    write_predictions(src, perfect_predictions(ds.subset("valA", plan), ds.card))
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "m1",
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            "ghost",
            "--format",
            "jsonl",
            "--src",
            str(src),
        ],
    )
    assert r.exit_code == 2
    v = _last_verdict(r.output)
    assert "status=ABORT" in v and "PlanMismatchError" in v


def test_eval_ingest_unknown_sample_id_fails_then_warns_with_opt(roots, tmp_path):
    """A prediction for a sample outside the subset FAILs by default, WARNs opted in."""
    ds, plan, _ = seed_det(roots)
    val = ds.subset("valA", plan)
    other = next(s for s in ds.samples if plan.assignment[s.sample_id] != "valA")
    preds = perfect_predictions(val, ds.card) + perfect_predictions([other], ds.card)
    src = tmp_path / "p.jsonl"
    write_predictions(src, preds)
    base_args = [
        "eval",
        "ingest",
        "--run",
        "m1",
        "--dataset",
        ds.card.name,
        "--plan",
        plan.plan_id,
        "--subset",
        "valA",
        "--format",
        "jsonl",
        "--src",
        str(src),
    ]
    r = runner.invoke(app, base_args)
    assert r.exit_code == 1
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "unknown" in v

    r = runner.invoke(app, [*base_args, "--opt", "allow_unknown=true"])
    assert r.exit_code == 0
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "unknown=1" in v


def test_eval_ingest_export_manifest_wrong_directory_fails(roots, tmp_path):
    """--export-manifest pointing at a directory without the converter's manifest is a FAIL."""
    ds, plan, _ = seed_det(roots)
    pred_dir = tmp_path / "yolo_preds" / "labels"
    pred_dir.mkdir(parents=True)
    (pred_dir / "whatever.txt").write_text(
        "0 0.5 0.5 0.5 0.5 0.9\n", encoding="utf-8", newline="\n"
    )
    wrong_export = tmp_path / "not_an_export_dir"
    wrong_export.mkdir()
    r = runner.invoke(
        app,
        [
            "eval",
            "ingest",
            "--run",
            "m1",
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            "valA",
            "--format",
            "yolo_txt",
            "--src",
            str(pred_dir.parent),
            "--export-manifest",
            str(wrong_export),
        ],
    )
    assert r.exit_code == 1
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "not_found: " in v and "manifest.json not found" in v


def test_eval_ingest_plugin_registers_a_contest_converter(roots, tmp_path, monkeypatch):
    """F2: --plugin is the only route by which a projects/<contest>/ converter reaches
    mlverify eval ingest, so the wiring is pinned at the CLI level: a throwaway module registers a
    converter under a unique name and the command must find it through the registry."""
    import sys

    from mlverify.measure.converters import CONVERTERS

    ds, plan, paths = seed_det(roots)
    module = "mlverify_test_plug_ingest"
    (tmp_path / f"{module}.py").write_text(
        "\n".join(
            [
                "from mlverify.measure.converters import get_converter, register_converter",
                "",
                "",
                "class PlugJsonl:",
                "    name = 'plug_jsonl'",
                "    version = '1'",
                "",
                "    def convert(self, src, ctx):",
                "        return get_converter('jsonl').convert(src, ctx)",
                "",
                "",
                "register_converter(PlugJsonl())",
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        preds = perfect_predictions(ds.subset("valA", plan), ds.card)
        src = tmp_path / "plug-valA.jsonl"
        write_predictions(src, preds)
        args = [
            "eval",
            "ingest",
            "--run",
            "plug",
            "--dataset",
            ds.card.name,
            "--plan",
            plan.plan_id,
            "--subset",
            "valA",
            "--format",
            "plug_jsonl",
            "--src",
            str(src),
            "--trained-on",
            "train",
            "--plugin",
            module,
        ]
        r = runner.invoke(app, args)
        assert r.exit_code == 0, r.output
        assert "VERDICT cmd=eval.ingest status=OK" in _last_verdict(r.output)
        card = (paths.data_root / "runs" / "plug" / "run.yaml").read_text(encoding="utf-8")
        assert "format_in: plug_jsonl" in card
    finally:
        CONVERTERS.pop("plug_jsonl", None)
        sys.modules.pop(module, None)


def test_eval_measure_and_anchor_cli(roots, tmp_path):
    ds, plan, paths = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valB").exit_code == 0
    r = runner.invoke(app, ["eval", "measure", "--run", "m1"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "readings=2" in v and "guardrail=none" in v
    assert "valA" in r.output and "coco_map" in r.output
    anchor_args = ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "coco_map"]
    r = runner.invoke(app, anchor_args)
    assert r.exit_code == 0, r.output
    assert "key=fixed-v1/valA/coco_map/iou=50:95,max_dets=100" in _last_verdict(r.output).replace(
        '"', ""
    )
    # 3-5: `anchor` is the one eval command that took its dataset from the run rather than an
    # option, so its VERDICT never said which dataset it wrote an anchor into.
    assert "dataset=tiny" in _last_verdict(r.output)
    r = runner.invoke(app, anchor_args)
    assert r.exit_code == 1 and "replace" in _last_verdict(r.output)
    r = runner.invoke(
        app, ["eval", "measure", "--run", "m1", "--params", "iou=50", "--subsets", "valA"]
    )
    # different params -> a different anchor key, so this cell has no anchor of its own
    assert r.exit_code == 0 and "guardrail=none" in _last_verdict(r.output)
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "valA", "--json"])
    assert r.exit_code == 0
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["fields"]["cached"] == 1 and doc["result"]["readings"][0]["subset"] == "valA"
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "holdout"])
    assert r.exit_code == 1 and "no predictions" in _last_verdict(r.output)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "holdout", unseal=True).exit_code == 0
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "holdout"])
    assert r.exit_code == 1 and "SealedSubsetError" in _last_verdict(r.output)
    assert "status=FAIL" in _last_verdict(r.output)
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "holdout", "--unseal"])
    assert r.exit_code == 1 and "reason" in _last_verdict(r.output)
    assert "status=FAIL" in _last_verdict(r.output)
    unseal = ["--unseal", "--reason", "final read"]
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "holdout", *unseal])
    assert r.exit_code == 0 and "readings=1" in _last_verdict(r.output)
    assert '"caller": "mlverify eval measure"' in paths.unseal_jsonl("fixed-v1").read_text(
        encoding="utf-8"
    )
    assert (paths.measure_dir / "anchors.json").is_file()


def test_eval_measure_plugin_registers_a_contest_metric(roots, tmp_path, monkeypatch):
    """spec 13.7: a contest's official scorer reaches `mlverify eval measure` only through --plugin,
    so the wiring is pinned at the CLI level -- a throwaway module registers a metric under a
    unique name and `--metrics` must find it through the registry."""
    import sys

    from mlverify.measure.metrics import METRICS, applicable_metrics

    # Task 12 ruling 2: METRICS is process-global, so this test must leave it exactly as it
    # found it -- a leaked det metric breaks every later exact-equality assertion about it.
    before = applicable_metrics("det")
    ds, plan, _ = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    module = "myplug_cli"
    (tmp_path / f"{module}.py").write_text(
        "\n".join(
            [
                "from mlverify.measure.metrics import register_metric",
                "from mlverify.measure.schema import MetricResult",
                "",
                "",
                "class One:",
                "    name, version, tasks, defaults = 'constant_one', '1', frozenset({'det'}), {}",
                "    higher_is_better = True",
                "",
                "    def compute(self, samples, predictions, card, params):",
                "        return MetricResult(value=1.0, n=len(samples))",
                "",
                "",
                "register_metric(One())",
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        r = runner.invoke(
            app,
            [
                "eval",
                "measure",
                "--run",
                "m1",
                "--subsets",
                "valA",
                "--metrics",
                "constant_one",
                "--plugin",
                module,
            ],
        )
        assert r.exit_code == 0, r.output
        v = _last_verdict(r.output)
        assert "metrics=constant_one" in v and "readings=1" in v
    finally:
        METRICS.pop("constant_one", None)
        sys.modules.pop(module, None)
    assert applicable_metrics("det") == before
    assert not [name for name in sys.modules if name.startswith("myplug_")]


def test_eval_status_and_report_on_an_empty_measure_dir(roots, tmp_path):
    """Both commands are read-only views: with nothing measured yet they answer "nothing" at
    exit 0, and neither so much as creates the measure directory."""
    _, _, paths = seed_det(roots)
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "runs=0" in v and "preregs=0" in v and "judged=0" in v
    assert "anchors=0" in v and "orphans=" not in v
    r = runner.invoke(app, ["eval", "report", "--dataset", "tiny"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    # 3-5: `deltas=` counts judgement x subset rows; `status`'s `judged=` counts claims, and
    # one name may not mean two quantities across the machine-readable interface.
    assert "status=OK" in v and "rows=0" in v and "deltas=0" in v
    assert "judgements=" not in v
    assert not paths.measure_dir.exists()


def test_eval_report_on_a_newer_ledger_says_so(roots, tmp_path):
    """A reading row with a field this mlverify does not know is a newer mlverify's row, and the
    report says so instead of calling the ledger damaged."""
    _, _, paths = seed_det(roots)
    row = {
        "reading_id": "x",
        "ts": "2026-09-04T00:00:00.000Z",
        "run_id": "r",
        "dataset": "tiny",
        "samples_hash": "h",
        "plan_id": "fixed-v1",
        "subset": "valA",
        "metric": "accuracy",
        "metric_version": "1",
        "params": {},
        "value": 0.5,
        "per_class": None,
        "n_samples": 3,
        "prediction_sha": "s",
        "duration_s": 1.5,
    }
    paths.measure_dir.mkdir(parents=True)
    (paths.measure_dir / "readings.jsonl").write_bytes((json.dumps(row) + "\n").encode("utf-8"))
    r = runner.invoke(app, ["eval", "report", "--dataset", "tiny"])
    assert r.exit_code == 1, r.output
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "newer_format:" in v and "duration_s" in v, v


def test_eval_report_prints_a_judgement_that_has_no_readings(roots, tmp_path):
    """3-11 at the CLI: the row for a `missing_readings` judgement carries no numbers, so the
    line that prints it may not assume any -- and `--plan` must still show it, which is the
    whole point of resolving its plan from the runs it compares."""
    ds, plan, _ = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "base", "valA").exit_code == 0
    preregister = [
        "eval",
        "preregister",
        "--dataset",
        "tiny",
        "--id",
        "p1",
        "--claim",
        "a candidate nobody ever measured",
        "--component",
        "x",
        "--class",
        "model",
        "--baseline-run",
        "base",
        "--candidate-run",
        "never-run",
        "--metric",
        "coco_map",
    ]
    r = runner.invoke(app, preregister)
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["eval", "judge", "--dataset", "tiny", "--prereg", "p1"])
    assert r.exit_code == 0 and "verdict=FAIL" in _last_verdict(r.output), r.output
    for args in (["--dataset", "tiny"], ["--dataset", "tiny", "--plan", "fixed-v1"]):
        r = runner.invoke(app, ["eval", "report", *args])
        assert r.exit_code == 0, (args, r.output)
        assert "deltas=1" in _last_verdict(r.output), (args, r.output)
        assert "p1" in r.output and "(no readings)" in r.output, (args, r.output)
    r = runner.invoke(app, ["eval", "report", "--dataset", "tiny", "--plan", "other-v1"])
    assert r.exit_code == 0 and "deltas=0" in _last_verdict(r.output), r.output


def test_eval_status_and_report_refuse_a_dataset_that_does_not_exist(roots):
    """A typo'd --dataset must not read as "nothing outstanding".

    Every ledger these two views open is ``is_file()``-guarded, so an absent dataset used to
    answer ``status=OK ... preregs=0 judged=0`` -- a false all-clear from the very orphan
    detector ``status`` exists to be, and the one command a user runs to check nothing was
    forgotten. Every other eval command already refuses an unknown dataset.
    """
    seed_det(roots)
    for cmd in ("status", "report"):
        r = runner.invoke(app, ["eval", cmd, "--dataset", "ghost"])
        assert r.exit_code == 1, (cmd, r.output)
        v = _last_verdict(r.output)
        assert "status=FAIL" in v and "dataset card not found" in v, (cmd, r.output)


def test_eval_status_warns_instead_of_failing_on_an_unreadable_run_card(roots):
    """``runs/`` is shared by every dataset on the machine, so one unreadable ``run.yaml`` --
    another project's, a half-written one, a hand-edited one -- used to FAIL ``status`` for
    every dataset. It is now counted and named, and everything else the command answers
    (orphans above all) still gets answered."""
    seed_det(roots)
    assert runner.invoke(app, PREREG_BASE).exit_code == 0
    foreign = roots.data / "runs" / "foreign" / "run.yaml"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_text("not: a run card\n", encoding="utf-8", newline="\n")
    args = ["eval", "status", "--dataset", "tiny", "--max-age-hours", "0"]
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "runs=0" in v and "unreadable=1" in v and "orphans=p1" in v
    r = runner.invoke(app, [*args, "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["result"]["status"]["unreadable"] == [str(foreign)]


def test_eval_measure_and_anchor_failures_cli(roots, tmp_path):
    """Each way a user can get these two commands wrong maps to its own status and exit code."""
    ds, plan, _ = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    only_valA = ["--subsets", "valA"]
    cases = [
        (["eval", "measure", "--run", "ghost"], 1, "not_found: run not found"),
        (["eval", "measure", "--run", "m1"], 1, "no predictions"),  # valB never ingested
        (["eval", "measure", "--run", "m1", *only_valA, "--metrics", "nope"], 2, "RegistryError"),
        (
            ["eval", "measure", "--run", "m1", *only_valA, "--metrics", "accuracy"],
            1,
            "not applicable",
        ),
        (
            ["eval", "measure", "--run", "m1", *only_valA, "--params", "nms=1"],
            1,
            "no registered metric accepts params",
        ),
        (
            # Minor 7: parse_opts must name the option that was actually used, not a hardcoded
            # "--opt" -- measure/anchor expose it as --params.
            ["eval", "measure", "--run", "m1", *only_valA, "--params", "foo"],
            1,
            "--params expects key=value",
        ),
        (
            ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "nope"],
            2,
            "RegistryError",
        ),
        (
            ["eval", "anchor", "--run", "m1", "--subset", "valB", "--metric", "coco_map"],
            1,
            "no predictions",
        ),
        (
            ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "coco_map"],
            1,
            "run `mlverify eval measure` first",
        ),
    ]
    for args, code, needle in cases:
        r = runner.invoke(app, args)
        assert r.exit_code == code, (args, r.output)
        assert needle in _last_verdict(r.output), (args, r.output)


def test_eval_anchor_rejects_bad_tolerance_cli(roots, tmp_path):
    """I1: --tolerance nan/inf silently disables the guardrail (any drift compares `<= tolerance`
    as vacuously true for inf, and false for nan, which never trips it) and a negative one jams
    it (nothing is ever within tolerance). 0.0 -- exact reproduction -- must stay legal."""
    ds, plan, _ = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    assert (
        runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "valA"]).exit_code == 0
    )
    base = ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "coco_map"]
    for bad in ("nan", "inf", "-1"):
        r = runner.invoke(app, [*base, "--tolerance", bad])
        assert r.exit_code == 1, (bad, r.output)
        v = _last_verdict(r.output)
        assert "ValidationFailed" in v and bad in v, (bad, r.output)
    r = runner.invoke(app, [*base, "--tolerance", "0"])
    assert r.exit_code == 0, r.output


def test_eval_measure_with_corrupt_anchors_json_fails_located(roots, tmp_path):
    """I2: anchors.json is rewritten whole on every `mlverify eval anchor`, so a crash partway (or
    any other corruption) is a real failure mode -- it must be a located FAIL, never a bare pydantic
    error escaping as an ABORT (blanket G)."""
    ds, plan, paths = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    paths.measure_dir.mkdir(parents=True, exist_ok=True)
    (paths.measure_dir / "anchors.json").write_text(
        '{"fixed-v1/valA/coco_map/iou=50:95,max_dets=100": {"value": 1',
        encoding="utf-8",
        newline="\n",
    )
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "valA"])
    assert r.exit_code == 1, r.output
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "ValidationFailed" in v and "anchors.json" in v


def test_eval_measure_guardrail_abort_is_reported_and_writes_nothing_cli(roots, tmp_path):
    """Minor 1 / Adjudication 2: replacing the anchor run's own predictions with drifted ones
    must abort the guardrail with the anchor's reading_id named in the VERDICT reason, and the
    ledger must not grow by even the readings that were already computed before the abort."""
    ds, plan, paths = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "valA"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(
        app, ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "coco_map"]
    )
    assert r.exit_code == 0, r.output
    rows_before = ReadingsLedger(paths.measure_dir / "readings.jsonl").rows
    anchored = next(row for row in rows_before if row.subset == "valA")
    before = len(rows_before)

    sub = ds.subset("valA", plan)
    src = tmp_path / "m1-valA-drifted.jsonl"
    write_predictions(src, noisy_predictions(sub, ds.card))
    replace_args = [
        "eval",
        "ingest",
        "--run",
        "m1",
        "--dataset",
        ds.card.name,
        "--plan",
        plan.plan_id,
        "--subset",
        "valA",
        "--format",
        "jsonl",
        "--src",
        str(src),
        "--trained-on",
        "train",
        "--replace",
    ]
    assert runner.invoke(app, replace_args).exit_code == 0

    r = runner.invoke(app, ["eval", "measure", "--run", "m1", "--subsets", "valA"])
    assert r.exit_code == 2, r.output
    v = _last_verdict(r.output)
    assert "GuardrailError" in v and anchored.reading_id in v
    assert len(ReadingsLedger(paths.measure_dir / "readings.jsonl").rows) == before


def test_eval_measure_guardrail_abort_carries_machine_readable_fields_cli(roots, tmp_path):
    """Task 12 ruling 0 / spec 9: the guardrail's VERDICT carries `guardrail=`, `anchor=` and
    `got=` as fields, not only inside the prose `reason=`. A CI step that greps for a drifted
    measurement environment must not have to parse an English sentence -- and `reason=` still
    comes first, because it is what a human reads."""
    ds, plan, paths = seed_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    only_valA = ["eval", "measure", "--run", "m1", "--subsets", "valA"]
    assert runner.invoke(app, only_valA).exit_code == 0
    anchor = ["eval", "anchor", "--run", "m1", "--subset", "valA", "--metric", "coco_map"]
    assert runner.invoke(app, anchor).exit_code == 0
    anchored = next(
        r for r in ReadingsLedger(paths.measure_dir / "readings.jsonl").rows if r.subset == "valA"
    )
    src = tmp_path / "m1-valA-drifted.jsonl"
    write_predictions(src, noisy_predictions(ds.subset("valA", plan), ds.card))
    ingest(
        IngestSpec(
            run_id="m1",
            dataset=ds.card.name,
            plan_id=plan.plan_id,
            subset="valA",
            format="jsonl",
            src=src,
            trained_on=["train"],
            replace=True,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    r = runner.invoke(app, only_valA)
    assert r.exit_code == 2, r.output
    v = _last_verdict(r.output)
    assert v.startswith("VERDICT cmd=eval.measure status=ABORT reason=")
    assert f" guardrail=FAIL anchor={anchored.reading_id} got=" in v
    got = float(v.rsplit(" got=", 1)[1].split()[0])
    assert abs(got - anchored.value) > 1e-6  # the value that actually came out, not the anchor's


SIGMA_BASE = ["eval", "sigma", "--dataset", "tiny", "--plan", "fixed-v1", "--metric", "coco_map"]
PRIOR_OK = ["--prior", "0.008", "--note", "history"]


def test_eval_sigma_cli(roots):
    _, _, paths = seed_det(roots)
    prior = [*SIGMA_BASE, "--method", "prior", *PRIOR_OK]
    r = runner.invoke(app, prior)
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    # 3-5: `existing=` is a count of rows already in the ledger, spelled the way `measure`
    # spells the same idea -- `cached=` was a bool there and an int here.
    assert "status=OK" in v and "method=prior" in v and "value=0.008" in v and "existing=0" in v
    assert "cached=" not in v
    r = runner.invoke(app, prior)
    assert r.exit_code == 0, r.output
    assert "existing=1" in _last_verdict(r.output)
    # append-only: the same estimate is one row, for ever
    sigma_jsonl = paths.measure_dir / "sigma.jsonl"
    assert len(sigma_jsonl.read_text(encoding="utf-8").splitlines()) == 1
    r = runner.invoke(app, [*SIGMA_BASE, "--method", "splithalf"])
    assert r.exit_code == 1 and "at least 3 runs" in _last_verdict(r.output)
    # a sigma_p of zero makes the judge's sigma_p bar vacuous: written, but not silently
    r = runner.invoke(app, [*SIGMA_BASE, "--method", "prior", "--prior", "0", "--note", "flat"])
    assert r.exit_code == 0, r.output
    assert "status=WARN" in _last_verdict(r.output) and "value=0.0" in _last_verdict(r.output)
    # I2: duplicate subsets would make both halves the same mapping, so sigma_p = 0 looks like a
    # real, noiseless estimate instead of the degenerate input it is.
    rows_before = len(sigma_jsonl.read_text(encoding="utf-8").splitlines())
    r = runner.invoke(app, [*SIGMA_BASE, "--method", "splithalf", "--subsets", "valA,valA"])
    assert r.exit_code == 1 and "different" in _last_verdict(r.output)
    rows_after = len(sigma_jsonl.read_text(encoding="utf-8").splitlines())
    assert rows_after == rows_before  # nothing appended


def test_eval_sigma_plugin_registers_a_contest_sigma_method(roots, tmp_path, monkeypatch):
    """spec 2.1 lists the sigma_p method as an extension axis, so a contest's own estimator must
    reach `mlverify eval sigma` exactly the way a contest metric reaches `mlverify eval measure`:
    through --plugin and a public registration call, with no edit inside src/mlverify."""
    import sys

    from mlverify.measure.sigma import SIGMA_ESTIMATORS

    seed_det(roots)
    module = "myplug_sigma_cli"
    (tmp_path / f"{module}.py").write_text(
        "\n".join(
            [
                "from mlverify.measure.sigma import SigmaContext, register_sigma_method",
                "",
                "",
                "def constant_quarter(ctx: SigmaContext):",
                "    return 0.25, {'note': 'plugin', 'plan': ctx.plan.plan_id}",
                "",
                "",
                "register_sigma_method('constant_quarter', constant_quarter)",
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        r = runner.invoke(app, [*SIGMA_BASE, "--method", "constant_quarter", "--plugin", module])
        assert r.exit_code == 0, r.output
        v = _last_verdict(r.output)
        assert "status=OK" in v and "method=constant_quarter" in v and "value=0.25" in v
        # ... and the unknown-method message offers it while it is registered: the list comes
        # from the live registry, which an import-time snapshot of the built-ins never could.
        r = runner.invoke(app, [*SIGMA_BASE, "--method", "magic", "--plugin", module])
        assert r.exit_code == 1
        assert "constant_quarter" in _last_verdict(r.output)
    finally:
        SIGMA_ESTIMATORS.pop("constant_quarter", None)
        sys.modules.pop(module, None)
    assert tuple(SIGMA_ESTIMATORS) == ("splithalf", "bootstrap", "prior")


def _seed_sparse_det(roots, name="sparse", n=8):
    """A det dataset whose entire gold is one box on one sample, in a single eval subset.

    Roughly a third of the bootstrap draws of that subset therefore contain no gold box at all
    -- exactly what `coco_map` refuses ("mAP is undefined") -- while the full subset scores
    fine. This is the shape 3-3 is about: a small eval subset with many negative samples.
    """
    paths = DatasetPaths.resolve(name, data_root=roots.data, configs_root=roots.configs)
    samples = [
        Sample(
            sample_id=f"s{i:04d}",
            views=[View(path=f"s{i:04d}.jpg", width=8, height=8)],
            labels=Labels(boxes=[Box(x=1, y=1, w=2, h=2, category_id=0)] if i == 0 else []),
            label_source="gold",
        )
        for i in range(n)
    ]
    write_images(roots.data / "raw" / name, samples)
    ds = Dataset.from_parts(make_card("det", name=name, image_root=f"raw/{name}"), samples)
    ds.save(paths)
    plan = build_plan(
        ds,
        plan_id="fixed-v1",
        subsets=parse_subsets("train:train:0.0,valA:eval:1.0"),
        seed=0,
    )
    save_plan(plan, paths)
    return ds, plan, paths


def test_eval_sigma_reports_skipped_resamples_cli(roots, tmp_path):
    """3-3: a draw the metric refuses is skipped and counted, not fatal. The estimate is still
    written, but the VERDICT says how many draws it is short of and WARNs, so nobody reads it
    as a full-strength number."""
    ds, plan, paths = _seed_sparse_det(roots)
    assert ingest_perfect(roots, tmp_path, ds, plan, "m1", "valA").exit_code == 0
    r = runner.invoke(
        app,
        [
            "eval",
            "sigma",
            "--dataset",
            "sparse",
            "--plan",
            "fixed-v1",
            "--metric",
            "coco_map",
            "--method",
            "bootstrap",
            "--run",
            "m1",
            "--subsets",
            "valA",
            "--resamples",
            "20",
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "skipped=" in v
    skipped = int(v.split("skipped=")[1].split()[0])
    assert skipped > 0
    stored = json.loads((paths.measure_dir / "sigma.jsonl").read_text(encoding="utf-8"))
    assert stored["inputs"]["resamples"] == 20
    assert stored["inputs"]["skipped"] == skipped
    assert stored["inputs"]["used"] == 20 - skipped


def test_eval_sigma_method_help_does_not_hardcode_the_builtins():
    """3-15: the sigma_p method is an extension axis (`register_sigma_method`), so a help string
    listing the three built-ins is wrong for every plugin method -- it says those are the
    answers. The live registry is what answers, in the unknown-method FAIL."""
    r = runner.invoke(app, ["eval", "sigma", "--help"])
    assert r.exit_code == 0, r.output
    help_text = r.output.replace("\n", " ")
    assert "registered sigma_p method" in " ".join(help_text.split())
    # the built-in names must not be presented as the option's domain
    method_help = help_text.split("--method")[1].split("--params")[0]
    for builtin in ("splithalf", "bootstrap", "prior"):
        assert builtin not in method_help, method_help


def test_eval_sigma_failures_cli(roots):
    """Each way a user can get `eval sigma` wrong maps to its own status and exit code."""
    seed_det(roots)
    other = ["eval", "sigma", "--dataset", "tiny", "--plan", "fixed-v1"]
    cases = [
        ([*SIGMA_BASE, "--method", "prior", "--prior", "0.008"], 1, "prior needs --prior"),
        ([*SIGMA_BASE, "--method", "magic"], 1, "--method must be one of"),
        ([*SIGMA_BASE, "--method", "prior", *PRIOR_OK, "--resamples", "1"], 1, "resamples"),
        ([*SIGMA_BASE, "--method", "prior", *PRIOR_OK, "--seed", "-1"], 1, "seed"),
        ([*SIGMA_BASE, "--method", "bootstrap"], 1, "bootstrap needs --run"),
        ([*SIGMA_BASE, "--method", "bootstrap", "--run", "ghost"], 1, "not_found: run not found"),
        ([*other, "--metric", "nope", "--method", "prior", *PRIOR_OK], 2, "RegistryError"),
        (
            ["eval", "sigma", "--dataset", "tiny", "--plan", "ghost", "--metric", "coco_map"]
            + ["--method", "prior", *PRIOR_OK],
            2,
            "plan not found",
        ),
    ]
    for args, code, needle in cases:
        r = runner.invoke(app, args)
        assert r.exit_code == code, (args, r.output)
        assert needle in _last_verdict(r.output), (args, r.output)


def test_load_plugins_returns_loaded_names_and_raises_on_bad_module():
    """Ruling Task5#1: load_plugins returns the loaded module names (final signature)."""
    assert load_plugins(None) == []
    assert load_plugins(["json"]) == ["json"]
    with pytest.raises(MLverifyError, match="cannot import plugin"):
        load_plugins(["definitely_not_a_real_module_xyz"])


PREREG_BASE = [
    "eval",
    "preregister",
    "--dataset",
    "tiny",
    "--id",
    "p1",
    "--claim",
    "cand beats base",
    "--component",
    "full-coverage",
    "--class",
    "model",
    "--baseline-run",
    "base",
    "--candidate-run",
    "cand",
    "--metric",
    "coco_map",
]


def test_eval_preregister_and_judge_cli(roots, tmp_path):
    ds, plan, _ = seed_det(roots, n=60)
    # each eval subset holds 6 samples: base leaves 4 of them unpredicted, cand covers all 6
    for run_id, drop in (("base", 4), ("cand", 0)):
        for subset in ("valA", "valB"):
            r = ingest_perfect(roots, tmp_path, ds, plan, run_id, subset, drop=drop)
            assert r.exit_code == 0, r.output
    assert runner.invoke(app, ["eval", "measure", "--run", "base"]).exit_code == 0
    args = PREREG_BASE
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    assert "prereg=p1" in _last_verdict(r.output)
    assert (roots.configs / "datasets" / "tiny" / "prereg" / "p1.yaml").is_file()
    r = runner.invoke(app, ["eval", "judge", "--dataset", "tiny", "--prereg", "p1"])
    assert r.exit_code == 0 and "verdict=FAIL" in _last_verdict(r.output)  # cand not measured yet
    assert "missing_readings" in r.output
    # the verdict is data, not a tool status -- until --strict says otherwise
    r = runner.invoke(app, ["eval", "judge", "--dataset", "tiny", "--prereg", "p1", "--strict"])
    assert r.exit_code == 1 and "verdict=FAIL" in _last_verdict(r.output)
    assert runner.invoke(app, ["eval", "measure", "--run", "cand"]).exit_code == 0
    judge_args = ["eval", "judge", "--dataset", "tiny", "--prereg", "p1", "--resamples", "30"]
    r = runner.invoke(app, judge_args)
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "verdict=PASS" in v and "bases_positive=2" in v
    r = runner.invoke(app, [*args[:4], "--id", "p2", *args[6:]])  # same candidate, now measured
    assert r.exit_code == 1 and "already_measured" in _last_verdict(r.output)
    r = runner.invoke(app, ["eval", "judge", "--dataset", "tiny", "--prereg", "p404", "--strict"])
    assert r.exit_code == 1 and "not_found: pre-registration" in _last_verdict(r.output)
    assert "prereg=p404" in _last_verdict(r.output)
    # --json puts the judgement on stdout and the VERDICT on stderr
    r = runner.invoke(app, [*judge_args, "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    judgement = doc["result"]["judgement"]
    assert judgement["verdict"] == "PASS" and judgement["higher_is_better"] is True
    assert set(judgement["per_subset"]) == {"valA", "valB"}
    assert "VERDICT" not in r.stdout and "VERDICT cmd=eval.judge" in r.stderr


def test_judge_and_status_lines_show_scores_without_float_noise():
    """The lines for a person round scores to four significant digits; the readings,
    judgements and --json keep the full values."""
    s = SubsetJudgement(
        baseline=0.6833333333333333,
        candidate=0.7333333333333333,
        delta=0.04999999999999993,
        se=0.083,
        t=0.6,
        n=60,
    )
    assert _judge_lines({"valA": s}) == [
        "      valA  baseline=0.6833 candidate=0.7333 delta=0.05 t=0.60"
    ]
    row = {"prereg_id": "p1", "subset": "valA", "delta": 0.19999999999999996, "t": 2.98}
    assert _delta_line({**row, "verdict": "PASS"}).endswith("valA delta=0.2 t=2.98 PASS")
    # below 10,000 a metric keeps its integer part, and a tiny difference keeps its digits
    big = SubsetJudgement(baseline=812.25, candidate=811.0, delta=-1.25, se=0.5, t=-2.5, n=9)
    assert "baseline=812.2 candidate=811 delta=-1.25" in _judge_lines({"valB": big})[0]
    tiny = {**row, "delta": 0.00012345678, "verdict": "FAIL"}
    assert "delta=0.0001235 " in _delta_line(tiny)


def test_eval_judge_refuses_another_seed_for_a_judged_claim_cli(roots, tmp_path):
    """ruling 3: a claim judged on some readings is judged again with the same bootstrap."""
    ds, plan, _ = seed_det(roots, n=60)
    for run_id, drop in (("base", 4), ("cand", 0)):
        for subset in ("valA", "valB"):
            r = ingest_perfect(roots, tmp_path, ds, plan, run_id, subset, drop=drop)
            assert r.exit_code == 0, r.output
    assert runner.invoke(app, ["eval", "measure", "--run", "base"]).exit_code == 0
    assert runner.invoke(app, PREREG_BASE).exit_code == 0
    assert runner.invoke(app, ["eval", "measure", "--run", "cand"]).exit_code == 0
    judge_args = ["eval", "judge", "--dataset", "tiny", "--prereg", "p1", "--resamples", "30"]
    r = runner.invoke(app, judge_args)
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, [*judge_args, "--seed", "1"])
    assert r.exit_code == 1, r.output
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "already_judged:" in v


def test_eval_preregister_and_judge_failures_cli(roots, tmp_path):
    """Each way a user can get these two commands wrong maps to its own status and exit code."""
    ds, plan, _ = seed_det(roots, n=40)
    assert ingest_perfect(roots, tmp_path, ds, plan, "base", "valA").exit_code == 0
    assert runner.invoke(app, PREREG_BASE).exit_code == 0
    other_id = [*PREREG_BASE[:4], "--id", "p9", *PREREG_BASE[6:]]
    judge = ["eval", "judge", "--dataset", "tiny", "--prereg", "p1"]
    cases = [
        (PREREG_BASE, 1, "already exists"),
        ([*other_id[:10], "--class", "bogus", *other_id[12:]], 1, "--class must be one of"),
        ([*other_id, "--subsets", ""], 1, "no subsets"),
        # Minor 1: "valA,valA" must not silently become a permanent, confusing FAIL.
        ([*other_id, "--subsets", "valA,valA"], 1, "duplicate subsets"),
        ([*other_id, "--metric", "accuracy"], 1, "not applicable"),
        ([*other_id, "--metric", "nope"], 2, "RegistryError"),
        ([*other_id, "--params", "foo"], 1, "--params expects key=value"),
        # Minor 6: the class name alone doesn't say WHICH validation failed. nan fails the
        # `> 0` bound (every comparison with nan is False); +inf clears it and is caught by the
        # finiteness check behind it.
        ([*other_id, "--sigma-ratio", "nan"], 1, "greater than 0"),
        ([*other_id, "--sigma-ratio", "inf"], 1, "must be finite"),
        ([*other_id, "--t-min", "inf"], 1, "must be finite"),
        # 3-10: a threshold nothing can fail is decoration, not a pre-registered bar.
        ([*other_id, "--sigma-ratio", "0"], 1, "greater than 0"),
        ([*other_id, "--min-bases", "0"], 1, "greater than or equal to 1"),
        ([*other_id, "--t-min", "-1"], 1, "greater than or equal to 0"),
        (judge + ["--seed", "-1"], 1, "seed"),
        (judge + ["--resamples", "1"], 1, "resamples"),
        (["eval", "judge", "--dataset", "tiny", "--prereg", "ghost"], 1, "not_found: pre-reg"),
    ]
    for args, code, needle in cases:
        r = runner.invoke(app, args)
        assert r.exit_code == code, (args, r.output)
        assert needle in _last_verdict(r.output), (args, r.output)
    assert sorted(p.name for p in (roots.configs / "datasets" / "tiny" / "prereg").iterdir()) == [
        "p1.yaml"
    ]


def test_eval_judge_unseal_and_reason_cli(roots, tmp_path):
    """Task 12 ruling 0c: `judge` gains --unseal/--reason exactly like `measure`, so a claim on
    a sealed subset that was legitimately measured with --unseal --reason is judgeable."""
    # n=150 (not the usual 60): holdout needs enough samples that a bootstrap resample cannot
    # land entirely on its handful of gold-box-free samples (coco_map's own "undefined" guard),
    # which a tiny 6-sample holdout hits often enough to make this test flaky/failing.
    ds, plan, paths = seed_det(roots, n=150)
    for run_id, drop in (("base", 13), ("cand", 0)):
        r = ingest_perfect(roots, tmp_path, ds, plan, run_id, "holdout", drop=drop, unseal=True)
        assert r.exit_code == 0, r.output
    measure_holdout = ["--subsets", "holdout", "--unseal", "--reason", "fixture"]
    assert runner.invoke(app, ["eval", "measure", "--run", "base", *measure_holdout]).exit_code == 0
    # pre-register BEFORE the candidate is measured (Task 11 ruling 1): only the baseline may
    # already have a reading.
    args = [
        *PREREG_BASE[:4],
        "--id",
        "psealed",
        *PREREG_BASE[6:],
        "--subsets",
        "holdout",
        "--min-bases",
        "1",
    ]
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    assert runner.invoke(app, ["eval", "measure", "--run", "cand", *measure_holdout]).exit_code == 0
    unseal_log = paths.unseal_jsonl("fixed-v1")
    before = unseal_log.read_text(encoding="utf-8").splitlines()
    r = runner.invoke(
        app, ["eval", "judge", "--dataset", "tiny", "--prereg", "psealed", "--resamples", "30"]
    )
    assert r.exit_code == 1 and "SealedSubsetError" in _last_verdict(r.output)
    assert "status=FAIL" in _last_verdict(r.output)
    r = runner.invoke(
        app,
        [
            "eval",
            "judge",
            "--dataset",
            "tiny",
            "--prereg",
            "psealed",
            "--resamples",
            "30",
            "--unseal",
            "--reason",
            "final read",
        ],
    )
    assert r.exit_code == 0, r.output
    assert "verdict=PASS" in _last_verdict(r.output)
    after = unseal_log.read_text(encoding="utf-8").splitlines()
    assert len(after) == len(before) + 1 and '"caller": "mlverify eval judge"' in after[-1]


def test_eval_status_warns_about_an_orphan_prereg_and_shows_sigma_cli(roots):
    """spec 13.6: a claim that was written down and then abandoned must be visible.
    `--max-age-hours 0` makes every unjudged claim overdue, so the WARN is reachable without
    waiting two days for the fixture to age."""
    seed_det(roots)
    assert runner.invoke(app, PREREG_BASE).exit_code == 0
    assert runner.invoke(app, [*SIGMA_BASE, "--method", "prior", *PRIOR_OK]).exit_code == 0
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny", "--max-age-hours", "0"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "orphans=p1" in v and "preregs=1" in v and "judged=0" in v
    assert "sigma[coco_map/prior]=0.008" in v
    assert "orphan pre-registration" in r.output
    # ... and the same claim is not overdue under the default 48h window
    v = _last_verdict(runner.invoke(app, ["eval", "status", "--dataset", "tiny"]).output)
    assert "status=OK" in v and "orphans=" not in v


def test_eval_status_counts_foreign_judgements(roots):
    """A row made under another checkout's claim text of the same id is not this root's
    judgement: it is counted aside, and it neither judges the claim nor changes the status."""
    _, _, paths = seed_det(roots)
    assert runner.invoke(app, PREREG_BASE).exit_code == 0
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    assert r.exit_code == 0 and "foreign_judgements=" not in _last_verdict(r.output)
    foreign = {
        "prereg_id": "p1",
        "ts": stamp(),
        "baseline_run": "base",
        "candidate_run": "cand",
        "metric": "coco_map",
        "metric_version": "1",
        "params": {},
        "higher_is_better": True,
        "per_subset": {},
        "bases_positive": 2,
        "sigma_p": None,
        "verdict": "PASS",
        "reasons": [],
        "reading_ids": [],
        "bootstrap": {"resamples": 30, "seed": 0},
        "prereg_sha256": "0" * 64,
        "t_min": 0.0,
        "min_bases": 1,
        "plan_id": "fixed-v1",
    }
    paths.measure_dir.mkdir(parents=True, exist_ok=True)
    (paths.measure_dir / "judgements.jsonl").write_bytes((json.dumps(foreign) + "\n").encode())
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "foreign_judgements=1" in v and "judged=0" in v
    assert "1 judgement row(s) were made under another claim text and are not counted" in r.output


def _verdict(output: str) -> str:
    lines = [line for line in output.splitlines() if line.startswith("VERDICT ")]
    assert lines, output
    return lines[-1]


def test_ingest_receipt_binds_and_refuses_the_wrong_run(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)

    def receipt(run_id):
        with DatasetAccess.open(
            "tiny",
            "fixed-v1",
            subsets={"train"},
            purpose="train",
            run_id=run_id,
            data_root=roots.data,
            configs_root=roots.configs,
        ) as access:
            list(access.iter("train"))
        return access.receipt_id

    src = tmp_path / "again.jsonl"
    write_predictions(src, perfect_predictions(ds.subset("valA", plan), ds.card))
    base = [
        "eval",
        "ingest",
        "--run",
        "perfect",
        "--dataset",
        "tiny",
        "--plan",
        "fixed-v1",
        "--subset",
        "valA",
        "--format",
        "jsonl",
        "--src",
        str(src),
        "--replace",
    ]
    r = runner.invoke(app, [*base, "--receipt", receipt("perfect")])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "receipts=1" in v and "provenance=receipt" in v
    r = runner.invoke(app, [*base, "--receipt", receipt("noisy")])
    assert r.exit_code == 1 and "mismatch: receipt" in _verdict(r.output)
    r = runner.invoke(app, ["eval", "measure", "--run", "perfect"])
    assert (
        r.exit_code == 0
        and "provenance=receipt" in _verdict(r.output)
        and "observed=train" in _verdict(r.output)
    )
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "receipt_runs=1" in v and "declared_runs=1" in v
    assert "perfect: provenance=receipt observed=train" in r.output
    r = runner.invoke(app, ["eval", "report", "--dataset", "tiny"])
    assert r.exit_code == 0 and "receipt" in r.output


def test_eval_status_warns_when_a_fused_runs_member_cannot_be_read(roots, tmp_path):
    """A fused run naming a member that no longer exists makes `provenance()` raise -- correctly,
    since measure / judge / stage must still FAIL on a broken fusion. `eval status` is a
    read-only view over every run in the dataset, so it must survive that one broken fused run
    the same way it already survives an unreadable run card: WARN and name it, never abort."""
    ds, _, _ = det_with_runs(roots, tmp_path, n=40)
    save_run(
        roots.data,
        RunCard(
            run_id="fused",
            dataset="tiny",
            samples_hash=ds.card.samples_hash,
            plan_id="fixed-v1",
            trained_on=["train"],
            source=RunSource(framework=FUSE_FRAMEWORK),
            created_at=stamp(),
        ),
    )
    write_record(
        roots.data,
        "fused",
        FuseRecord(
            run_id="fused",
            recipe_id="r1",
            recipe_sha256="a" * 64,
            method="mean",
            method_version="1",
            params={},
            members=[
                MemberRecord(run="perfect", weight=1.0, trained_on=["train"]),
                MemberRecord(run="gone", weight=1.0, trained_on=["train"]),
            ],
            mlverify_version="0",
        ),
    )
    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    assert r.exit_code == 0, r.output
    v = _verdict(r.output)
    assert "status=WARN" in v and "provenance_failed=1" in v
    assert "provenance unavailable for run fused:" in r.output
    # spec 2026-10-31 §5.8: every run's code, in the text as in --json, this one's included.
    (line,) = [x for x in r.output.splitlines() if "provenance unavailable for run fused:" in x]
    assert line.endswith(" code=declared"), line


def test_measure_verdict_prints_identity(roots, tmp_path):
    det_with_runs(roots, tmp_path, n=40)
    r = runner.invoke(app, ["eval", "measure", "--run", "perfect"])
    assert r.exit_code == 0 and "identity=source_audit" in _verdict(r.output)
    shutil.rmtree(roots.data / "artifacts" / "source_audit")
    r = runner.invoke(app, ["eval", "measure", "--run", "perfect"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v
    assert "identity=full_hash" in v and "source_audit=missing" in v


def test_eval_status_lists_each_runs_code(roots, tmp_path):
    """spec 2026-10-31 §5.8: each run's code grade is on its line and in `--json`; the VERDICT
    names the same fields it did before (the grade is per run, not a count)."""
    ds, plan, _ = det_with_runs(roots, tmp_path, n=40)
    src = tmp_path / "code"
    src.mkdir()
    (src / "train.py").write_bytes(b"x = 1" + bytes([10]))
    snapshot_id = write_snapshot(
        roots.data, scan_root(src, kind="dir", keep="capped"), command="test.status"
    ).snapshot_id
    preds = tmp_path / "ext-valA.jsonl"
    write_predictions(preds, perfect_predictions(ds.subset("valA", plan), ds.card))
    args = ["eval", "ingest", "--run", "ext", "--dataset", "tiny", "--plan", "fixed-v1"]
    args += ["--subset", "valA", "--format", "jsonl", "--src", str(preds)]
    args += ["--trained-on", "train", "--code", f"cwd={snapshot_id}"]
    r = runner.invoke(app, args)
    assert r.exit_code == 0 and "code=snapshot" in _verdict(r.output), r.output

    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny"])
    assert r.exit_code == 0, r.output
    run_lines = [line for line in r.output.splitlines() if " provenance=" in line]
    lines = {line.split(":", 1)[0]: line for line in run_lines}
    assert lines["ext"].endswith(" code=snapshot")
    assert lines["perfect"].endswith(" code=declared") and lines["noisy"].endswith(" code=declared")
    names = [token.split("=", 1)[0] for token in _verdict(r.output).split()[1:]]
    assert names == [
        "cmd",
        "status",
        "dataset",
        "runs",
        "preregs",
        "judged",
        "anchors",
        "receipt_runs",
        "export_runs",
        "declared_runs",
    ]

    r = runner.invoke(app, ["eval", "status", "--dataset", "tiny", "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(r.stdout)
    assert doc["result"]["status"]["code"] == {
        "ext": "snapshot",
        "noisy": "declared",
        "perfect": "declared",
    }
    assert "code" not in doc["fields"] and "code_runs" not in doc["fields"]
