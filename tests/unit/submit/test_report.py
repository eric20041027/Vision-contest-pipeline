import shutil
import time
from datetime import timedelta

import pytest

from mlverify.core.time import parse_stamp, stamp, utc_now
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.submit.actions import record, score
from mlverify.submit.final import lock
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.profile import init_profile
from mlverify.submit.report import assign_scores, report, status
from mlverify.submit.schema import LedgerRow, PlatformProfile, Quota
from mlverify.submit.stage import StageSpec, stage
from submit_fixtures import (
    EVAL,
    STAMP,
    TEST,
    foreign_row,
    scored_row,
    seed_eval_runs,
    seed_judgements,
    seed_test_runs,
    selected_row,
    uploaded_row,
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
        quota=Quota(per_day=5, day_tz="UTC"),
        deadline="2999-01-01T00:00:00Z",
        created_at=STAMP,
    )
    return PlatformProfile(**{**base, **over})


def _kw(pair):
    return {"data_root": pair.roots.data, "configs_root": pair.roots.configs}


def _seed(pair, profile):
    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=False)
    init_profile(profile, **_kw(pair))
    seed_test_runs(pair)
    for sid, eval_run, test_run, kind in (
        ("S1", "good", "good.test", "candidate"),
        ("S2", "bad", "bad.test", "baseline"),
    ):
        stage(
            StageSpec(
                dataset=TEST,
                submission_id=sid,
                eval_run=eval_run,
                test_run=test_run,
                kind=kind,
                reason=None if kind == "candidate" else "anchor",
                **_kw(pair),
            )
        )
        now = utc_now().strftime("%Y-%m-%d %H:%M:%S")
        record(TEST, sid, now, tz="utc", **_kw(pair))
    score(TEST, "S1", public=0.8, **_kw(pair))


def test_status_view(pair):
    _seed(pair, _profile())
    st = status(TEST, **_kw(pair))
    assert st.staged == 2 and st.uploaded == 2 and st.foreign == 0
    assert st.quota.used == 2 and st.quota.per_day == 5
    assert st.deadline_in_hours > 24 and st.locked is None
    assert st.current == "S2" and st.unscored == ["S2"]
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    led.append(
        LedgerRow(
            event="foreign",
            ts=led.rows[-1].ts,
            platform_ref="f1",
            file_name="x.csv",
            at="2999-01-01T00:00:00.000Z",
            public=0.95,
        )
    )
    lock(TEST, "r0", **_kw(pair))
    st = status(TEST, **_kw(pair))
    assert st.current == "foreign:f1" and st.locked.reason == "r0" and st.foreign == 1


def test_status_best_board(pair):
    _seed(pair, _profile(board_rule="best"))
    assert status(TEST, **_kw(pair)).current == "S1"
    score(TEST, "S2", public=0.85, **_kw(pair))
    assert status(TEST, **_kw(pair)).current == "S2"


def test_report_is_last_vs_last(pair):
    _seed(pair, _profile())
    score(TEST, "S2", public=0.9, private=0.7, **_kw(pair))
    for run in ("good", "bad"):
        measure_run(
            MeasureSpec(
                run_id=run,
                metrics=["accuracy"],
                subsets=["holdout"],
                unseal=True,
                reason="report",
                **_kw(pair),
            )
        )
    rows = report(TEST, **_kw(pair))
    assert [r.submission_id for r in rows] == ["S1", "S2"]
    assert rows[0].delta is None and rows[0].public == 0.8 and rows[0].sealed_value == 1.0
    assert rows[1].delta == pytest.approx(0.1) and rows[1].kind == "baseline"
    assert rows[1].private == 0.7 and rows[1].shift == pytest.approx(-0.2)
    assert rows[1].sealed_value < 1.0


def _upload(minutes: float, *, base) -> LedgerRow:
    return LedgerRow(
        event="uploaded",
        ts=stamp(base + timedelta(minutes=minutes)),
        submission_id="S1",
        at=stamp(base + timedelta(minutes=minutes)),
        source="manual",
        confirmed=True,
        profile_sha256="p" * 64,
    )


