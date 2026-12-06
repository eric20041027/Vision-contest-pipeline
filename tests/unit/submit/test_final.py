from datetime import timedelta

import pytest

from helpers import noisy_predictions
from mlverify.code.snapshot import KIND
from mlverify.core.config import dump_yaml_model
from mlverify.core.errors import IntegrityError, ValidationFailed
from mlverify.core.paths import artifact_dir
from mlverify.core.time import parse_stamp, stamp, utc_now
from mlverify.data.access.access import DatasetAccess
from mlverify.measure.ledger import JUDGEMENTS_LEDGER, append_row
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.prereg import claim_shas, prereg_path
from mlverify.measure.provenance import attach_receipts
from mlverify.measure.runs import load_run, save_run
from mlverify.submit import kernel
from mlverify.submit.actions import record, score
from mlverify.submit.final import count_unseals, final, lock, next_step_hint, rank_key, unlock
from mlverify.submit.gate import latest_judgements
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.profile import init_profile
from mlverify.submit.schema import FinalEntry, LedgerRow, PlatformProfile
from mlverify.submit.stage import StageSpec, load_staged, stage
from submit_fixtures import (
    EVAL,
    STAMP,
    TEST,
    code_snapshot,
    ingest_run,
    log_claim,
    seed_eval_runs,
    seed_judgements,
    seed_test_runs,
    selected_row,
    tie_code,
)


def _profile(**over) -> PlatformProfile:
    base = dict(
        dataset=TEST,
        eval_dataset=EVAL,
        plan_id="fixed-v1",
        sealed_subset="holdout",
        platform="manual",
        board_rule="last",
        metric="accuracy",
        writer="scores_csv",
        created_at=STAMP,
    )
    return PlatformProfile(**{**base, **over})


def _kw(pair):
    return {"data_root": pair.roots.data, "configs_root": pair.roots.configs}


def _measure_holdout(pair, run):
    measure_run(
        MeasureSpec(
            run_id=run,
            metrics=["accuracy"],
            subsets=["holdout"],
            unseal=True,
            reason="final pick",
            **_kw(pair),
        )
    )


@pytest.fixture
def uploaded(pair):
    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=False)
    init_profile(_profile(), **_kw(pair))
    seed_test_runs(pair)
    for sid, eval_run, test_run, kind in (
        ("S1", "good", "good.test", "candidate"),
        ("S2", "bad", "bad.test", "baseline"),
        ("S3", "bad", "bad.test", "probe"),
    ):
        stage(
            StageSpec(
                dataset=TEST,
                submission_id=sid,
                eval_run=eval_run,
                test_run=test_run,
                kind=kind,
                reason=None if kind == "candidate" else "why",
                **_kw(pair),
            )
        )
        now = utc_now().strftime("%Y-%m-%d %H:%M:%S")
        record(TEST, sid, now, tz="utc", **_kw(pair))
    score(TEST, "S1", public=0.8, **_kw(pair))
    score(TEST, "S2", public=0.9, **_kw(pair))
    return pair


def test_final_needs_sealed_readings(uploaded):
    with pytest.raises(ValidationFailed, match="no_sealed_readings"):
        final(TEST, **_kw(uploaded))
    assert SubmissionLedger(uploaded.test_paths.configs_submissions_log).of("final") == []


def test_final_picks_by_sealed_not_public(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    dry = final(TEST, dry_run=True, **_kw(uploaded))
    assert dry.chosen == ["S1"] and not dry.written and dry.needs_reupload == "S1"
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    assert led.of("final") == [] and led.lock_state() is None
    res = final(TEST, **_kw(uploaded))
    assert res.written and res.chosen == ["S1"] and res.unranked == []
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].eligible and table["S1"].sealed_value == 1.0 and table["S1"].public == 0.8
    assert table["S2"].eligible and table["S2"].sealed_value < 1.0 and table["S2"].public == 0.9
    assert not table["S3"].eligible and table["S3"].why == "probe"
    assert res.row.holdout_unseals >= 3 and res.row.metric == "accuracy"
    for sid in ("S1", "S2", "S3"):
        assert table[sid].staged_at == load_staged(uploaded.test_paths, sid).staged_at
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    assert led.lock_state().reason == "final" and led.latest_final().chosen == ["S1"]
    with pytest.raises(ValidationFailed, match="locked"):
        final(TEST, **_kw(uploaded))
    with pytest.raises(ValidationFailed, match="locked"):
        stage(
            StageSpec(
                dataset=TEST,
                submission_id="S4",
                eval_run="good",
                test_run="good.test",
                **_kw(uploaded),
            )
        )
    now = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    out = record(TEST, "S1", now, tz="utc", **_kw(uploaded))
    assert out.row.submission_id == "S1"
    with pytest.raises(ValidationFailed, match="locked"):
        record(TEST, "S2", now, tz="utc", **_kw(uploaded))


