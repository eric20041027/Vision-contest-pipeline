"""Gate 4 of `vcp next`: judge, then stage."""

from __future__ import annotations

from dataclasses import replace

from vcp.core.time import parse_stamp
from vcp.gates.report import build_report
from vcp.gates.rules_eval import claim_items, ingest_command
from vcp.gates.rules_judge import judge_items
from vcp.gates.rules_submit import stage_items
from vcp.measure.runs import run_dir

from .builders import (
    LATER,
    add_plan,
    add_predictions,
    inputs_for,
    replace_predictions,
    write_dataset,
    write_final,
    write_judgement,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
    write_train_run,
)


def _claim(roots, candidate="candidate"):
    """A measured baseline and a claim on ``candidate``."""
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_reading(paths, "baseline", "valA")
    write_reading(paths, "baseline", "valB")
    pr = write_prereg(paths, "p1", baseline="baseline", candidate=candidate)
    return paths, pr


def test_a_claim_whose_baseline_is_unmeasured_measures_the_baseline_first(roots):
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_run(roots, "candidate")
    write_reading(paths, "baseline", "valA")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval measure --run baseline --metrics accuracy"
    assert "valB" in item.why and "missing_readings" in item.why
    write_reading(paths, "baseline", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval measure --run candidate --metrics accuracy"


def test_a_claim_whose_baseline_has_no_run_asks_for_the_baseline_first(roots):
    """`eval preregister` does not check the baseline exists; `eval measure` on it would."""
    paths = write_dataset(roots)
    write_run(roots, "candidate")
    write_prereg(paths, "p1", baseline="nobody", candidate="candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command.startswith("vcp eval ingest --run nobody --dataset demo ")
    assert item.command.endswith("--trained-on train")


def _passed(roots, **profile):
    """A measured candidate whose claim passed, and a test dataset."""
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA", ts=LATER)
    write_reading(paths, "candidate", "valB", ts=LATER)
    write_judgement(paths, "p1", "PASS")
    paths_t = write_profile(roots, "demo-test", eval_dataset="demo", **profile)
    return paths, paths_t


def test_a_claim_on_a_run_that_does_not_exist_asks_for_it(roots):
    _claim(roots)
    (item,) = judge_items(inputs_for(roots))
    assert item.step == "judge"
    assert item.subject == "p1"
    assert item.command.startswith("vcp eval ingest --run candidate")


def test_an_unmeasured_candidate_is_measured_next(roots):
    _claim(roots)
    write_run(roots, "candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval measure --run candidate --metrics accuracy"
    assert "valA" in item.why and "valB" in item.why


def test_a_half_measured_candidate_names_the_missing_subset(roots):
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    (item,) = judge_items(inputs_for(roots))
    assert "valB" in item.why
    assert "valA" not in item.why


def test_a_fully_measured_candidate_is_judged_next(roots):
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval judge --dataset demo --prereg p1"


def test_a_candidate_without_predictions_is_ingested_before_it_is_measured(roots):
    _claim(roots)
    write_train_run(roots, "candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == (
        "vcp eval ingest --run candidate --dataset demo --plan fixed-v1 --subset valA "
        "--format <format> --src <predictions>"
    )
    add_predictions(roots, "candidate", "valA")
    (item,) = judge_items(inputs_for(roots))
    assert "--subset valB " in item.command


def test_the_candidate_measure_carries_the_claims_params(roots, param_metric):
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_run(roots, "candidate")
    for s in ("valA", "valB"):
        write_reading(paths, "baseline", s, metric=param_metric, params={"k": "2"})
    write_prereg(
        paths,
        "p1",
        baseline="baseline",
        candidate="candidate",
        metric=param_metric,
        params={"k": "2"},
    )
    (item,) = judge_items(inputs_for(roots))
    assert item.command == f"vcp eval measure --run candidate --metrics {param_metric} --params k=2"


def test_a_reading_of_replaced_predictions_is_measured_again(roots):
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    replace_predictions(roots, "candidate", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval measure --run candidate --metrics accuracy"
    assert "valB" in item.why and "valA" not in item.why


def test_a_pass_on_replaced_predictions_is_measured_and_judged_again(roots):
    paths, _ = _passed(roots)
    assert len(stage_items(inputs_for(roots))) == 1
    replace_predictions(roots, "candidate", "valA")
    assert stage_items(inputs_for(roots)) == []  # stage would say stale_judgement
    (item,) = judge_items(inputs_for(roots))
    assert item.subject == "p1"
    assert item.command == "vcp eval measure --run candidate --metrics accuracy"
    assert item.then == "vcp eval judge --dataset demo --prereg p1"
    assert "replaced" in item.why
    write_reading(paths, "candidate", "valA", ts="2026-11-05T00:00:00.000Z")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "vcp eval judge --dataset demo --prereg p1"
    assert stage_items(inputs_for(roots)) == []  # the old PASS still cites the old reading


def _passed_then_new_plan(roots, *, baseline_on_v2: bool = False):
    """p1 judged PASS on fixed-v1, then plan v2 with the test profile on it (what `next`
    suggests on a plan without a sealed subset); ``baseline_on_v2``: a run measured on v2."""
    paths, _ = _passed(roots)
    add_plan(paths, "v2")
    write_profile(roots, "demo-test", eval_dataset="demo", plan_id="v2")
    if baseline_on_v2:
        write_run(roots, "base2", plan_id="v2")
        for s in ("valA", "valB"):
            write_reading(paths, "base2", s, plan_id="v2")
    return paths


def test_a_pass_on_another_plan_is_not_called_stale(roots):
    """`eval judge` would only append another PASS on the same readings, stale again on the
    next `next`: a loop of permanent rows."""
    _passed_then_new_plan(roots)
    inputs = inputs_for(roots)
    assert inputs.plan.plan_id == "v2"
    items = build_report(inputs).items
    assert not [i for i in items if "replaced predictions" in i.why]
    assert not [i for i in items if "--prereg p1" in f"{i.command} {i.then}"]


def test_a_pass_on_another_plan_does_not_count_for_this_plan(roots):
    _passed_then_new_plan(roots, baseline_on_v2=True)
    inputs = inputs_for(roots)
    (item,) = claim_items(inputs)
    assert item.subject == "demo"
    assert "--baseline-run base2 " in item.command
    assert not [i for i in stage_items(inputs) if i.subject == "candidate"]
    gates = {g.gate: g.state for g in build_report(inputs).gates}
    assert gates[4] == "not_yet"  # no claim belongs to v2 yet


def test_a_pass_whose_predictions_were_replaced_is_still_stale(roots):
    """The same-plan case stays stale, with another plan beside it."""
    paths, _ = _passed(roots)
    add_plan(paths, "v2")
    replace_predictions(roots, "candidate", "valA")
    write_reading(paths, "candidate", "valA", ts="2026-11-05T00:00:00.000Z")
    inputs = inputs_for(roots)
    assert inputs.plan.plan_id == "fixed-v1"
    (item,) = judge_items(inputs)
    assert item.command == "vcp eval judge --dataset demo --prereg p1"
    assert "replaced predictions" in item.why
    assert stage_items(inputs) == []


def test_a_pass_whose_run_card_is_gone_is_neither_judged_again_nor_staged(roots):
    """Nothing to compare the reading with: not stale, so no re-judge (`eval judge` cannot load
    the card either); and `submit stage` fails loading it, so no stage."""
    _passed(roots)
    (run_dir(roots.data, "baseline") / "run.yaml").unlink()
    inputs = inputs_for(roots)
    assert judge_items(inputs) == []
    assert stage_items(inputs) == []


def test_a_judged_claim_needs_no_judging(roots):
    paths, _ = _claim(roots)
    write_judgement(paths, "p1", "FAIL")
    assert judge_items(inputs_for(roots)) == []


def test_a_pass_without_a_test_dataset_asks_for_submit_init(roots):
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_judgement(paths, "p1", "PASS")
    (item,) = stage_items(inputs_for(roots))
    assert item.step == "stage"
    assert item.command == (
        "vcp submit init --dataset <test-dataset> --eval-dataset demo --plan fixed-v1 "
        "--sealed holdout --platform <manual|kaggle> --metric accuracy --writer <writer>"
    )
    assert "--competition" in item.why and "import" in item.why


def test_a_plan_without_a_sealed_subset_asks_for_a_new_plan_not_submit_init(roots):
    paths = write_dataset(roots)
    for p in paths.splits_dir.glob("*.json"):
        p.unlink()
    add_plan(paths, "nosealed", subsets="train:train:0.5,valA:eval:0.25,valB:eval:0.25")
    write_run(roots, "baseline", plan_id="nosealed")
    write_run(roots, "candidate", plan_id="nosealed")
    for run in ("baseline", "candidate"):
        for s in ("valA", "valB"):
            write_reading(paths, run, s, plan_id="nosealed")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    (item,) = stage_items(inputs_for(roots))
    assert item.command == "vcp data split --name demo --plan-id <new-plan-id>"
    assert "no sealed subset" in item.why


def test_a_profile_whose_sealed_subset_the_plan_lacks_is_not_staged(roots):
    _passed(roots, sealed="valB")
    (item,) = stage_items(inputs_for(roots))
    assert item.command == "vcp data split --name demo --plan-id <new-plan-id>"
    assert "valB" in item.why


def test_two_passes_without_a_test_dataset_ask_once(roots):
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_prereg(paths, "p2", baseline="baseline", candidate="other")
    write_judgement(paths, "p1", "PASS")
    write_judgement(paths, "p2", "PASS")
    assert len(stage_items(inputs_for(roots))) == 1


def test_an_unadopted_shared_ledger_asks_for_adopt(roots):
    _passed(roots, ledger="shared")
    (item,) = stage_items(inputs_for(roots))
    assert item.command == "vcp submit ledger adopt --dataset demo-test"


def test_a_passed_candidate_is_staged_next(roots):
    _passed(roots)
    (item,) = stage_items(inputs_for(roots))
    assert item.subject == "candidate"
    assert item.command == (
        "vcp submit stage --dataset demo-test --id <submission-id> "
        "--eval-run candidate --test-run <test-run>"
    )


def test_a_staged_candidate_needs_no_staging(roots):
    paths, paths_t = _passed(roots)
    inputs = inputs_for(roots)
    write_ledger_row(paths_t, inputs.test.profile, "staged", "s1", eval_run="candidate")
    assert stage_items(inputs_for(roots)) == []


def test_nothing_is_staged_while_the_ledger_is_locked(roots):
    _, paths_t = _passed(roots)
    profile = inputs_for(roots).test.profile
    write_ledger_row(paths_t, profile, "staged", "s0", eval_run="baseline", kind="baseline")
    write_ledger_row(paths_t, profile, "uploaded", "s0")
    write_final(paths_t, profile, ["s0"])
    assert stage_items(inputs_for(roots)) == []


def test_nothing_is_staged_past_the_deadline(roots):
    _passed(roots, deadline="2026-11-10T00:00:00Z")
    before = replace(inputs_for(roots), now="2026-11-09T12:00:00.000Z")
    assert len(stage_items(before)) == 1
    after = replace(inputs_for(roots), now="2026-11-10T12:00:00.000Z")
    assert stage_items(after) == []


def test_load_inputs_stamps_the_time_it_read_the_records(roots):
    write_dataset(roots)
    now = inputs_for(roots).now
    assert parse_stamp(now) > parse_stamp("2026-01-01T00:00:00Z")


def test_kernel_submissions_ask_for_the_kernel_and_its_version(roots):
    _passed(roots, kind="kernel", platform="kaggle")
    (item,) = stage_items(inputs_for(roots))
    assert item.command == (
        "vcp submit stage --dataset demo-test --id <submission-id> --eval-run candidate "
        "--kernel <user/notebook> --version <version>"
    )


def test_a_kernel_profile_that_requires_a_snapshot_asks_for_the_notebook_code(roots):
    _passed(roots, kind="kernel", platform="kaggle", require_code="snapshot")
    (item,) = stage_items(inputs_for(roots))
    assert item.command.endswith(" --version <version> --code <code-snapshot-id>")
    assert "--test-run" not in item.command


def test_fail_and_invalid_are_never_staged(roots):
    paths, _ = _claim(roots)
    write_prereg(paths, "p2", baseline="baseline", candidate="other")
    write_judgement(paths, "p1", "FAIL")
    write_judgement(paths, "p2", "INVALID")
    write_profile(roots, "demo-test", eval_dataset="demo")
    assert stage_items(inputs_for(roots)) == []


def test_a_plan_without_a_train_subset_uses_a_placeholder(roots):
    write_dataset(roots)
    inputs = inputs_for(roots)
    kept = [x for x in inputs.plan.subsets if x.role != "train"]
    plan = inputs.plan.model_copy(update={"subsets": kept})
    command = ingest_command(replace(inputs, plan=plan), "r")
    assert command.endswith("--trained-on <train-subsets>")


def test_ids_from_records_are_shell_quoted(roots):
    write_dataset(roots)
    command = ingest_command(inputs_for(roots), "my run;x")
    assert "--run 'my run;x' " in command
    assert ingest_command(inputs_for(roots), "<run>").startswith("vcp eval ingest --run <run> ")
