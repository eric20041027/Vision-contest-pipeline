"""Gates 5 to 7 of `mlverify next`: upload, final, backup (plus two fixes to the eval-side
rules)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mlverify.gates.report import build_report
from mlverify.gates.rules_eval import quote
from mlverify.gates.rules_final import backup_items, final_items
from mlverify.gates.rules_judge import judge_items
from mlverify.gates.rules_submit import upload_items

from .builders import (
    LATER,
    TS,
    inputs_for,
    replace_predictions,
    write_backup_row,
    write_dataset,
    write_final,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
)

TEST = "demo-test"


def _side(roots, **profile):
    paths = write_dataset(roots)
    paths_t = write_profile(roots, TEST, eval_dataset="demo", **profile)
    return paths, paths_t


def _inputs(roots, **kwargs):
    return inputs_for(roots, test=TEST, **kwargs)


def _profile_of(roots):
    return _inputs(roots).test.profile


def _stage(roots, paths_t, sid="s1", **fields):
    write_ledger_row(paths_t, _profile_of(roots), "staged", sid, **fields)


def _upload(roots, paths_t, sid="s1"):
    write_ledger_row(paths_t, _profile_of(roots), "uploaded", sid)


def _final(roots, paths_t, chosen=("s1",)):
    write_final(paths_t, _profile_of(roots), chosen)


def test_a_staged_submission_is_verified_then_recorded_on_manual(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    (item,) = upload_items(_inputs(roots))
    assert item.step == "upload"
    assert item.command == "mlverify submit verify --dataset demo-test --id s1"
    assert item.then is not None
    assert item.then.startswith("mlverify submit record --dataset demo-test --id s1 --at")


def test_kaggle_uploads_instead_of_recording(roots):
    _, paths_t = _side(roots, platform="kaggle")
    _stage(roots, paths_t)
    (item,) = upload_items(_inputs(roots))
    assert item.then == "mlverify submit upload --dataset demo-test --id s1"


def test_an_uploaded_submission_needs_no_upload(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    assert upload_items(_inputs(roots)) == []


def test_after_the_final_locks_the_ledger_nothing_is_uploaded(roots):
    _, paths_t = _side(roots, platform="kaggle")
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    _stage(roots, paths_t, sid="s2")  # staged before the lock in real life; never sent
    assert upload_items(_inputs(roots)) == []


def test_a_lock_without_a_final_asks_to_unlock(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    write_ledger_row(paths_t, _profile_of(roots), "lock", None, reason="holiday")
    assert upload_items(_inputs(roots)) == []
    (item,) = final_items(_inputs(roots))
    assert item.command == 'mlverify submit unlock --dataset demo-test --reason "<why>"'
    assert "holiday" in item.why


def test_past_the_deadline_nothing_is_uploaded(roots):
    _, paths_t = _side(roots, platform="kaggle", deadline="2026-11-10T00:00:00Z")
    _stage(roots, paths_t)
    before = replace(_inputs(roots), now="2026-11-09T23:59:59.000Z")
    assert len(upload_items(before)) == 1
    after = replace(_inputs(roots), now="2026-11-10T00:00:00.000Z")
    assert upload_items(after) == []


def test_uploads_after_an_unlock_ask_for_the_final_again(roots):
    paths, paths_t = _side(roots)
    write_run(roots, "cand", predictions=("valA", "valB", "holdout"))
    write_reading(paths, "cand", "holdout")
    _stage(roots, paths_t, eval_run="cand")
    _upload(roots, paths_t)
    _final(roots, paths_t)
    profile = _profile_of(roots)
    write_ledger_row(paths_t, profile, "unlock", None, ts="2026-11-03T00:00:00.000Z")
    assert final_items(_inputs(roots)) == []  # unlocked, but nothing new went up
    write_ledger_row(
        paths_t, profile, "staged", "s2", eval_run="cand", ts="2026-11-03T00:00:00.000Z"
    )
    write_ledger_row(paths_t, profile, "uploaded", "s2", ts="2026-11-04T00:00:00.000Z")
    (item,) = final_items(_inputs(roots))
    assert item.step == "final"
    assert item.command.startswith("mlverify submit final --dataset demo-test")


SEALED_PREDS = ("valA", "valB", "holdout")
FINAL_DRY = "mlverify submit final --dataset demo-test --dry-run"


def _uploaded_cand(roots, kind="candidate", **profile):
    """A test side with s1 staged from run ``cand`` (predictions on the sealed subset too) and
    uploaded."""
    paths, paths_t = _side(roots, **profile)
    write_run(roots, "cand", predictions=SEALED_PREDS)
    _stage(roots, paths_t, eval_run="cand", kind=kind)
    _upload(roots, paths_t)
    return paths, paths_t


def test_final_first_needs_a_sealed_reading(roots):
    _uploaded_cand(roots)
    (item,) = final_items(_inputs(roots))
    assert item.step == "final"
    assert item.subject == "cand"
    assert item.command == (
        "mlverify eval measure --run cand --subsets holdout --metrics accuracy "
        '--unseal --reason "<why now>"'
    )
    assert "right before the final" in item.why


def test_with_sealed_readings_the_dry_run_of_the_final_is_next(roots):
    paths, _ = _uploaded_cand(roots)
    write_reading(paths, "cand", "holdout")
    (item,) = final_items(_inputs(roots))
    assert item.command == FINAL_DRY
    assert item.then == "mlverify submit final --dataset demo-test"
    assert "locks the ledger" in item.why


def _second_upload(roots, paths, paths_t, sealed=True):
    """s2 from run ``cand2`` uploaded too, with a usable sealed reading when ``sealed``."""
    write_run(roots, "cand2", predictions=SEALED_PREDS)
    _stage(roots, paths_t, sid="s2", eval_run="cand2")
    _upload(roots, paths_t, sid="s2")
    if sealed:
        write_reading(paths, "cand2", "holdout")


def test_probes_do_not_need_sealed_readings(roots):
    paths, paths_t = _uploaded_cand(roots, kind="probe")
    _second_upload(roots, paths, paths_t)
    (item,) = final_items(_inputs(roots))
    assert item.command == FINAL_DRY


def test_baselines_need_sealed_readings_too(roots):
    _uploaded_cand(roots, kind="baseline")
    (item,) = final_items(_inputs(roots))
    assert "--unseal" in item.command


def test_an_errored_upload_is_not_unsealed_for(roots):
    paths, paths_t = _uploaded_cand(roots)
    write_ledger_row(paths_t, _profile_of(roots), "errored", "s1")
    _second_upload(roots, paths, paths_t, sealed=False)
    (item,) = final_items(_inputs(roots))
    assert item.subject == "cand2"
    write_reading(paths, "cand2", "holdout")
    (item,) = final_items(_inputs(roots))
    assert item.command == FINAL_DRY


@pytest.mark.parametrize(
    ("platform", "command"),
    [
        ("kaggle", 'mlverify submit upload --dataset demo-test --id s1 --force "<why again>"'),
        ("manual", 'mlverify submit record --dataset demo-test --id s1 --at "<YYYY-MM-DD HH:MM>"'),
    ],
)
def test_when_every_upload_errored_it_is_sent_again_not_finalised(roots, platform, command):
    """`final` ranks nothing then (no_sealed_readings: ... errored on the platform)."""
    _, paths_t = _uploaded_cand(roots, platform=platform)
    write_ledger_row(paths_t, _profile_of(roots), "errored", "s1")
    (item,) = final_items(_inputs(roots))
    assert item.subject == "s1"
    assert item.command == command
    assert "errored" in item.why


def test_only_probes_uploaded_leaves_gate_6_not_yet(roots):
    _uploaded_cand(roots, kind="probe")
    report = build_report(_inputs(roots))
    assert [i for i in report.items if i.step == "final"] == []
    assert report.gates[5].state == "not_yet"


def test_a_stale_sealed_reading_is_measured_again(roots):
    paths, _ = _uploaded_cand(roots)
    write_reading(paths, "cand", "holdout")
    replace_predictions(roots, "cand", "holdout")
    (item,) = final_items(_inputs(roots))
    assert "--unseal" in item.command


def test_a_partial_sealed_reading_is_measured_again(roots):
    paths, _ = _uploaded_cand(roots)
    write_reading(paths, "cand", "holdout", n_samples=1)
    (item,) = final_items(_inputs(roots))
    assert "--unseal" in item.command


def test_a_run_without_sealed_predictions_ingests_them_first(roots):
    paths, paths_t = _side(roots)
    write_run(roots, "cand")
    _stage(roots, paths_t, eval_run="cand")
    _upload(roots, paths_t)
    (item,) = final_items(_inputs(roots))
    assert item.command.startswith(
        "mlverify eval ingest --run cand --dataset demo --plan fixed-v1 --subset holdout"
    )
    assert "--trained-on" not in item.command  # an existing run keeps its trained_on


def test_the_unseal_carries_the_profiles_metric_params(roots, param_metric):
    paths, _ = _uploaded_cand(roots, metric=param_metric, metric_params={"k": "2"})
    write_reading(paths, "cand", "holdout", metric=param_metric)  # default k=1: not this key
    (item,) = final_items(_inputs(roots))
    assert item.command.endswith(
        f'--metrics {param_metric} --unseal --reason "<why now>" --params k=2'
    )
    write_reading(paths, "cand", "holdout", metric=param_metric, params={"k": "2"})
    (item,) = final_items(_inputs(roots))
    assert item.command == FINAL_DRY


def test_best_boards_ask_for_the_selection_after_final(roots):
    _, paths_t = _side(roots, board_rule="best")
    _stage(roots, paths_t)
    _stage(roots, paths_t, sid="s2")
    _upload(roots, paths_t)
    _upload(roots, paths_t, sid="s2")
    _final(roots, paths_t, chosen=("s1", "s2"))
    (item,) = final_items(_inputs(roots))
    assert item.command == "mlverify submit select --dataset demo-test --record s1,s2"


def _best_final(roots):
    _, paths_t = _side(roots, board_rule="best")
    _stage(roots, paths_t)
    _stage(roots, paths_t, sid="s2")
    _upload(roots, paths_t)
    _upload(roots, paths_t, sid="s2")
    return paths_t


def test_a_selection_that_differs_from_the_final_is_asked_for_again(roots):
    paths_t = _best_final(roots)
    _final(roots, paths_t, chosen=("s1",))
    profile = _profile_of(roots)
    write_ledger_row(paths_t, profile, "selected", None, chosen=["s2"], ts=LATER)
    (item,) = final_items(_inputs(roots))
    assert item.command == "mlverify submit select --dataset demo-test --record s1"
    assert "not the final pick" in item.why
    write_ledger_row(paths_t, profile, "selected", None, chosen=[], ts=LATER)  # --none
    (item,) = final_items(_inputs(roots))
    assert item.command == "mlverify submit select --dataset demo-test --record s1"
    write_ledger_row(paths_t, profile, "selected", None, chosen=["s1"], ts=LATER)
    assert final_items(_inputs(roots)) == []


def test_a_selection_recorded_before_the_final_closes_it_when_it_is_the_same(roots):
    """`select --record` of the set already recorded writes no row, so a time rule could never
    close the gate; what counts is that the platform holds the final pick."""
    paths_t = _best_final(roots)
    profile = _profile_of(roots)
    write_ledger_row(paths_t, profile, "selected", None, chosen=["s1"], ts=TS)
    _final(roots, paths_t, chosen=("s1",))
    assert final_items(_inputs(roots)) == []


def test_last_boards_need_no_selection(roots):
    _, paths_t = _side(roots, board_rule="last")
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    assert final_items(_inputs(roots)) == []


@pytest.mark.parametrize(
    ("platform", "command"),
    [
        ("kaggle", 'mlverify submit upload --dataset demo-test --id s1 --force "final re-send"'),
        ("manual", 'mlverify submit record --dataset demo-test --id s1 --at "<YYYY-MM-DD HH:MM>"'),
    ],
)
def test_last_boards_resend_the_pick_when_another_upload_is_last(roots, platform, command):
    _, paths_t = _side(roots, board_rule="last", platform=platform)
    profile = _profile_of(roots)
    _stage(roots, paths_t)
    _stage(roots, paths_t, sid="s2")
    write_ledger_row(paths_t, profile, "uploaded", "s1", at=TS)
    write_ledger_row(paths_t, profile, "uploaded", "s2", at=LATER)
    _final(roots, paths_t, chosen=("s1",))
    (item,) = final_items(_inputs(roots))
    assert item.subject == "s1"
    assert item.command == command
    past = replace(_inputs(roots), now="2027-01-01T00:00:00.000Z")
    assert final_items(replace(past, test=_with_deadline(past.test))) == []


def _with_deadline(test):
    profile = test.profile.model_copy(update={"deadline": "2026-12-01T00:00:00Z"})
    return replace(test, profile=profile)


def test_after_final_the_manifest_is_next(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    (item,) = backup_items(_inputs(roots))
    assert item.command == "mlverify backup manifest --dataset demo-test --conclusion all"


def test_a_manifest_is_pushed_then_verified(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    write_backup_row(paths_t, "manifest", "m1")
    (item,) = backup_items(_inputs(roots))
    assert "--manifest m1 --dest <dest>" in item.command
    write_backup_row(paths_t, "push", "m1", dest="remote:x")
    (item,) = backup_items(_inputs(roots))
    assert item.command == (
        "mlverify backup verify --dataset demo-test --manifest m1 --dest remote:x --tier 1"
    )
    write_backup_row(paths_t, "verify", "m1", dest="remote:x", tier=1)
    assert backup_items(_inputs(roots)) == []


def _pushed(roots, **push):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1", dest="remote:x", **push)
    return paths_t


@pytest.mark.parametrize(
    "verify",
    [
        {"drift": 1},
        {"bad_stamps": 2, "first_bad": "x:3"},
        {"incomplete": 1},
        {"copies": {"ok": 0, "missing": 1, "mismatch": 0, "absent": 0}},
        {"copies": {"ok": 0, "missing": 0, "mismatch": 1, "absent": 0}},
        {"copies": None, "error": "rclone: timeout"},
        {"dest": None},
        {"dest": "elsewhere:y"},
        {"tier": 1},
    ],
    ids=[
        "drift",
        "bad-stamps",
        "incomplete",
        "missing-copy",
        "mismatched-copy",
        "error",
        "no-dest",
        "other-dest",
        "lower-tier",
    ],
)
def test_a_verify_that_found_something_is_not_a_good_verify(roots, verify):
    paths_t = _pushed(roots, tier=2)
    write_backup_row(paths_t, "verify", "m1", **{"dest": "remote:x", **verify})
    (item,) = backup_items(_inputs(roots))
    assert item.command == (
        "mlverify backup verify --dataset demo-test --manifest m1 --dest remote:x --tier 2"
    )


def test_a_clean_verify_at_the_push_tier_closes_gate_7(roots):
    paths_t = _pushed(roots, tier=2)
    write_backup_row(paths_t, "verify", "m1", dest="remote:x", tier=2)
    assert backup_items(_inputs(roots)) == []


def test_a_failed_verify_asks_to_verify_again(roots):
    paths_t = _pushed(roots)
    write_backup_row(paths_t, "verify", "m1", dest="remote:x", drift=1)
    (item,) = backup_items(_inputs(roots))
    assert "mlverify backup verify" in item.command


def test_a_push_that_failed_is_pushed_again(roots):
    _pushed(roots, tier=3, failed=["data/a"], verified=0)
    (item,) = backup_items(_inputs(roots))
    assert item.command == (
        "mlverify backup push --dataset demo-test --manifest m1 --dest remote:x --tier 3"
    )


def test_a_manifest_older_than_the_final_asks_for_a_new_one(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    write_backup_row(paths_t, "manifest", "m0", ts="2026-10-31T00:00:00.000Z")
    write_backup_row(paths_t, "push", "m0", ts="2026-10-31T00:00:00.000Z")
    write_backup_row(paths_t, "verify", "m0", ts="2026-10-31T00:00:00.000Z")
    _final(roots, paths_t)
    (item,) = backup_items(_inputs(roots))
    assert item.command == "mlverify backup manifest --dataset demo-test --conclusion all"
    assert "before the final" in item.why


def test_nothing_after_stage_without_a_test_dataset(roots):
    write_dataset(roots)
    inputs = inputs_for(roots)
    assert inputs.test is None
    assert upload_items(inputs) == []
    assert final_items(inputs) == []
    assert backup_items(inputs) == []


def test_a_value_is_a_placeholder_only_when_the_whole_value_is():
    assert quote("<claim-id>") == "<claim-id>"
    assert quote("<manifest|x>") == "<manifest|x>"
    assert quote("<a> ; x >") != "<a> ; x >"
    assert quote("<a> ; x >").startswith("'")


def test_a_claim_on_an_unknown_run_does_not_say_it_does_not_exist(roots):
    paths = write_dataset(roots)
    write_run(roots, "baseline")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    (item,) = judge_items(inputs_for(roots))
    assert "does not exist" not in item.why
    assert "no run card" in item.why