def test_stale_and_slots(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    ds, plan = uploaded.eval_ds, uploaded.eval_plan
    samples = ds.subset("holdout", plan, unseal=True, reason="t", paths=uploaded.eval_paths)
    ingest_run(
        uploaded,
        "good",
        ds,
        "fixed-v1",
        "holdout",
        noisy_predictions(samples, ds.card, seed=42, flip=1.0),
        weights=uploaded.weights["good"],
        trained_on=("train",),
        replace=True,
    )
    res = final(TEST, slots=2, dry_run=True, **_kw(uploaded))
    assert res.unranked == ["S1"] and res.chosen == ["S2"]
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].why == "stale_reading"
    assert count_unseals(uploaded.eval_paths, "fixed-v1", "holdout") >= 4


def test_lock_and_unlock(uploaded):
    row = lock(TEST, "R0 protocol", **_kw(uploaded))
    assert row.event == "lock" and row.reason == "R0 protocol"
    with pytest.raises(ValidationFailed, match="locked"):
        lock(TEST, "again", **_kw(uploaded))
    assert unlock(TEST, "deadline extended", **_kw(uploaded)).event == "unlock"
    with pytest.raises(ValidationFailed, match="not_locked"):
        unlock(TEST, "again", **_kw(uploaded))


def test_final_rejects_slots_below_one(uploaded):
    with pytest.raises(ValidationFailed, match="slots: must be >= 1"):
        final(TEST, slots=0, dry_run=True, **_kw(uploaded))
    with pytest.raises(ValidationFailed, match="slots: must be >= 1"):
        final(TEST, slots=-1, dry_run=True, **_kw(uploaded))
    assert SubmissionLedger(uploaded.test_paths.configs_submissions_log).of("final") == []


def _entry(sid: str, sealed: float | None, public: float | None, staged_at: str) -> FinalEntry:
    return FinalEntry(
        submission_id=sid,
        eligible=True,
        why="",
        sealed_value=sealed,
        public=public,
        staged_at=staged_at,
    )


def test_rank_key():
    t1, t2 = "2026-01-01T00:00:00.000Z", "2026-01-02T00:00:00.000Z"

    # sign +1: higher sealed first, then higher public, then earlier staged_at.
    entries = [
        _entry("a", 0.5, 0.1, t1),
        _entry("b", 0.9, 0.2, t2),
        _entry("c", 0.9, 0.2, t1),
        _entry("d", 0.9, 0.4, t1),
    ]
    ranked = sorted(entries, key=rank_key(1.0))
    assert [e.submission_id for e in ranked] == ["d", "c", "b", "a"]

    # sign -1: lower sealed first, then LOWER public.
    entries2 = [
        _entry("a", 0.9, 0.1, t1),
        _entry("b", 0.5, 0.4, t1),
        _entry("c", 0.5, 0.2, t1),
    ]
    ranked2 = sorted(entries2, key=rank_key(-1.0))
    assert [e.submission_id for e in ranked2] == ["c", "b", "a"]

    # public=None sorts after any number, whichever direction the metric goes.
    tied = [_entry("has_public", 0.5, 0.3, t1), _entry("no_public", 0.5, None, t1)]
    assert [e.submission_id for e in sorted(tied, key=rank_key(1.0))] == [
        "has_public",
        "no_public",
    ]
    assert [e.submission_id for e in sorted(tied, key=rank_key(-1.0))] == [
        "has_public",
        "no_public",
    ]


