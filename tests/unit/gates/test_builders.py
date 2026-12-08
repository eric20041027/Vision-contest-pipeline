"""The test builders write what the real commands write (field sets, hashes, companion rows)."""

from __future__ import annotations

import json

from mlverify.data.split import load_plan
from mlverify.fuse.build import load_record
from mlverify.measure.runs import FUSE_FRAMEWORK, load_run
from mlverify.submit.ledger import SubmissionLedger

from .builders import (
    fuse_ablate,
    inputs_for,
    ledger_path,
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


def _keys(path, event):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [set(r) for r in rows if r["event"] == event]


def test_an_ingested_run_has_hashed_prediction_files(roots):
    write_dataset(roots)
    card = write_run(roots, "r")
    assert set(card.predictions) == {"valA", "valB"}
    loaded = load_run(roots.data, "r")
    assert loaded.predictions["valA"].sha256 == card.predictions["valA"].sha256
    assert (roots.data / "runs" / "r" / "predictions" / "valA.jsonl").is_file()


def test_a_train_run_card_has_no_predictions_yet(roots):
    write_dataset(roots)
    card = write_train_run(roots, "t")
    assert card.predictions == {}
    assert card.source.config_hash


def test_a_reading_carries_the_cards_sha_and_the_subset_size(roots):
    paths = write_dataset(roots)
    card = write_run(roots, "r")
    reading = write_reading(paths, "r", "valA")
    assert reading.prediction_sha == card.predictions["valA"].sha256
    assert reading.n_samples == len(load_plan(paths, "fixed-v1").ids_in("valA"))
    new = replace_predictions(roots, "r", "valA")
    assert new.predictions["valA"].sha256 != reading.prediction_sha


def test_a_judgement_names_the_readings_it_rests_on(roots):
    paths = write_dataset(roots)
    write_run(roots, "b")
    write_run(roots, "c")
    ids = {write_reading(paths, run, s).reading_id for run in ("b", "c") for s in ("valA", "valB")}
    write_prereg(paths, "p1", baseline="b", candidate="c")
    j = write_judgement(paths, "p1", "PASS")
    assert set(j.reading_ids) == ids
    assert (j.baseline_run, j.candidate_run) == ("b", "c")


def test_a_fused_run_has_the_fuse_framework_and_its_record(roots):
    paths = write_dataset(roots)
    write_run(roots, "a")
    write_run(roots, "b")
    card = write_fused_run(roots, "ens", ["a", "b"])
    assert card.run_id == "fuse-ens"
    assert card.source.framework == FUSE_FRAMEWORK
    record = load_record(roots.data, "fuse-ens")
    assert record.recipe_id == "ens"
    assert [m.run for m in record.members] == ["a", "b"]
    claims = fuse_ablate(roots, "ens", ["a", "b"])
    assert [(c.baseline_run, c.candidate_run, c.component) for c in claims] == [
        ("fuse-ens-minus-a", "fuse-ens", "a"),
        ("fuse-ens-minus-b", "fuse-ens", "b"),
    ]
    assert load_run(roots.data, "fuse-ens-minus-a").source.framework == FUSE_FRAMEWORK
    assert paths.prereg_log.is_file()


def test_submit_rows_carry_the_fields_their_commands_write(roots):
    write_dataset(roots)
    paths_t = write_profile(roots, "demo-test", eval_dataset="demo")
    profile = inputs_for(roots, test="demo-test").test.profile
    write_ledger_row(paths_t, profile, "staged", "s1", eval_run="c")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    write_final(paths_t, profile, ["s1"])
    path = ledger_path(paths_t, profile)
    (staged,) = _keys(path, "staged")
    assert {"test_run", "sha256", "md5", "gate", "profile_sha256"} <= staged
    (final,) = _keys(path, "final")
    assert {"chosen", "table", "params", "holdout_unseals"} <= final
    ledger = SubmissionLedger(path)
    assert ledger.lock_state() is not None  # final always locks
    assert ledger.latest_final().table[0].submission_id == "s1"


def test_backup_rows_carry_the_fields_their_commands_write(roots):
    write_dataset(roots)
    paths_t = write_profile(roots, "demo-test", eval_dataset="demo")
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1")
    write_backup_row(paths_t, "verify", "m1")
    write_backup_row(paths_t, "verify", "m1", dest=None)
    (push,) = _keys(paths_t.backup_log, "push")
    assert {"dest", "tier", "pushed", "skipped", "verified", "failed", "bytes"} <= push
    with_dest, without = _keys(paths_t.backup_log, "verify")
    assert {"dest", "tier", "copies", "drift", "bad_stamps"} <= with_dest
    assert "failed" not in with_dest
    assert not {"dest", "tier", "copies"} & without
