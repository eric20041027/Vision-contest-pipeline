"""status / report: read-only views over the ledgers, and the --plugin loader they share."""

import sys
from datetime import timedelta

import pytest

from helpers import det_with_runs, make_label_set, perfect_predictions
from mlverify.core.errors import MLverifyError
from mlverify.core.time import parse_stamp, stamp
from mlverify.data.access.access import DatasetAccess
from mlverify.fuse.build import write_record
from mlverify.fuse.schema import FuseRecord, MemberRecord
from mlverify.measure.ingest import IngestSpec, ingest
from mlverify.measure.judge import JudgeSpec, judge_prereg
from mlverify.measure.ledger import ReadingsLedger
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.metrics import METRICS, applicable_metrics
from mlverify.measure.plugins import load_plugins
from mlverify.measure.predictions import write_predictions
from mlverify.measure.prereg import create_prereg, prereg_time
from mlverify.measure.provenance import attach_receipts
from mlverify.measure.report import last_vs_last, report_rows, status
from mlverify.measure.runs import FUSE_FRAMEWORK, load_run, save_run
from mlverify.measure.schema import PreRegistration, RunCard, RunSource
from mlverify.measure.sigma import SigmaSpec, estimate_sigma_result

# ruling 2: a distinct module name per plugin test, so a leaked det metric from one cannot
# break the other's (or Task 6/7's) exact-equality applicable_metrics("det") assertions.
PLUGIN = "myplug_report"
PLUGIN_SOURCE = "\n".join(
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
)


def _measure(roots, run_id: str) -> None:
    measure_run(MeasureSpec(run_id=run_id, data_root=roots.data, configs_root=roots.configs))