def test_final_recomputes_provenance_and_drops_candidates_below_the_bar(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    dump_yaml_model(_profile(require_provenance="receipt"), uploaded.test_paths.submit_yaml)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].why == "provenance_required" and table["S1"].provenance == "declared"
    assert table["S2"].eligible and table["S2"].provenance == "declared"  # baseline: waived
    assert res.chosen == ["S2"]
    with DatasetAccess.open(
        EVAL,
        "fixed-v1",
        subsets={"train"},
        purpose="train",
        run_id="good",
        data_root=uploaded.roots.data,
        configs_root=uploaded.roots.configs,
    ) as access:
        list(access.iter("train"))
    card = attach_receipts(
        load_run(uploaded.roots.data, "good"), [access.receipt_id], data_root=uploaded.roots.data
    )
    save_run(uploaded.roots.data, card)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].eligible and table["S1"].provenance == "receipt"
    assert res.chosen == ["S1"]


def test_final_drops_a_candidate_whose_receipt_read_the_sealed_subset(uploaded):
    """T3 (Task 10 minor): the `observed_sealed` branch was untested. A candidate whose run
    peeked at the sealed holdout through a receipt must be dropped even under the default
    profile (require_provenance declared, which never blocks eligibility on grade alone), and a
    baseline stays exempt from the check entirely."""
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    with DatasetAccess.open(
        EVAL,
        "fixed-v1",
        subsets={"holdout"},
        purpose="custom",
        run_id="good",
        unseal_reason="peek",
        caller="t",
        data_root=uploaded.roots.data,
        configs_root=uploaded.roots.configs,
    ) as access:
        list(access.iter("holdout"))
    card = attach_receipts(
        load_run(uploaded.roots.data, "good"), [access.receipt_id], data_root=uploaded.roots.data
    )
    save_run(uploaded.roots.data, card)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].why == "observed_sealed" and not table["S1"].eligible
    assert table["S2"].eligible


def _errored(sid, at) -> LedgerRow:
    """What sync writes for an entry the platform finished without a score (VCP-048)."""
    return LedgerRow(
        event="errored",
        ts=stamp(),
        submission_id=sid,
        source="platform",
        at=at,
        platform_ref=f"e-{sid}",
        platform_status="SubmissionStatus.COMPLETE",
    )


@pytest.mark.parametrize(("failed", "chosen"), [("S1", "S2"), ("S2", "S1")])
def test_final_does_not_rank_an_id_whose_newest_upload_errored(uploaded, failed, chosen):
    """spec 2026-10-09 §4.5: a candidate or baseline whose newest upload has no result on the
    platform is not ranked, why=errored, and is listed among the unranked; a probe stays a
    probe (probe, not_uploaded, errored, in that order)."""
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    for sid in (failed, "S3"):
        led.append(_errored(sid, led.uploads(sid)[0].at))
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert (table[failed].eligible, table[failed].why) == (False, "errored")
    assert table[failed].sealed_value is None and table[failed].provenance is None
    assert table["S3"].why == "probe"
    assert res.chosen == [chosen] and res.unranked == [failed]


def test_no_ranked_entry_because_of_errors_says_so_beside_no_sealed_readings(uploaded):
    """Review Minor 3: when the uploads errored on the platform, unsealing the holdout is not
    the advice; the FAIL keeps its word and says how many errored. The unseal hint stays only
    for entries that did not error."""
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    led.append(_errored("S1", led.uploads("S1")[0].at))
    with pytest.raises(ValidationFailed) as ei:
        final(TEST, dry_run=True, **_kw(uploaded))
    message = str(ei.value)
    assert message.startswith("no_sealed_readings: ")
    assert "1 of them errored on the platform (S1)" in message
    assert "--unseal" in message  # S2 has no sealed reading yet
    led.append(_errored("S2", led.uploads("S2")[0].at))
    with pytest.raises(ValidationFailed) as ei:
        final(TEST, dry_run=True, **_kw(uploaded))
    message = str(ei.value)
    assert message.startswith("no_sealed_readings: ")
    assert "2 of them errored on the platform (S1, S2)" in message
    assert "--unseal" not in message
    assert SubmissionLedger(uploaded.test_paths.configs_submissions_log).of("final") == []


