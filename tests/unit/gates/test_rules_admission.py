"""Gate 4 of `mlverify next`: judge, then stage."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mlverify.core.time import parse_stamp
from mlverify.gates.report import build_report
from mlverify.gates.rules_eval import claim_items, ingest_command
from mlverify.gates.rules_judge import held_claims, judge_items
from mlverify.gates.rules_submit import stage_items
from mlverify.measure.judge import JudgeSpec, judge_prereg
from mlverify.measure.runs import load_run, run_dir
from mlverify.measure.schema import Judgement

from .accepted import refusals
from .builders import (
    AFTER,
    EARLIER,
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

CLAIMED_LATER = "2026-11-04T00:00:00.000Z"  # a second claim, written after REPLACED
# what puts a file back into an existing run: `eval ingest --replace` of that subset
PUT_BACK = (
    "mlverify eval ingest --run {run} --dataset demo --plan fixed-v1 --subset {subset} "
    "--format <format> --src <predictions> --replace"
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
    assert item.command == "mlverify eval measure --run baseline --metrics accuracy"
    assert "valB" in item.why and "missing_readings" in item.why
    write_reading(paths, "baseline", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run candidate --metrics accuracy"


def test_a_claim_whose_baseline_has_no_run_asks_for_the_baseline_first(roots):
    """`eval preregister` does not check the baseline exists; `eval measure` on it would."""
    paths = write_dataset(roots)
    write_run(roots, "candidate")
    write_prereg(paths, "p1", baseline="nobody", candidate="candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command.startswith("mlverify eval ingest --run nobody --dataset demo ")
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
    assert item.command.startswith("mlverify eval ingest --run candidate")


def test_an_unmeasured_candidate_is_measured_next(roots):
    _claim(roots)
    write_run(roots, "candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run candidate --metrics accuracy"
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
    assert item.command == "mlverify eval judge --dataset demo --prereg p1"


def test_a_candidate_without_predictions_is_ingested_before_it_is_measured(roots):
    _claim(roots)
    write_train_run(roots, "candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == (
        "mlverify eval ingest --run candidate --dataset demo --plan fixed-v1 --subset valA "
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
    assert (
        item.command
        == f"mlverify eval measure --run candidate --metrics {param_metric} --params k=2"
    )


def _measured_claim(roots):
    """A claim whose candidate was measured on both subsets after it was written."""
    paths, _ = _claim(roots)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA", ts=LATER)
    write_reading(paths, "candidate", "valB", ts=LATER)
    return paths


def _sha(roots, run: str, subset: str) -> str:
    return load_run(roots.data, run).predictions[subset].sha256


def test_measured_predictions_replaced_after_the_claim_are_put_back_before_judging(roots):
    """`eval judge` records INVALID (prediction_replaced) for a claim whose measured predictions
    were replaced after it was written; a reading of the new file could not be taken back."""
    _measured_claim(roots)
    measured = _sha(roots, "candidate", "valB")
    replace_predictions(roots, "candidate", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.step == "judge" and item.subject == "p1"
    assert item.command == PUT_BACK.format(run="candidate", subset="valB")
    assert item.then is None
    assert "prediction_replaced: candidate/valB" in item.why
    assert measured[:12] in item.why
    replace_predictions(roots, "candidate", "valB", rev=0, ts=AFTER)  # the measured file again
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval judge --dataset demo --prereg p1"


def test_a_claim_measured_on_both_versions_can_only_be_closed(roots):
    """Old and new file both measured after the claim: whichever the card holds, the other is a
    measured file that was replaced, so the only verdict left is INVALID."""
    paths = _measured_claim(roots)
    replace_predictions(roots, "candidate", "valB")
    write_reading(paths, "candidate", "valB", ts=AFTER)
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval judge --dataset demo --prereg p1"
    assert item.then is None
    assert "INVALID" in item.why and "prediction_replaced: candidate/valB" in item.why
    replace_predictions(roots, "candidate", "valB", rev=0, ts=AFTER)  # putting back does not help
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval judge --dataset demo --prereg p1"
    assert "INVALID" in item.why


def test_a_baseline_replaced_before_the_claim_is_measured_again(roots):
    """A correction made before the claim was written is not what `prediction_replaced` is
    about: the reading is stale, and measuring again is all `eval judge` asks for."""
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_reading(paths, "baseline", "valA", ts=EARLIER)
    write_reading(paths, "baseline", "valB", ts=EARLIER)
    replace_predictions(roots, "baseline", "valB", ts=EARLIER)
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_run(roots, "candidate")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run baseline --metrics accuracy"
    assert "valB" in item.why and "valA" not in item.why


def test_a_pass_on_replaced_predictions_asks_for_them_back_and_never_for_a_rejudge(roots):
    """Judging a PASS again after its predictions were replaced turns it into an INVALID that
    stays; the PASS is kept by putting the judged file back."""
    paths, _ = _passed(roots)
    judged = _sha(roots, "candidate", "valA")
    assert len(stage_items(inputs_for(roots))) == 1
    replace_predictions(roots, "candidate", "valA")
    assert stage_items(inputs_for(roots)) == []  # stage would say stale_judgement
    (item,) = judge_items(inputs_for(roots))
    assert item.subject == "p1"
    assert item.command == PUT_BACK.format(run="candidate", subset="valA")
    assert item.then is None
    assert "prediction_replaced: candidate/valA" in item.why and judged[:12] in item.why
    write_reading(paths, "candidate", "valA", ts=AFTER)  # the new file measured all the same
    (item,) = judge_items(inputs_for(roots))
    assert item.command == PUT_BACK.format(run="candidate", subset="valA")
    replace_predictions(roots, "candidate", "valA", rev=0, ts=AFTER)
    assert judge_items(inputs_for(roots)) == []  # the PASS cites what the card holds again
    assert len(stage_items(inputs_for(roots))) == 1


def test_a_pass_whose_baseline_was_replaced_asks_for_the_baseline_back(roots):
    _passed(roots)
    judged = _sha(roots, "baseline", "valB")
    replace_predictions(roots, "baseline", "valB")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == PUT_BACK.format(run="baseline", subset="valB")
    assert "prediction_replaced: baseline/valB" in item.why and judged[:12] in item.why


def test_a_pass_whose_card_changed_without_a_recorded_replacement_is_judged_again(roots):
    """No replace event in the run's history: `eval judge` has nothing to call replaced, so the
    stale PASS is measured and judged again as before."""
    _passed(roots)
    replace_predictions(roots, "candidate", "valA")
    (run_dir(roots.data, "candidate") / "history.jsonl").unlink()
    (item,) = judge_items(inputs_for(roots))
    assert item.command == "mlverify eval measure --run candidate --metrics accuracy"
    assert item.then == "mlverify eval judge --dataset demo --prereg p1"
    assert "replaced" in item.why


def test_a_history_that_does_not_load_does_not_stop_next(roots):
    """`eval judge` fails on it (bad ledger row) and writes nothing; `next` still answers."""
    _measured_claim(roots)
    history = run_dir(roots.data, "candidate") / "history.jsonl"
    history.write_bytes(b"{ not json\n")
    inputs = inputs_for(roots)
    assert inputs.replacements["candidate"] is None
    (item,) = judge_items(inputs)
    assert item.command == "mlverify eval judge --dataset demo --prereg p1"


def _real_judge(roots) -> Judgement:
    """What the real `mlverify eval judge` appends for p1 in the state on disk."""
    return judge_prereg(
        JudgeSpec(dataset="demo", prereg_id="p1", data_root=roots.data, configs_root=roots.configs)
    )


def _replaced_unjudged(roots) -> None:
    _measured_claim(roots)
    replace_predictions(roots, "candidate", "valB")


def _replaced_and_measured_again(roots) -> None:
    paths = _measured_claim(roots)
    replace_predictions(roots, "candidate", "valB")
    write_reading(paths, "candidate", "valB", ts=AFTER)


def _replaced_under_a_pass(roots) -> None:
    _passed(roots)
    replace_predictions(roots, "candidate", "valB")


@pytest.mark.parametrize(
    "state", [_replaced_unjudged, _replaced_and_measured_again, _replaced_under_a_pass]
)
def test_the_real_judge_records_invalid_wherever_next_says_so(roots, state):
    """`next` holds `eval judge` back, or says it closes the claim, exactly where the real
    command records INVALID prediction_replaced -- for the cells `next` names."""
    state(roots)
    (item,) = judge_items(inputs_for(roots))
    assert "INVALID" in item.why
    judgement = _real_judge(roots)
    assert judgement.verdict == "INVALID"
    assert judgement.reasons == ["prediction_replaced: candidate/valB"]
    assert judgement.reasons[0] in item.why


def _second_claim_on_the_corrected_baseline(roots):
    """p1 PASSed on the baseline's first valB file; the baseline was corrected (REPLACED), and
    only then p2 was written against it and measured. For p2 the correction came before the
    claim, so `eval judge` has nothing against it."""
    paths, _ = _passed(roots)
    replace_predictions(roots, "baseline", "valB")
    write_run(roots, "second")
    write_prereg(paths, "p2", baseline="baseline", candidate="second", ts=CLAIMED_LATER)
    write_reading(paths, "baseline", "valB", ts=AFTER)
    write_reading(paths, "second", "valA", ts=AFTER)
    write_reading(paths, "second", "valB", ts=AFTER)
    return paths


def test_a_put_back_that_would_break_another_claim_is_not_suggested(roots):
    """Putting the baseline's first file back for p1 would replace the file p2 measured, after
    p2's claim: p2 could then only be judged INVALID."""
    _second_claim_on_the_corrected_baseline(roots)
    inputs = inputs_for(roots)
    items = judge_items(inputs)
    assert [(i.subject, i.command) for i in items] == [
        ("p2", "mlverify eval judge --dataset demo --prereg p2")
    ]
    assert stage_items(inputs) == []  # p1's PASS is stale, and nothing else passed yet
    (held,) = held_claims(inputs)  # said, not dropped: a person keeps p1 or p2
    assert held.subject == "p1"
    assert "baseline/valB" in held.why and "p2" in held.why
    assert "prediction_replaced: baseline/valB" in held.why