def _platform_score(minutes: float, public: float, *, base) -> LedgerRow:
    return LedgerRow(
        event="scored",
        ts=stamp(base + timedelta(minutes=minutes)),
        submission_id="S1",
        public=public,
        source="platform",
        at=stamp(base + timedelta(minutes=minutes)),
    )


def _manual_score(minutes: float, public: float, *, base) -> LedgerRow:
    return LedgerRow(
        event="scored",
        ts=stamp(base + timedelta(minutes=minutes)),
        submission_id="S1",
        public=public,
        source="manual",
    )


def test_assign_scores():
    base = utc_now()
    uploads = [_upload(0, base=base), _upload(5, base=base)]

    # T0/T5 uploads, T1/T6 platform scores: each maps to the upload nearest to it in time.
    scores = [_platform_score(1, 0.6, base=base), _platform_score(6, 0.7, base=base)]
    assigned = assign_scores(uploads, scores)
    assert [a.public if a else None for a in assigned] == [0.6, 0.7]

    # A platform score 20 seconds before the second upload's `at` is 20s away from it and
    # 4m40s away from the first -- nearest wins, so it maps to the second upload.
    near_second = assign_scores(uploads, [_platform_score(5 - 20 / 60, 0.5, base=base)])
    assert [a.public if a else None for a in near_second] == [None, 0.5]

    # Correction: two manual scores both qualify only for the second upload (the newest upload
    # with ts <= their own ts is the same one for both) -- the newer of the two by `ts` wins
    # there, and the first upload, which neither score is eligible for, gets nothing. A
    # claim-based match got this wrong: it handed the superseded score to the first upload
    # instead of dropping it.
    corrected = assign_scores(
        uploads, [_manual_score(6, 0.7, base=base), _manual_score(7, 0.71, base=base)]
    )
    assert [a.public if a else None for a in corrected] == [None, 0.71]

    # A platform score older than every upload still has a nearest upload: the first one.
    oldest_platform = assign_scores(uploads, [_platform_score(-100, 0.1, base=base)])
    assert [a.public if a else None for a in oldest_platform] == [0.1, None]

    # A manual score older than every upload has no upload recorded before it -> dropped.
    oldest_manual = assign_scores(uploads, [_manual_score(-100, 0.1, base=base)])
    assert oldest_manual == [None, None]

    # Uploads appended out of platform-time order (`record --at` allows it): an exact tie goes
    # to the upload with the later `at`, whatever its position in the list.
    out_of_order = [_upload(10, base=base), _upload(0, base=base)]
    tie = assign_scores(out_of_order, [_platform_score(5, 0.5, base=base)])
    assert [a.public if a else None for a in tie] == [0.5, None]


def test_assign_scores_gives_a_tie_on_ts_to_the_row_given_later():
    """Two results of one upload stamped in the same millisecond: the row given later wins, the
    way ledger order breaks a tie for ``latest_score`` (spec 2026-09-28 §4.6). The earlier row
    used to win, so what the platform said last was not the upload's outcome."""
    base = utc_now()
    upload = _upload(0, base=base)
    first, second = _platform_score(1, 0.6, base=base), _platform_score(1, 0.61, base=base)
    assert first.ts == second.ts
    assert assign_scores([upload], [first, second]) == [second]
    assert assign_scores([upload], [second, first]) == [first]


def test_report_scores_each_upload(pair):
    _seed(pair, _profile())
    score(TEST, "S2", public=0.7, **_kw(pair))
    later = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    record(TEST, "S1", later, tz="utc", **_kw(pair))
    score(TEST, "S1", public=0.9, **_kw(pair))
    rows = report(TEST, **_kw(pair))
    assert [(r.submission_id, r.public, r.delta) for r in rows] == [
        ("S1", 0.8, None),
        ("S2", 0.7, pytest.approx(-0.1)),
        ("S1", 0.9, pytest.approx(0.2)),
    ]
    assert status(TEST, **_kw(pair)).unscored == []


def test_report_when_a_foreign_upload_comes_first(pair):
    _seed(pair, _profile())
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    s1_at = led.uploads("S1")[0].at
    earlier = stamp(parse_stamp(str(s1_at)) - timedelta(minutes=5))
    led.append(
        LedgerRow(
            event="foreign",
            ts=stamp(),
            platform_ref="f1",
            file_name="x.csv",
            at=earlier,
            public=0.5,
        )
    )
    rows = report(TEST, **_kw(pair))
    assert rows[0].submission_id == "foreign:f1" and rows[0].delta is None
    assert rows[1].submission_id == "S1" and rows[1].delta == pytest.approx(0.8 - 0.5)