def test_final_ranks_an_id_sent_again_and_scored_after_it_errored(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    first = led.uploads("S1")[0].at
    led.append(_errored("S1", first))
    assert final(TEST, dry_run=True, **_kw(uploaded)).chosen == ["S2"]
    again = stamp(parse_stamp(str(first)) + timedelta(minutes=30))
    led.append(
        LedgerRow(
            event="uploaded",
            ts=stamp(),
            submission_id="S1",
            at=again,
            source="manual",
            confirmed=True,
            profile_sha256="p" * 64,
        )
    )
    score(TEST, "S1", public=0.85, **_kw(uploaded))
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].eligible and table["S1"].why == "" and res.chosen == ["S1"]
    assert res.unranked == []


def test_final_reads_a_kernel_submission_the_way_stage_recorded_it(pair):
    """VCP-036: `final` re-reads provenance over the eval run and every weights run of a
    kernel submission, so its table and stage.json agree on the grade."""
    seed_eval_runs(pair)
    seed_judgements(pair)
    init_profile(_profile(submission_kind="kernel", writer=None), **_kw(pair))
    stage(
        StageSpec(
            dataset=TEST,
            submission_id="K1",
            eval_run="good",
            kernel="u/nb",
            version=3,
            weights=["good"],
            **_kw(pair),
        )
    )
    record(TEST, "K1", utc_now().strftime("%Y-%m-%d %H:%M:%S"), tz="utc", **_kw(pair))
    _measure_holdout(pair, "good")

    res = final(TEST, dry_run=True, **_kw(pair))
    entry = {e.submission_id: e for e in res.row.table}["K1"]

    assert entry.eligible
    assert entry.provenance == load_staged(pair.test_paths, "K1").provenance == "declared"


# --- 0.16.0: final reads the recorded selection (spec 2026-10-30 §3.5) -----------------------


def _best(pair):
    """The board takes a ticked selection (``best``), with both holdouts read."""
    dump_yaml_model(_profile(board_rule="best"), pair.test_paths.submit_yaml)
    _measure_holdout(pair, "good")
    _measure_holdout(pair, "bad")


def test_final_on_best_prints_next_and_warns_only_when_the_recorded_selection_differs(uploaded):
    _best(uploaded)
    dry = final(TEST, dry_run=True, **_kw(uploaded))
    assert dry.selection is None and dry.recorded is None
    command = "mlverify submit select --dataset beach-test --record S1"
    assert dry.next_step == f"select S1 on the platform, then: {command}"
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    led.append(selected_row(["S2"]))
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert res.selection == "differs" and res.recorded == ["S2"]
    assert res.row.model_dump_json(exclude={"ts"}) == dry.row.model_dump_json(
        exclude={"ts"}
    )  # golden
    led.append(selected_row(["S1"]))
    done = final(TEST, **_kw(uploaded))
    assert done.selection is None and done.next_step is not None and done.chosen == ["S1"]
    assert done.row.model_dump_json(exclude={"ts"}) == dry.row.model_dump_json(exclude={"ts"})


def test_final_compares_labels_and_an_empty_selection_differs(uploaded):
    _best(uploaded)
    plain = final(TEST, dry_run=True, **_kw(uploaded))
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    led.append(selected_row(["S1@7"]))  # the same label as the choice: one shot of S1
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert res.selection is None and res.recorded is None
    other = selected_row(["S2@9"])  # recorded as said; compared as the label S2
    led.append(other)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert (res.selection, res.recorded, res.resolved, res.recorded_at) == (
        "differs",
        ["S2@9"],
        ["S2"],
        other.ts,
    )
    sel = selected_row([])  # nothing ticked is a selection that is not the choice
    led.append(sel)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert (res.selection, res.recorded, res.resolved, res.recorded_at) == (
        "differs",
        [],
        [],
        sel.ts,
    )
    assert res.row.model_dump_json(exclude={"ts"}) == plain.row.model_dump_json(
        exclude={"ts"}
    )  # golden