def test_two_passes_on_two_versions_of_a_baseline_do_not_take_turns(roots):
    """p1 judged on the first file, p2 on the second: each put-back makes the other PASS stale,
    so `next` would ask for one file, then the other, for ever. The PASS that is fresh stays."""
    paths = _second_claim_on_the_corrected_baseline(roots)
    write_judgement(paths, "p2", "PASS", ts=AFTER)
    inputs = inputs_for(roots)
    assert judge_items(inputs) == []
    assert [i.subject for i in stage_items(inputs)] == ["second"]
    assert [h.subject for h in held_claims(inputs)] == ["p1"]


def test_a_put_back_is_suggested_again_once_the_other_claim_is_closed(roots):
    paths = _second_claim_on_the_corrected_baseline(roots)
    write_judgement(paths, "p2", "FAIL", ts=AFTER)
    inputs = inputs_for(roots)
    (item,) = judge_items(inputs)
    assert (item.subject, item.command) == ("p1", PUT_BACK.format(run="baseline", subset="valB"))
    assert held_claims(inputs) == []


def test_a_claim_not_judged_yet_whose_put_back_would_break_another_is_held_not_dropped(roots):
    """Two claims on one baseline with different metrics: the baseline's corrected file was
    measured for p2 only, so for p1 the first file could be put back -- at p2's cost. `next`
    used to have nothing to say about p1 at all, while `eval judge` records it as INVALID."""
    paths, _ = _claim(roots)  # p1 on accuracy; the baseline measured on its first files
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA", ts=LATER)
    write_reading(paths, "candidate", "valB", ts=LATER)
    replace_predictions(roots, "baseline", "valB")
    write_run(roots, "second")
    write_prereg(
        paths, "p2", baseline="baseline", candidate="second", metric="macro_f1", ts=CLAIMED_LATER
    )
    for run in ("baseline", "second"):
        for subset in ("valA", "valB"):
            write_reading(paths, run, subset, metric="macro_f1", ts=AFTER)
    inputs = inputs_for(roots)
    assert [(i.subject, i.command) for i in judge_items(inputs)] == [
        ("p2", "mlverify eval judge --dataset demo --prereg p2")
    ]
    (held,) = held_claims(inputs)
    assert held.subject == "p1" and "p2" in held.why
    assert "prediction_replaced: baseline/valB" in held.why
    assert _real_judge(roots).reasons == ["prediction_replaced: baseline/valB"]


