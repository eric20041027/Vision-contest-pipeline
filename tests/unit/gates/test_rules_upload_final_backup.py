"""Gates 5 to 7 of `vcp next`: upload, final, backup (plus two fixes to the eval-side rules)."""

from __future__ import annotations

import pytest

from vcp.gates.rules_eval import judge_items, quote
from vcp.gates.rules_submit import backup_items, final_items, upload_items

from .builders import (
    inputs_for,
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
    assert item.command == "vcp submit verify --dataset demo-test --id s1"
    assert item.then is not None
    assert item.then.startswith("vcp submit record --dataset demo-test --id s1 --at")


def test_kaggle_uploads_instead_of_recording(roots):
    _, paths_t = _side(roots, platform="kaggle")
    _stage(roots, paths_t)
    (item,) = upload_items(_inputs(roots))
    assert item.then == "vcp submit upload --dataset demo-test --id s1"


def test_an_uploaded_submission_needs_no_upload(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    assert upload_items(_inputs(roots)) == []


def test_final_first_needs_a_sealed_reading(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t, eval_run="cand")
    _upload(roots, paths_t)
    (item,) = final_items(_inputs(roots))
    assert item.step == "final"
    assert item.subject == "cand"
    assert "--subsets holdout --metrics accuracy --unseal --reason" in item.command


def test_with_sealed_readings_the_final_pick_is_next(roots):
    paths, paths_t = _side(roots)
    _stage(roots, paths_t, eval_run="cand")
    _upload(roots, paths_t)
    write_reading(paths, "cand", "holdout")
    (item,) = final_items(_inputs(roots))
    assert item.command == "vcp submit final --dataset demo-test"


def test_probes_do_not_need_sealed_readings(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t, kind="probe", eval_run="cand")
    _upload(roots, paths_t)
    (item,) = final_items(_inputs(roots))
    assert item.command == "vcp submit final --dataset demo-test"


def test_best_boards_ask_for_the_selection_after_final(roots):
    _, paths_t = _side(roots, board_rule="best")
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t, chosen=("s1", "s2"))
    (item,) = final_items(_inputs(roots))
    assert item.command == "vcp submit select --dataset demo-test --record s1,s2"


def test_last_boards_need_no_selection(roots):
    _, paths_t = _side(roots, board_rule="last")
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    assert final_items(_inputs(roots)) == []


def test_after_final_the_manifest_is_next(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    (item,) = backup_items(_inputs(roots))
    assert item.command == "vcp backup manifest --dataset demo-test --conclusion all"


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
    assert item.command.endswith("--dest remote:x")
    assert "vcp backup verify" in item.command
    write_backup_row(paths_t, "verify", "m1", dest="remote:x")
    assert backup_items(_inputs(roots)) == []


@pytest.mark.xfail(strict=True, reason="a verify row has no `failed`; the next commit reads it")
def test_a_failed_verify_asks_to_verify_again(roots):
    _, paths_t = _side(roots)
    _stage(roots, paths_t)
    _upload(roots, paths_t)
    _final(roots, paths_t)
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1", dest="remote:x")
    write_backup_row(paths_t, "verify", "m1", dest="remote:x", drift=1)
    (item,) = backup_items(_inputs(roots))
    assert "vcp backup verify" in item.command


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