def test_final_on_last_has_no_next_step_and_no_selection(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    plain = final(TEST, dry_run=True, **_kw(uploaded))
    SubmissionLedger(uploaded.test_paths.configs_submissions_log).append(selected_row(["S2"]))
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert res.selection is None and res.next_step is None and res.recorded is None
    assert res.row.model_dump_json(exclude={"ts"}) == plain.row.model_dump_json(exclude={"ts"})
    assert plain.next_step is None


def test_next_step_hint_joins_every_chosen_id():
    assert (
        next_step_hint(_profile(board_rule="best"), ["S1", "S2"])
        == "select S1,S2 on the platform, then: mlverify submit select --dataset beach-test "
        "--record S1,S2"
    )


# --- 0.18.0: final re-reads the code grade (spec 2026-10-31 §5.8) -----------------------------

FINAL_ENTRY_KEYS = {
    "submission_id",
    "eligible",
    "why",
    "sealed_value",
    "sealed_reading_id",
    "public",
    "staged_at",
    "provenance",
}


def test_final_marks_code_required(uploaded):
    """S1 was staged while the profile asked for nothing; the profile now asks for a snapshot, so
    `final` reads the grade again: S1 (a candidate) drops out, the baseline S2 stays, and the
    table keeps the shape it had."""
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    assert load_staged(uploaded.test_paths, "S1").code == "declared"
    plain = final(TEST, dry_run=True, **_kw(uploaded))
    dump_yaml_model(_profile(require_code="snapshot"), uploaded.test_paths.submit_yaml)

    res = final(TEST, dry_run=True, **_kw(uploaded))

    table = {e.submission_id: e for e in res.row.table}
    assert table["S1"].why == "code_required" and not table["S1"].eligible
    assert table["S2"].eligible and table["S3"].why == "probe"
    assert res.chosen == ["S2"] and res.unranked == ["S1"]
    assert all(set(e.model_dump(mode="json")) == FINAL_ENTRY_KEYS for e in res.row.table)
    assert {e.submission_id: e.provenance for e in res.row.table} == {
        e.submission_id: e.provenance for e in plain.row.table
    }

    tie_code(uploaded, "good", code_snapshot(uploaded))  # one run of the two is not enough
    assert {e.submission_id: e.why for e in final(TEST, dry_run=True, **_kw(uploaded)).row.table}[
        "S1"
    ] == "code_required"
    tie_code(uploaded, "good.test", code_snapshot(uploaded))
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert {e.submission_id: e.eligible for e in res.row.table}["S1"] and res.chosen == ["S1"]


def test_final_reads_the_kernel_snapshot_as_stage_recorded_it(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    init_profile(
        _profile(submission_kind="kernel", writer=None, require_code="snapshot"), **_kw(pair)
    )
    tie_code(pair, "good", code_snapshot(pair))
    snap = code_snapshot(pair, "notebook", b"NOTEBOOK = 1")
    for sid, code in (("K1", snap), ("K2", None)):
        spec = StageSpec(
            dataset=TEST,
            submission_id=sid,
            eval_run="good",
            kernel="u/nb",
            version=3,
            weights=["good"],
            kind="candidate" if code else "baseline",
            reason=None if code else "why",
            code=code,
            **_kw(pair),
        )
        stage(spec)
        record(TEST, sid, utc_now().strftime("%Y-%m-%d %H:%M:%S"), tz="utc", **_kw(pair))
    _measure_holdout(pair, "good")

    res = final(TEST, dry_run=True, **_kw(pair))
    assert {e.submission_id: e.eligible for e in res.row.table} == {"K1": True, "K2": True}

    # the snapshot K1 names stops holding: the notebook's code can no longer be shown
    (artifact_dir(pair.roots.data, KIND, snap) / "files" / "a.py").write_bytes(b"NOTEBOOK = 2")
    res = final(TEST, dry_run=True, **_kw(pair))
    assert {e.submission_id: e.why for e in res.row.table}["K1"] == "code_required"
    assert res.chosen == ["K2"]


def test_final_does_not_look_at_the_code_when_the_profile_does_not_ask(uploaded, monkeypatch):
    """`declared` is the default and nothing is below it: not a single run is graded."""
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")

    def boom(*args, **kwargs):
        raise AssertionError("code_info called")

    monkeypatch.setattr(kernel, "code_info", boom)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert res.chosen == ["S1"]


def test_final_warns_about_a_baseline_that_read_the_sealed_subset(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    with DatasetAccess.open(
        EVAL,
        "fixed-v1",
        subsets={"holdout"},
        purpose="custom",
        run_id="bad",
        unseal_reason="peek",
        caller="t",
        data_root=uploaded.roots.data,
        configs_root=uploaded.roots.configs,
    ) as access:
        list(access.iter("holdout"))
    card = attach_receipts(
        load_run(uploaded.roots.data, "bad"), [access.receipt_id], data_root=uploaded.roots.data
    )
    save_run(uploaded.roots.data, card)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    table = {e.submission_id: e for e in res.row.table}
    assert table["S2"].eligible
    seen = [w for w in res.warnings if w.startswith("observed_sealed: ")]
    assert len(seen) == 1 and "S2" in seen[0]


def test_final_does_not_rank_a_baseline_that_later_failed_its_claim(uploaded):
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    judged = latest_judgements(uploaded.eval_paths)["p-good"]
    # A row counts only under the claim text it records (C-3), so p-late is registered here.
    log_claim(uploaded, "p-late", "bad", "good")
    late = judged.model_copy(
        update={
            "prereg_id": "p-late",
            "candidate_run": "bad",
            "baseline_run": "good",
            "verdict": "FAIL",
            "prereg_sha256": claim_shas(uploaded.eval_paths)["p-late"],
        }
    )
    append_row(uploaded.eval_paths.measure_dir / JUDGEMENTS_LEDGER, late)
    res = final(TEST, dry_run=True, **_kw(uploaded))
    entry = next(e for e in res.row.table if e.submission_id == "S2")
    assert entry.eligible is False and entry.why == "failed_candidate"
    assert res.chosen == ["S1"] and "S2" in res.unranked


def test_final_does_not_rank_a_baseline_whose_claim_was_measured_and_never_judged(uploaded):
    """S2 was staged as a baseline before any claim named its run; `stage` would refuse it now,
    so `final` does not rank it either."""
    _measure_holdout(uploaded, "good")
    _measure_holdout(uploaded, "bad")
    log_claim(uploaded, "p-open", "bad", "good")
    res = final(TEST, dry_run=True, **_kw(uploaded))
    entry = next(e for e in res.row.table if e.submission_id == "S2")
    assert entry.eligible is False and entry.why == "unjudged_candidate"
    assert res.chosen == ["S1"] and "S2" in res.unranked


def test_final_reads_the_claims_only_for_a_baseline_it_could_rank(uploaded):
    """A claim file that cannot be trusted stops `final` when a baseline's standing depends on
    the claims, and not before: S2 has no sealed reading yet, so nothing is asked of them."""
    _measure_holdout(uploaded, "good")
    log_claim(uploaded, "p-open", "bad", "good")
    path = prereg_path(uploaded.eval_paths, "p-open")
    path.write_bytes(path.read_bytes() + b"\n")
    res = final(TEST, dry_run=True, **_kw(uploaded))
    assert res.chosen == ["S1"]
    _measure_holdout(uploaded, "bad")
    with pytest.raises(IntegrityError, match="^mismatch: .*'p-open'"):
        final(TEST, dry_run=True, **_kw(uploaded))


def test_nothing_ranked_does_not_send_a_claim_held_baseline_to_unseal(uploaded):
    """S2 has a usable sealed reading; what keeps it out is its run's open claim."""
    _measure_holdout(uploaded, "bad")
    log_claim(uploaded, "p-open", "bad", "good")
    with pytest.raises(ValidationFailed, match="^no_sealed_readings: ") as ei:
        final(TEST, dry_run=True, **_kw(uploaded))
    message = str(ei.value)
    assert "S2 (unjudged_candidate)" in message and "never judged" in message
    assert "--unseal" in message  # for S1, which has no sealed reading
    _measure_holdout(uploaded, "good")
    led = SubmissionLedger(uploaded.test_paths.configs_submissions_log)
    led.append(_errored("S1", led.uploads("S1")[0].at))
    with pytest.raises(ValidationFailed) as ei:
        final(TEST, dry_run=True, **_kw(uploaded))
    message = str(ei.value)
    assert "1 of them errored" in message and "S2 (unjudged_candidate)" in message
    assert "--unseal" not in message