def test_a_pass_that_no_file_brings_back_is_never_closed_by_next(roots):
    """Stale because a cited reading left the ledger, with a cell `eval judge` calls replaced
    that no put-back settles: `next` has no step that keeps the PASS, and suggests none that
    turns it into an INVALID."""
    paths = _measured_claim(roots)
    replace_predictions(roots, "candidate", "valB")
    write_reading(paths, "candidate", "valB", ts=AFTER)
    write_judgement(paths, "p1", "PASS", ts=AFTER)  # on the second file: fresh so far
    assert judge_items(inputs_for(roots)) == []
    ledger = paths.measure_dir / "readings.jsonl"
    kept = [
        line
        for line in ledger.read_text(encoding="utf-8").splitlines()
        if not ('"run_id":"baseline"' in line and '"subset":"valA"' in line)
    ]
    ledger.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    assert len(kept) == 4
    inputs = inputs_for(roots)
    assert judge_items(inputs) == []
    (held,) = held_claims(inputs)
    assert held.subject == "p1" and "INVALID" in held.why


def test_the_put_back_command_carries_the_plugins(roots):
    _measured_claim(roots)
    replace_predictions(roots, "candidate", "valB")
    inputs = replace(inputs_for(roots), plugins=("projects.demo.metrics",))
    (item,) = judge_items(inputs)
    assert item.command.endswith("--src <predictions> --plugin projects.demo.metrics --replace")
    assert refusals(item.command, inputs) == []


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
    assert not [i for i in items if i.step == "judge"]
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
    write_reading(paths, "candidate", "valA", ts=AFTER)
    inputs = inputs_for(roots)
    assert inputs.plan.plan_id == "fixed-v1"
    (item,) = judge_items(inputs)
    assert item.command == PUT_BACK.format(run="candidate", subset="valA")
    assert "prediction_replaced: candidate/valA" in item.why
    assert stage_items(inputs) == []