def test_status_and_report_do_not_count_our_own_upload_as_foreign(pair):
    _seed(pair, _profile())
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    s1 = led.uploads("S1")[0]
    led.append(LedgerRow(event="foreign", ts=s1.ts, platform_ref="k7", file_name="x.csv", at=s1.at))
    led.append(
        LedgerRow(
            event="scored",
            ts=s1.ts,
            submission_id="S1",
            source="platform",
            public=0.8,
            at=s1.at,
            platform_ref="k7",
        )
    )
    st = status(TEST, **_kw(pair))
    assert st.foreign == 0 and st.uploaded == 2 and st.quota.used == 2
    assert [r.submission_id for r in report(TEST, **_kw(pair))] == ["S1", "S2"]


# --- VCP-048: what became of each upload: scored, errored, or nothing yet --------------------


def _errored_row(sid, at, *, ref="e1", status_="SubmissionStatus.COMPLETE") -> LedgerRow:
    """What sync writes for an entry the platform finished without a score."""
    return LedgerRow(
        event="errored",
        ts=stamp(),
        submission_id=sid,
        source="platform",
        at=at,
        platform_ref=ref,
        platform_status=status_,
    )


def _stamp_after(ledger: SubmissionLedger) -> str:
    """A ``ts`` later than every row already in the ledger. A manual score belongs to the newest
    upload with ``upload.ts <= score.ts`` (``assign_scores``), and a fast machine can write an
    upload in the same millisecond as the score before it, which would hand it that score."""
    newest = max(r.ts for r in ledger.rows)
    while (ts := stamp()) <= newest:
        time.sleep(0.001)
    return ts


def _upload_row(sid, at, ledger: SubmissionLedger) -> LedgerRow:
    return LedgerRow(
        event="uploaded",
        ts=_stamp_after(ledger),
        submission_id=sid,
        at=at,
        source="manual",
        confirmed=True,
        profile_sha256="p" * 64,
    )


def _later(at, minutes) -> str:
    return stamp(parse_stamp(str(at)) + timedelta(minutes=minutes))


def test_status_counts_an_errored_newest_upload_as_errored_not_unscored(pair):
    """spec 2026-10-09 §4.3: S2's only upload errored -> errored, not unscored; sent again and
    not scored yet -> unscored; scored after that -> neither."""
    _seed(pair, _profile())
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    first = led.uploads("S2")[0].at
    led.append(_errored_row("S2", _later(first, 0.05)))
    st = status(TEST, **_kw(pair))
    assert (st.unscored, st.errored) == ([], ["S2"])
    led.append(_upload_row("S2", _later(first, 30), led))
    st = status(TEST, **_kw(pair))
    assert (st.unscored, st.errored) == (["S2"], [])
    score(TEST, "S2", public=0.7, **_kw(pair))
    st = status(TEST, **_kw(pair))
    assert (st.unscored, st.errored) == ([], [])


def test_report_marks_the_upload_whose_outcome_is_errored(pair):
    """spec 2026-10-09 §4.4: the errored upload has no public or private, and the next upload
    gets no delta, as after an upload not scored yet; every other row says errored=False."""
    _seed(pair, _profile())
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    s2_at = led.uploads("S2")[0].at
    led.append(_errored_row("S2", _later(s2_at, 0.05)))
    led.append(_upload_row("S1", _later(s2_at, 30), led))
    score(TEST, "S1", public=0.9, **_kw(pair))
    rows = report(TEST, **_kw(pair))
    assert [(r.submission_id, r.errored, r.public, r.private, r.delta) for r in rows] == [
        ("S1", False, 0.8, None, None),
        ("S2", True, None, None, None),
        ("S1", False, 0.9, None, None),
    ]


