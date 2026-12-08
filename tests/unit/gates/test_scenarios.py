"""One test per real flow, on records shaped the way the real commands write them: the item
`mlverify next` puts first, and that the real CLI would accept its command in that state."""

from __future__ import annotations

from mlverify.gates.report import build_report
from mlverify.measure.anchors import anchor_key, set_anchor
from mlverify.measure.metrics import params_key
from mlverify.measure.schema import Anchor

from .accepted import refusals
from .builders import (
    LATER,
    TS,
    add_plan,
    fuse_ablate,
    inputs_for,
    replace_predictions,
    write_backup_row,
    write_dataset,
    write_final,
    write_fused_run,
    write_judgement,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
    write_train_run,
)

TEST = "demo-test"
SEALED_PREDS = ("valA", "valB", "holdout")


def _contest(roots, paths=None):
    """A split (written unless ``paths`` is given) and a baseline measured on both eval
    subsets, its valA reading anchored."""
    paths = paths if paths is not None else write_dataset(roots)
    write_run(roots, "baseline")
    reading = write_reading(paths, "baseline", "valA")
    write_reading(paths, "baseline", "valB")
    set_anchor(
        paths,
        anchor_key("fixed-v1", "valA", "accuracy", params_key({})),
        Anchor(
            run_id="baseline",
            reading_id=reading.reading_id,
            value=reading.value,
            tolerance=0.01,
            set_at=TS,
        ),
    )
    return paths


def _passed(roots, paths, run="candidate", claim="p1"):
    """``run`` claimed, measured after the claim, and judged PASS."""
    write_run(roots, run, predictions=SEALED_PREDS)
    write_prereg(paths, claim, baseline="baseline", candidate=run)
    write_reading(paths, run, "valA", ts=LATER)
    write_reading(paths, run, "valB", ts=LATER)
    write_judgement(paths, claim, "PASS")


def _uploaded(roots, paths, **profile):
    """A test dataset with the PASS candidate staged as s1, uploaded, and measured sealed."""
    _passed(roots, paths)
    paths_t = write_profile(roots, TEST, eval_dataset="demo", **profile)
    side = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, side, "staged", "s1", eval_run="candidate")
    write_ledger_row(paths_t, side, "uploaded", "s1")
    write_reading(paths, "candidate", "holdout", ts=LATER)
    return paths_t, side


def _next(roots, **kwargs):
    inputs = inputs_for(roots, **kwargs)
    report = build_report(inputs)
    assert report.next is not None
    for command in (report.next.command, report.next.then):
        if command is not None:
            assert refusals(command, inputs) == [], command
    return inputs, report


def test_a_train_run_card_before_any_ingest_is_ingested_not_measured(roots):
    paths = write_dataset(roots)
    write_train_run(roots, "trained")
    _, report = _next(roots)
    assert report.next.step == "baseline"
    assert report.next.command.startswith("mlverify eval ingest --run trained --dataset demo ")
    _contest(roots, paths)  # another run became the baseline; trained is now a candidate
    write_prereg(paths, "p1", baseline="baseline", candidate="trained")
    _, report = _next(roots)
    assert report.next.step == "judge"
    assert report.next.command.startswith("mlverify eval ingest --run trained ")


def test_fuse_build_then_ablate_measures_the_variant_baselines_first(roots):
    paths = _contest(roots)
    for m in ("a", "b"):
        write_run(roots, m)
        write_reading(paths, m, "valA")
        write_reading(paths, m, "valB")
    write_fused_run(roots, "ens", ["a", "b"])
    _, report = _next(roots)
    assert report.next.command.startswith("mlverify fuse ablate --dataset demo --recipe ens ")
    fuse_ablate(roots, "ens", ["a", "b"])
    _, report = _next(roots)
    assert report.next.command == "mlverify eval measure --run fuse-ens-minus-a --metrics accuracy"
    assert not [i for i in report.items if i.step == "claim"]


def test_a_kernel_profile_that_requires_a_snapshot_stages_with_kernel_version_and_code(roots):
    paths = _contest(roots)
    _passed(roots, paths)
    write_profile(
        roots, TEST, eval_dataset="demo", kind="kernel", platform="kaggle", require_code="snapshot"
    )
    _, report = _next(roots, test=TEST)
    command = report.next.command
    assert report.next.step == "stage"
    for part in ("--kernel <user/notebook>", "--version <version>", "--code <code-snapshot-id>"):
        assert part in command
    assert "--test-run" not in command


def test_after_final_and_lock_nothing_is_staged_or_uploaded(roots):
    paths = _contest(roots)
    paths_t, side = _uploaded(roots, paths)
    _passed(roots, paths, run="candidate2", claim="p2")
    write_ledger_row(paths_t, side, "staged", "s2", eval_run="candidate")
    _, before = _next(roots, test=TEST)
    assert {"stage", "upload"} <= {i.step for i in before.items}
    write_final(paths_t, side, ["s1"], ts=LATER)
    _, report = _next(roots, test=TEST)
    assert not [i for i in report.items if i.step in ("stage", "upload")]
    assert report.next.command == "mlverify backup manifest --dataset demo-test --conclusion all"


def test_an_errored_upload_gets_no_unseal(roots):
    paths = _contest(roots)
    paths_t, side = _uploaded(roots, paths)
    _passed(roots, paths, run="candidate2", claim="p2")
    write_ledger_row(paths_t, side, "staged", "s2", eval_run="candidate2")
    write_ledger_row(paths_t, side, "uploaded", "s2")
    write_ledger_row(paths_t, side, "errored", "s2")
    _, report = _next(roots, test=TEST)
    assert not [i for i in report.items if i.subject == "candidate2"]
    assert report.next.command == "mlverify submit final --dataset demo-test --dry-run"