def _judge(roots, prereg_id: str, *, resamples: int):
    return judge_prereg(
        JudgeSpec(
            dataset="tiny",
            prereg_id=prereg_id,
            resamples=resamples,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )


def test_status_orphans_and_report(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    empty = status(paths)
    assert (empty.orphans, empty.preregs, empty.judged, empty.anchors, empty.runs) == (
        [],
        0,
        0,
        0,
        2,
    )
    pr = PreRegistration(
        prereg_id="p1",
        claim="c",
        component="x",
        component_class="model",
        baseline_run="perfect",
        candidate_run="noisy",
        metric="coco_map",
        subsets=["valA", "valB"],
        created_at="2026-09-01T00:00:00.000Z",
    )
    create_prereg(paths, pr, ReadingsLedger(paths.measure_dir / "readings.jsonl"))
    # The age of a claim is measured from the moment it became BINDING -- the prereg log's own
    # clock (Task 11 ruling 5) -- never from the caller-supplied created_at in the yaml.
    logged = parse_stamp(prereg_time(paths, "p1"))
    late, early = stamp(logged + timedelta(hours=49)), stamp(logged + timedelta(hours=47))
    st = status(paths, max_age_hours=48, now=late)
    assert st.orphans == ["p1"] and st.preregs == 1
    assert status(paths, max_age_hours=48, now=early).orphans == []
    _measure(roots, "noisy")
    judge_prereg(
        JudgeSpec(
            dataset="tiny",
            prereg_id="p1",
            resamples=20,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    st = status(paths, max_age_hours=48, now=late)
    assert st.orphans == [] and st.judged == 1
    rows = report_rows(paths)
    assert {(r["run_id"], r["subset"]) for r in rows} == {
        ("perfect", "valA"),
        ("perfect", "valB"),
        ("noisy", "valA"),
        ("noisy", "valB"),
    }
    assert report_rows(paths, metric="accuracy") == []
    assert report_rows(paths, plan_id="other-v1") == []
    lvl = last_vs_last(paths)
    assert len(lvl) == 2 and {r["subset"] for r in lvl} == {"valA", "valB"}
    assert all(r["verdict"] == "FAIL" and r["delta"] < 0 for r in lvl)


def test_report_keeps_only_the_newest_judgement_per_claim_and_filters_it(roots, tmp_path):
    """spec 6: one row per claim per subset, last-vs-last.

    A claim judged twice must not appear twice: the older row would sit beside the newer one
    carrying a verdict that no longer holds, and a reader has no way to tell which is current.
    And ``--metric`` / ``--plan`` must reach the judgement half exactly as they reach the
    readings half, or a filtered report answers about one metric in its top table and about
    every metric in its bottom one.
    """
    _, _, paths = det_with_runs(roots, tmp_path, n=60)
    create_prereg(
        paths,
        PreRegistration(
            prereg_id="p1",
            claim="perfect beats noisy",
            component="x",
            # a tuning claim cannot pass without a sigma_p, so the same claim decides
            # differently before and after one is estimated -- a real verdict flip, not a
            # bootstrap coincidence.
            component_class="tuning",
            baseline_run="noisy",
            candidate_run="perfect",
            metric="coco_map",
            sigma_method="prior",
            subsets=["valA", "valB"],
            created_at="2026-09-01T00:00:00.000Z",
        ),
        ReadingsLedger(paths.measure_dir / "readings.jsonl"),
    )
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    first = _judge(roots, "p1", resamples=20)
    assert first.verdict == "FAIL" and "no_sigma" in first.reasons
    estimate_sigma_result(
        SigmaSpec(
            dataset="tiny",
            plan_id="fixed-v1",
            metric="coco_map",
            method="prior",
            prior=0.001,
            note="history",
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    # the same bootstrap as the first judgement: the same readings may not be re-judged with
    # another one (already_judged:), and the flip here comes from sigma_p alone.
    second = _judge(roots, "p1", resamples=20)
    assert second.verdict == "PASS"
    lvl = last_vs_last(paths)
    assert len(lvl) == 2  # one row per subset for the one claim, not two judgements' worth
    assert {(r["subset"], r["verdict"], r["t"]) for r in lvl} == {
        (name, "PASS", s.t) for name, s in second.per_subset.items()
    }
    assert last_vs_last(paths, plan_id="fixed-v1") == lvl
    assert last_vs_last(paths, metric="accuracy") == []
    assert last_vs_last(paths, plan_id="other-v1") == []


def test_report_shows_a_judgement_that_has_no_readings(roots, tmp_path):
    """3-11: a claim judged FAIL for want of readings names no reading, so it used to have no
    plan either -- and `--plan` dropped exactly the judgements a reader most needs to see. The
    runs the judgement compares still say which plan they were made under, so it counts there.
    """
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(
        paths,
        PreRegistration(
            prereg_id="unmeasured",
            claim="noisy beats perfect",
            component="x",
            component_class="model",
            baseline_run="perfect",
            candidate_run="noisy",
            metric="coco_map",
            subsets=["valA", "valB"],
            created_at="2026-09-01T00:00:00.000Z",
        ),
        ReadingsLedger(paths.measure_dir / "readings.jsonl"),
    )
    _measure(roots, "perfect")  # the baseline only: the candidate is never measured
    judgement = _judge(roots, "unmeasured", resamples=20)
    assert judgement.verdict == "FAIL" and not judgement.per_subset
    assert any(r.startswith("missing_readings") for r in judgement.reasons)
    assert judgement.reading_ids == []

    rows = last_vs_last(paths)
    assert [r["prereg_id"] for r in rows] == ["unmeasured"]
    assert rows[0]["subset"] is None and rows[0]["delta"] is None and rows[0]["verdict"] == "FAIL"
    # The point of the item: the plan filter must not hide it.
    assert last_vs_last(paths, plan_id="fixed-v1") == rows
    assert last_vs_last(paths, plan_id="other-v1") == []
    assert last_vs_last(paths, metric="accuracy") == []

    # An unreadable run card contributes no plan rather than taking the view down with it (the
    # same discipline `status` keeps for `runs=`): the judgement then matches no --plan, and an
    # unfiltered report still shows it.
    for run_id in ("perfect", "noisy"):
        (paths.runs_dir / run_id / "run.yaml").write_text("card: [broken", encoding="utf-8")
    assert last_vs_last(paths, plan_id="fixed-v1") == []
    assert last_vs_last(paths) == rows


def test_status_reports_the_latest_sigma_per_metric_and_method(roots, tmp_path):
    """Two estimates of the same metric/method: the newest is the one a judge would use, so it
    is the one status shows."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    assert status(paths).sigma == {}
    for prior in (0.008, 0.012):
        estimate_sigma_result(
            SigmaSpec(
                dataset="tiny",
                plan_id="fixed-v1",
                metric="coco_map",
                method="prior",
                prior=prior,
                note="history",
                data_root=roots.data,
                configs_root=roots.configs,
            )
        )
    assert status(paths).sigma == {"coco_map/prior": 0.012}


def test_load_plugins(tmp_path, monkeypatch):
    before = applicable_metrics("det")
    (tmp_path / f"{PLUGIN}.py").write_text(PLUGIN_SOURCE, encoding="utf-8", newline="\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        assert load_plugins([PLUGIN]) == [PLUGIN]
        assert "constant_one" in METRICS and "constant_one" in applicable_metrics("det")
        with pytest.raises(MLverifyError, match="cannot import plugin"):
            load_plugins(["definitely_missing_module"])
        assert load_plugins(None) == []
    finally:
        # ruling 2: METRICS and sys.modules are process-global; a leaked entry would break every
        # later exact-equality assertion about the registry for the rest of the session.
        METRICS.pop("constant_one", None)
        sys.modules.pop(PLUGIN, None)
    assert applicable_metrics("det") == before
    assert not [name for name in sys.modules if name.startswith("myplug_")]


def test_status_and_report_show_provenance(roots, tmp_path):
    _, plan, paths = det_with_runs(roots, tmp_path, n=40)
    with DatasetAccess.open(
        "tiny",
        "fixed-v1",
        subsets={"train"},
        purpose="train",
        run_id="perfect",
        data_root=roots.data,
        configs_root=roots.configs,
    ) as access:
        list(access.iter("train"))
    card = attach_receipts(
        load_run(roots.data, "perfect"), [access.receipt_id], data_root=roots.data
    )
    save_run(roots.data, card)
    measure_run(MeasureSpec(run_id="perfect", data_root=roots.data, configs_root=roots.configs))
    st = status(paths)
    assert st.provenance == {"noisy": "declared", "perfect": "receipt"}
    assert st.observed == {"noisy": [], "perfect": ["train"]}
    rows = report_rows(paths)
    assert {r["run_id"]: r["provenance"] for r in rows} == {"perfect": "receipt"}


def test_status_survives_a_fused_run_whose_member_cannot_be_read(roots, tmp_path):
    """A fused run's provenance is computed from its members (spec 7.2's `_fused`), so a member
    that later goes missing makes `provenance()` raise -- correctly, since measure / judge /
    stage must still FAIL on a broken fusion. But `status` is a read-only view over every run,
    the same way `runs_for` already survives an unreadable run card: one broken fused run must
    not abort the whole answer, only be named as unavailable."""
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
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
    st = status(paths)
    assert st.runs == 3
    assert "fused" not in st.provenance
    assert st.provenance_failed.keys() == {"fused"}
    assert st.provenance_failed["fused"].startswith("ValidationFailed")
    assert "noisy" in st.provenance and "perfect" in st.provenance


def test_eval_status_names_each_runs_labels(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=20)
    make_label_set(roots, tmp_path, plan)
    src = tmp_path / "labelled.jsonl"
    write_predictions(src, perfect_predictions(ds.subset("valA", plan), ds.card))
    ingest(
        IngestSpec(
            run_id="labelled",
            dataset="tiny",
            plan_id="fixed-v1",
            subset="valA",
            format="jsonl",
            src=src,
            trained_on=["train"],
            labels=["pseudo-v1"],
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    st = status(paths)
    assert st.labels == {"labelled": "pseudo-v1", "noisy": "dataset", "perfect": "dataset"}