def test_a_pass_whose_run_card_is_gone_is_neither_judged_again_nor_staged(roots):
    """Nothing to compare the reading with: not stale, so no re-judge (`eval judge` cannot load
    the card either); and `submit stage` fails loading it, so no stage."""
    _passed(roots)
    (run_dir(roots.data, "baseline") / "run.yaml").unlink()
    inputs = inputs_for(roots)
    assert judge_items(inputs) == []
    assert stage_items(inputs) == []
    # nothing to do at gate 4, and nothing `submit stage` would admit: not `ok`
    assert {g.gate: g.state for g in build_report(inputs).gates}[4] == "not_yet"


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
        "mlverify submit init --dataset <test-dataset> --eval-dataset demo --plan fixed-v1 "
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
    assert item.command == "mlverify data split --name demo --plan-id <new-plan-id>"
    assert "no sealed subset" in item.why


def test_a_profile_whose_sealed_subset_the_plan_lacks_is_not_staged(roots):
    _passed(roots, sealed="valB")
    (item,) = stage_items(inputs_for(roots))
    assert item.command == "mlverify data split --name demo --plan-id <new-plan-id>"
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
    assert item.command == "mlverify submit ledger adopt --dataset demo-test"


def test_a_passed_candidate_is_staged_next(roots):
    _passed(roots)
    (item,) = stage_items(inputs_for(roots))
    assert item.subject == "candidate"
    assert item.command == (
        "mlverify submit stage --dataset demo-test --id <submission-id> "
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
        "mlverify submit stage --dataset demo-test --id <submission-id> --eval-run candidate "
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
    assert ingest_command(inputs_for(roots), "<run>").startswith(
        "mlverify eval ingest --run <run> "
    )