def test_a_manifest_from_before_the_final_asks_for_a_new_manifest(roots):
    paths = _contest(roots)
    paths_t, side = _uploaded(roots, paths)
    write_backup_row(paths_t, "manifest", "m0", ts=TS)
    write_final(paths_t, side, ["s1"], ts=LATER)
    _, report = _next(roots, test=TEST)
    assert report.next.command == "mlverify backup manifest --dataset demo-test --conclusion all"


def test_a_verify_that_reported_drift_is_still_a_verify_item(roots):
    paths = _contest(roots)
    paths_t, side = _uploaded(roots, paths)
    write_final(paths_t, side, ["s1"], ts=TS)
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1", dest="remote:x")
    write_backup_row(paths_t, "verify", "m1", dest="remote:x", drift=2)
    _, report = _next(roots, test=TEST)
    assert report.next.command == (
        "mlverify backup verify --dataset demo-test --manifest m1 --dest remote:x --tier 1"
    )


def test_a_fused_upload_whose_members_lack_the_sealed_subset_ingests_a_member_first(roots):
    """The re-review's probe: a fused eval run uploaded while its members had only valA and
    valB. `fuse build --subsets holdout` refuses then; the members' holdout comes first."""
    write_dataset(roots)
    for m in ("a", "b"):
        write_run(roots, m)
    write_fused_run(roots, "ens", ["a", "b"])
    paths_t = write_profile(roots, TEST, eval_dataset="demo")
    side = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, side, "staged", "s1", eval_run="fuse-ens")
    write_ledger_row(paths_t, side, "uploaded", "s1")
    inputs = inputs_for(roots, test=TEST)
    report = build_report(inputs)
    (final,) = [i for i in report.items if i.step == "final"]
    assert final.command.startswith("mlverify eval ingest --run a --dataset demo ")
    assert "--subset holdout " in final.command
    for item in report.items:
        assert "fuse build" not in item.command
        assert refusals(item.command, inputs) == [], item.command


def test_a_pass_on_the_plan_before_a_new_split_neither_loops_nor_counts(roots):
    """The re-review's probe A: a PASS on fixed-v1, then plan v2 with the test profile on v2.
    `next` used to call the PASS stale and ask for `eval judge` again, forever."""
    paths = _contest(roots)
    _passed(roots, paths)
    add_plan(paths, "v2")
    write_profile(roots, TEST, eval_dataset="demo", plan_id="v2")
    _, report = _next(roots, test=TEST)
    assert report.plan == "v2"
    assert report.next.step == "baseline"
    assert "--plan v2 " in report.next.command
    assert not [i for i in report.items if i.step in ("judge", "stage")]
    assert {g.gate: g.state for g in report.gates}[4] == "not_yet"
    write_run(roots, "base2", plan_id="v2")
    reading = write_reading(paths, "base2", "valA", plan_id="v2")
    write_reading(paths, "base2", "valB", plan_id="v2")
    set_anchor(
        paths,
        anchor_key("v2", "valA", "accuracy", params_key({})),
        Anchor(
            run_id="base2",
            reading_id=reading.reading_id,
            value=reading.value,
            tolerance=0.01,
            set_at=TS,
        ),
    )
    _, report = _next(roots, test=TEST)
    assert report.next.step == "claim"
    assert report.next.subject == "demo"
    assert "--baseline-run base2 " in report.next.command


def test_a_pass_whose_predictions_were_replaced_is_neither_judged_again_nor_staged(roots):
    """`eval judge` would turn the PASS into an INVALID (prediction_replaced); the one command
    that keeps it puts the judged file back."""
    paths = _contest(roots)
    _passed(roots, paths)
    write_profile(roots, TEST, eval_dataset="demo")
    replace_predictions(roots, "candidate", "valB")
    _, report = _next(roots, test=TEST)
    assert report.next.step == "judge"
    assert report.next.command == (
        "mlverify eval ingest --run candidate --dataset demo --plan fixed-v1 --subset valB "
        "--format <format> --src <predictions> --replace"
    )
    assert report.next.then is None
    for item in report.items:
        assert "eval judge" not in f"{item.command} {item.then}"
        assert "eval measure --run candidate" not in f"{item.command} {item.then}"
    assert not [i for i in report.items if i.step == "stage"]
    assert {g.gate: g.state for g in report.gates}[4] == "pending"


def test_after_a_fail_admission_is_not_ok_and_the_next_claim_comes_first(roots):
    """Nothing is left to do at gate 4 after a FAIL, but nothing was admitted either: `ok`
    there read as "passed"."""
    paths = _contest(roots)
    write_run(roots, "candidate")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_reading(paths, "candidate", "valA", ts=LATER)
    write_reading(paths, "candidate", "valB", ts=LATER)
    write_judgement(paths, "p1", "FAIL")
    _, report = _next(roots)
    states = {g.name: g.state for g in report.gates}
    assert states["claim"] == "pending"
    assert states["admission"] == "not_yet"
    assert report.next.step == "claim"
    write_prereg(paths, "p2", baseline="baseline", candidate="second")
    write_run(roots, "second")
    write_reading(paths, "second", "valA", ts=LATER)
    write_reading(paths, "second", "valB", ts=LATER)
    write_judgement(paths, "p2", "PASS")
    states = {g.name: g.state for g in build_report(inputs_for(roots)).gates}
    assert states["admission"] == "pending"  # a PASS to stage (submit init comes first)
