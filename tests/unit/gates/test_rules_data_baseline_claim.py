"""Gates 1 to 3 of `mlverify next`: the data, baseline and claim rules."""

from __future__ import annotations

from dataclasses import replace

from mlverify.gates.rules_eval import baseline_items, baseline_of, claim_items, data_items
from mlverify.measure.anchors import anchor_key, set_anchor
from mlverify.measure.metrics import params_key
from mlverify.measure.schema import Anchor

from .builders import (
    TS,
    add_predictions,
    inputs_for,
    paths_of,
    write_audit,
    write_dataset,
    write_judgement,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
    write_train_run,
)


def _anchor(paths, reading, subset="valA", metric="accuracy", plan_id="fixed-v1") -> None:
    key = anchor_key(plan_id, subset, metric, params_key(reading.params))
    anchor = Anchor(
        run_id=reading.run_id,
        reading_id=reading.reading_id,
        value=reading.value,
        tolerance=0.01,
        set_at=TS,
    )
    set_anchor(paths, key, anchor)


def _anchored_baseline(roots, paths) -> None:
    write_run(roots, "baseline")
    _anchor(paths, write_reading(paths, "baseline", "valA"))


def test_a_fresh_dataset_asks_for_the_audit_then_the_split(roots):
    paths = paths_of(roots, "demo")
    write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    items = data_items(inputs_for(roots))
    assert [i.step for i in items] == ["audit", "split"]
    assert items[0].command == "mlverify data audit --name demo --against <test-dataset>"


def test_the_audit_names_the_test_dataset_when_it_is_known(roots):
    paths = write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    write_profile(roots, "demo-test", eval_dataset="demo")
    items = data_items(inputs_for(roots))
    assert items[0].command == "mlverify data audit --name demo --against demo-test"


def test_after_the_audit_only_the_split_is_left(roots):
    paths = write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    write_audit(paths)
    items = data_items(inputs_for(roots))
    assert [i.step for i in items] == ["split"]
    assert "--group-from-audit" not in items[0].command


def test_duplicate_groups_add_group_from_audit(roots):
    paths = write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    write_audit(paths, groups={"a": "g1"})
    items = data_items(inputs_for(roots))
    assert items[0].command.endswith(" --group-from-audit")


def test_a_plan_closes_gate_1(roots):
    write_dataset(roots)
    assert data_items(inputs_for(roots)) == []


def test_no_run_yet_asks_for_an_ingest(roots):
    write_dataset(roots)
    (item,) = baseline_items(inputs_for(roots))
    assert item.step == "baseline"
    for part in ("--plan fixed-v1", "--subset valA", "--trained-on train"):
        assert part in item.command
    assert "valA" in item.why and "valB" in item.why


def test_the_earliest_run_is_measured_as_the_baseline(roots):
    write_dataset(roots)
    write_run(roots, "late", created_at="2026-11-03T00:00:00.000Z")
    write_run(roots, "early", created_at="2026-11-02T00:00:00.000Z")
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run early"


def test_a_train_run_card_is_ingested_before_it_is_measured(roots):
    write_dataset(roots)
    write_train_run(roots, "trained")
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == (
        "mlverify eval ingest --run trained --dataset demo --plan fixed-v1 --subset valA "
        "--format <format> --src <predictions>"
    )
    assert "valA" in item.why
    add_predictions(roots, "trained", "valA")
    (item,) = baseline_items(inputs_for(roots))
    assert "--subset valB " in item.command
    add_predictions(roots, "trained", "valB")
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run trained"


def test_a_run_that_trained_on_an_eval_subset_needs_no_predictions_there(roots):
    write_dataset(roots)
    write_run(roots, "r", trained_on=("train", "valA"), predictions=("valB",))
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run r"


def test_a_measured_baseline_is_anchored_next(roots):
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_reading(paths, "baseline", "valA")
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == "mlverify eval anchor --run baseline --subset valA --metric accuracy"


def test_the_baseline_is_the_first_anchor_not_an_earlier_reading(roots):
    paths = write_dataset(roots)
    write_run(roots, "early")
    write_run(roots, "anchored")
    write_reading(paths, "early", "valA", ts="2026-10-01T00:00:00.000Z", metric="macro_f1")
    _anchor(paths, write_reading(paths, "anchored", "valA", ts=TS))
    assert baseline_of(inputs_for(roots)) == ("anchored", "accuracy")


def test_the_anchor_command_carries_the_readings_params(roots, param_metric):
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_reading(paths, "baseline", "valA", metric=param_metric, params={"k": "3"})
    (item,) = baseline_items(inputs_for(roots))
    assert item.command == (
        f"mlverify eval anchor --run baseline --subset valA --metric {param_metric} --params k=3"
    )


def test_an_anchor_closes_gate_2(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    assert baseline_items(inputs_for(roots)) == []


def test_an_unmeasured_unclaimed_run_needs_a_claim_first(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate", created_at="2026-11-02T00:00:00.000Z")
    (item,) = claim_items(inputs_for(roots))
    assert item.step == "claim"
    assert item.subject == "candidate"
    for part in (
        "--baseline-run baseline",
        "--candidate-run candidate",
        "--metric accuracy",
        "--subsets valA,valB",
    ):
        assert part in item.command


def test_a_plan_with_one_eval_subset_gets_min_bases_1_in_the_suggested_claim(roots):
    """The default of 2 asks for more bases than such a claim names, which is refused."""
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate", created_at="2026-11-02T00:00:00.000Z")
    inputs = inputs_for(roots)
    assert "--min-bases" not in claim_items(inputs)[0].command
    kept = [s for s in inputs.plan.subsets if s.name != "valB"]
    (item,) = claim_items(replace(inputs, plan=inputs.plan.model_copy(update={"subsets": kept})))
    assert item.command.endswith("--subsets valA --min-bases 1")


def test_with_no_claim_and_no_new_run_the_next_claim_is_asked_for(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    (item,) = claim_items(inputs_for(roots))
    assert item.step == "claim"
    assert item.subject == "demo"
    assert "--candidate-run <candidate-run>" in item.command


def test_after_every_claim_failed_a_new_claim_is_asked_for(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate", created_at="2026-11-02T00:00:00.000Z")
    write_reading(paths, "candidate", "valA")
    write_prereg(paths, "c1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "c1", "FAIL")
    (item,) = claim_items(inputs_for(roots))
    assert item.step == "claim"
    assert item.subject == "demo"


def test_a_passed_claim_asks_for_no_new_claim(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate", created_at="2026-11-02T00:00:00.000Z")
    write_reading(paths, "candidate", "valA")
    write_prereg(paths, "c1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "c1", "PASS")
    assert claim_items(inputs_for(roots)) == []


def test_plugins_are_passed_on_to_eval_commands(roots):
    paths = write_dataset(roots)
    suffix = " --plugin projects.x.metrics"

    def _inputs():
        return replace(inputs_for(roots), plugins=("projects.x.metrics",))

    (ingest,) = baseline_items(_inputs())
    assert ingest.command.endswith(suffix)
    write_run(roots, "baseline")
    (measure,) = baseline_items(_inputs())
    assert measure.command.endswith(suffix)
    reading = write_reading(paths, "baseline", "valA")
    (anchor,) = baseline_items(_inputs())
    assert anchor.command.endswith(suffix)
    _anchor(paths, reading)
    (claim,) = claim_items(_inputs())
    assert claim.command.endswith(suffix)


def test_gates_2_and_3_wait_for_their_prerequisites(roots):
    paths = write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    x = inputs_for(roots)
    assert baseline_items(x) == []
    assert claim_items(x) == []