def test_an_errored_row_newer_than_the_score_of_the_same_upload_wins(pair):
    """Ruling 9 (followups §2.1): the outcome is the newest of the upload's scored and errored rows,
    so a score the platform later withdrew is not shown, and the best board passes it over."""
    _seed(pair, _profile(board_rule="best"))
    assert status(TEST, **_kw(pair)).current == "S1"
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    led.append(_errored_row("S1", _later(led.uploads("S1")[0].at, 0.05)))
    row = next(r for r in report(TEST, **_kw(pair)) if r.submission_id == "S1")
    assert (row.errored, row.public) == (True, None)
    st = status(TEST, **_kw(pair))
    assert st.current is None and st.errored == ["S1"]


def test_status_lists_each_staged_provenance(pair):
    _seed(pair, _profile())
    st = status(TEST, **_kw(pair))
    assert st.provenance == {"S1": "declared", "S2": "declared"}


def test_status_survives_a_missing_stage_json(pair):
    _seed(pair, _profile())
    shutil.rmtree(pair.test_paths.submission_dir("S1"))
    st = status(TEST, **_kw(pair))
    assert st.provenance == {"S1": "-", "S2": "declared"}


# --- 0.16.0: the recorded final selection (spec 2026-10-30 §3.5) -----------------------------


def test_status_carries_the_selection_state(pair):
    _seed(pair, _profile(board_rule="best", deadline=stamp(utc_now() + timedelta(hours=10))))
    assert status(TEST, **_kw(pair)).selection.words == "missing"
    SubmissionLedger(pair.test_paths.configs_submissions_log).append(selected_row(["S1"]))
    st = status(TEST, **_kw(pair))
    assert st.selection.words == "ok" and st.selection.chosen == ["S1"]


def test_status_selection_is_none_on_a_last_board(pair):
    _seed(pair, _profile(deadline=stamp(utc_now() + timedelta(hours=10))))
    st = status(TEST, **_kw(pair))
    assert st.selection.words == "none" and st.selection.chosen is None  # C1: nothing to tick
    SubmissionLedger(pair.test_paths.configs_submissions_log).append(selected_row(["S1"]))
    st = status(TEST, **_kw(pair))
    assert st.selection.words == "none" and st.selection.chosen == ["S1"]


def test_report_marks_every_upload_of_a_selected_id_and_foreign_too(pair):
    _seed(pair, _profile())
    assert not any(r.selected for r in report(TEST, **_kw(pair)))
    later = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    record(TEST, "S1", later, tz="utc", **_kw(pair))
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    led.append(foreign_row("f1", stamp(utc_now() + timedelta(minutes=5))))
    led.append(selected_row(["S1", "foreign:f1"]))
    rows = report(TEST, **_kw(pair))
    assert all(r.selected == (r.submission_id in {"S1", "foreign:f1"}) for r in rows)
    assert sum(r.selected for r in rows) == 3


# --- 0.17.0: selection entries read by label and shot (spec 2026-11-01 §3.5) -----------------


def test_status_says_unticked_and_carries_resolved(pair):
    _seed(pair, _profile(board_rule="best"))
    SubmissionLedger(pair.test_paths.configs_submissions_log).append(selected_row([]))
    st = status(TEST, **_kw(pair))
    assert st.selection.words == "unticked" and st.selection.resolved == []
    assert st.selection.chosen == [] and not st.selection.warns


def test_report_marks_by_entry(pair):
    _seed(pair, _profile())
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    first_at = led.uploads("S1")[0].at
    # a second shot of S1 that carries its platform ref, and a foreign row for ref k9 that the
    # platform score of S1's first shot ties to S1 (so k9 is S1's first shot, not a teammate's)
    near = _later(first_at, 1)
    led.append(uploaded_row("S1", _later(first_at, 30), ref="r2"))
    led.append(foreign_row("k9", near))
    led.append(scored_row("S1", at=near, ref="k9"))

    def marks(*chosen: str) -> list[bool]:
        led.append(selected_row(list(chosen)))
        return [r.selected for r in report(TEST, **_kw(pair)) if r.submission_id == "S1"]

    assert marks("S1@r2") == [False, True]
    assert marks("foreign:k9") == [True, False]  # bound: marks the S1 shot whose outcome has k9
    assert marks("S1") == [True, True]
    assert marks() == [False, False] and not any(r.selected for r in report(TEST, **_kw(pair)))
