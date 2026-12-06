import pytest

from mlverify.core.errors import ValidationFailed
from mlverify.submit.ledger import TWIN_WINDOW, SubmissionLedger, append_ledger_row, complete_length
from mlverify.submit.schema import Gate, LedgerRow
from mlverify.submit.select import label
from submit_fixtures import (
    errored_row,
    foreign_row,
    ledger_of,
    scored_row,
    staged_row,
    uploaded_row,
)

T0 = "2026-09-05T00:00:00.000Z"
T1 = "2026-09-05T01:00:00.000Z"
T1_PLUS = "2026-09-05T01:01:00.000Z"  # a minute after T1: the platform's copy of an upload
T2 = "2026-09-05T02:00:00.000Z"


def _staged(sid, kind="candidate"):
    return LedgerRow(
        event="staged",
        ts=T0,
        submission_id=sid,
        kind=kind,
        eval_run="e",
        gate=Gate(admission="PASS"),
        profile_sha256="p" * 64,
    )


def _uploaded(sid, at, ref=None):
    return LedgerRow(
        event="uploaded",
        ts=at,
        submission_id=sid,
        at=at,
        source="manual",
        platform_ref=ref,
        confirmed=True,
        profile_sha256="p" * 64,
    )


def test_rows_round_trip_without_nulls(tmp_path):
    path = tmp_path / "submissions.jsonl"
    led = SubmissionLedger(path)
    assert led.rows == []
    led.append(_staged("S1"))
    led.append(_uploaded("S1", T1, ref="k1"))
    led.append(LedgerRow(event="scored", ts=T2, submission_id="S1", source="manual", public=0.5))
    text = path.read_text(encoding="utf-8")
    assert "null" not in text and text.count("\n") == 3
    again = SubmissionLedger(path)
    assert again.rows == led.rows
    assert again.ids() == ["S1"]
    assert again.staged("S1").kind == "candidate" and again.staged("S9") is None
    assert [r.at for r in again.uploads("S1")] == [T1]
    assert again.latest_score("S1").public == 0.5 and again.latest_score("S2") is None


def test_arrivals_last_uploaded_and_foreign_refs(tmp_path):
    led = SubmissionLedger(tmp_path / "s.jsonl")
    led.append(_staged("S1"))
    led.append(_staged("S2"))
    led.append(_uploaded("S2", T2))
    led.append(
        LedgerRow(event="foreign", ts=T2, platform_ref="f1", file_name="x.csv", at=T1, public=0.1)
    )
    led.append(_uploaded("S1", T0))
    assert [r.at for r in led.arrivals()] == [T0, T1, T2]
    assert led.last_uploaded().submission_id == "S2"
    assert led.foreign_refs() == {"f1"}


def test_arrivals_use_the_latest_snapshot_of_a_foreign_ref(tmp_path):
    led = SubmissionLedger(tmp_path / "s.jsonl")
    led.append(
        LedgerRow(
            event="foreign",
            ts=T1,
            platform_ref="f1",
            file_name="x.csv",
            at=T0,
            platform_status="pending",
        )
    )
    led.append(
        LedgerRow(
            event="foreign",
            ts=T2,
            platform_ref="f1",
            file_name="x.csv",
            at=T0,
            platform_status="complete",
            public=0.935,
        )
    )
    arrivals = led.arrivals()
    assert len(arrivals) == 1
    assert arrivals[0].public == 0.935 and arrivals[0].platform_status == "complete"
    assert led.latest_foreign("f1") is arrivals[0]


def _foreign(ref, at):
    return LedgerRow(event="foreign", ts=T2, platform_ref=ref, file_name="submission.csv", at=at)


def _scored(sid, ref, at):
    return LedgerRow(
        event="scored",
        ts=T2,
        submission_id=sid,
        source="platform",
        public=0.5,
        at=at,
        platform_ref=ref,
    )


def _arrivals(path, rows):
    led = SubmissionLedger(path)
    for row in rows:
        led.append(row)
    return [(r.event, r.submission_id or r.platform_ref) for r in led.arrivals()]


def test_a_foreign_row_for_our_own_upload_is_one_arrival(tmp_path):
    """VCP-038: a ledger that did not know S1 yet (another worktree, an upload recorded later)
    wrote the platform's S1 as foreign. Once a ref ties that row to S1 -- a sync ``scored`` row
    or the upload's own ref -- the upload and the foreign row are one arrival, not two."""
    by_score = [_staged("S1"), _uploaded("S1", T1), _foreign("k7", T1), _scored("S1", "k7", T1)]
    assert _arrivals(tmp_path / "a.jsonl", by_score) == [("uploaded", "S1")]
    by_ref = [_staged("S1"), _foreign("k7", T1), _uploaded("S1", T1, ref="k7")]
    assert _arrivals(tmp_path / "b.jsonl", by_ref) == [("uploaded", "S1")]


def test_an_errored_row_ties_a_foreign_ref_to_our_upload_like_a_scored_row(tmp_path):
    """spec 2026-10-09 §4.6: the platform finished S1 without a score, so no scored row will
    ever tie its ref to S1; the errored row does, and the foreign row another ledger wrote for
    it is absorbed by S1's ref-less upload -- one arrival, not two."""
    rows = [
        _staged("S1"),
        _uploaded("S1", T1),
        _foreign("k7", T1),
        LedgerRow(
            event="errored",
            ts=T2,
            submission_id="S1",
            source="platform",
            at=T1,
            platform_ref="k7",
            platform_status="SubmissionStatus.COMPLETE",
        ),
    ]
    assert _arrivals(tmp_path / "s.jsonl", rows) == [("uploaded", "S1")]


def test_a_claimed_ref_with_no_upload_row_to_absorb_it_still_counts(tmp_path):
    # S1 went up by hand on the web and was never recorded: the foreign row is its only arrival
    rows = [_staged("S1"), _foreign("k7", T1), _scored("S1", "k7", T1)]
    assert _arrivals(tmp_path / "s.jsonl", rows) == [("foreign", "k7")]


def _at(hour, minute=0, day=5):
    return f"2026-09-{day:02d}T{hour:02d}:{minute:02d}:00.000Z"


def test_an_upload_absorbs_its_own_twin_before_a_nearby_web_upload(tmp_path):
    """Closest pairs first: S1 went up through mlverify at 10:00 (another ledger wrote its platform
    copy kV as foreign) and by hand at 09:55 (kW, never recorded). Taking refs in time order
    would hand the upload to kW and leave its own twin counted."""
    path = tmp_path / "s.jsonl"
    rows = [
        _staged("S1"),
        _uploaded("S1", _at(10)),
        _foreign("kW", _at(9, 55)),
        _foreign("kV", _at(10)),
        _scored("S1", "kW", _at(9, 55)),
        _scored("S1", "kV", _at(10)),
    ]
    assert _arrivals(path, rows) == [("foreign", "kW"), ("uploaded", "S1")]
    assert SubmissionLedger(path).last_uploaded().event == "uploaded"  # final's needs_reupload


def test_a_tied_ref_far_from_every_upload_still_counts(tmp_path):
    """Only within TWIN_WINDOW: S1's upload on the 5th cannot be the S1 sent by hand on the
    6th, whatever ties that ref to S1 -- absorbing it would free a slot on the 6th."""
    rows = [
        _staged("S1"),
        _uploaded("S1", _at(10, day=5)),
        _foreign("kV", _at(10, day=5)),  # its twin, not tied (no scored row yet)
        _foreign("kW", _at(10, day=6)),
        _scored("S1", "kW", _at(10, day=6)),
    ]
    assert _arrivals(tmp_path / "s.jsonl", rows) == [
        ("uploaded", "S1"),
        ("foreign", "kV"),
        ("foreign", "kW"),
    ]


def test_each_upload_absorbs_the_twin_closest_to_it(tmp_path):
    rows = [
        _staged("S1"),
        _uploaded("S1", _at(12)),  # recorded first, happened last
        _uploaded("S1", _at(10)),
        _foreign("k10", _at(10, 1)),
        _foreign("k12", _at(12, 1)),
        _scored("S1", "k12", _at(12, 1)),
        _scored("S1", "k10", _at(10, 1)),
    ]
    assert _arrivals(tmp_path / "s.jsonl", rows) == [("uploaded", "S1"), ("uploaded", "S1")]


def test_a_ref_tied_to_two_ids_goes_to_the_one_with_an_upload_to_absorb_it(tmp_path):
    rows = [
        _staged("S1"),
        _staged("S2"),
        _uploaded("S2", _at(10)),
        _foreign("k", _at(10, 1)),
        _scored("S2", "k", _at(10, 1)),
        _scored("S1", "k", _at(10, 1)),  # the later tie names an id with no upload
    ]
    assert _arrivals(tmp_path / "s.jsonl", rows) == [("uploaded", "S2")]


def test_the_twin_window_is_syncs_match_window():
    from mlverify.submit.sync import MATCH_WINDOW

    assert TWIN_WINDOW == MATCH_WINDOW


def test_refs_of_reads_uploaded_scored_and_errored_rows(tmp_path):
    led = ledger_of(
        tmp_path,
        staged_row("S1"),
        uploaded_row("S1", T0, ref="11"),
        uploaded_row("S1", T1),
        scored_row("S1", at=T1, ref="12"),
        errored_row("S1", at=T2, ref="13"),
        uploaded_row("S2", T0, ref="21"),
        foreign_row("99", T0),
    )
    assert led.refs_of("S1") == {"11", "12", "13"} and led.refs_of("S2") == {"21"}
    assert led.refs_of("S9") == set()


def test_refs_of_leaves_out_rows_without_a_ref(tmp_path):
    # a manual score carries no ref, and neither does a ref-less upload
    led = ledger_of(tmp_path, uploaded_row("S1", T0), scored_row("S1"))
    assert led.refs_of("S1") == set()


def _ledger_with_ours_and_a_teammates(tmp_path):
    """S1 uploaded with ref k1 (another ledger also wrote it as foreign); S2 uploaded without a
    ref, its platform copy k9 a foreign row that a sync ``scored`` row ties to S2; x7 is a
    teammate's."""
    return ledger_of(
        tmp_path,
        staged_row("S1"),
        staged_row("S2"),
        uploaded_row("S1", T0, ref="k1"),
        foreign_row("k1", T0),
        uploaded_row("S2", T1),
        foreign_row("k9", T1_PLUS),
        scored_row("S2", at=T1_PLUS, ref="k9"),
        foreign_row("x7", T2),
    )


def test_owners_maps_each_foreign_ref_we_uploaded_to_its_id(tmp_path):
    led = _ledger_with_ours_and_a_teammates(tmp_path)
    assert led.owners() == {"k1": "S1", "k9": "S2"}
    assert sorted(label(r) for r in led.arrivals()) == ["S1", "S2", "foreign:x7"]


def test_owners_leaves_out_an_uploads_ref_that_is_no_foreign_row(tmp_path):
    # S1's upload carries ref k1 but no foreign row for it was ever written: nothing to own
    led = ledger_of(tmp_path, uploaded_row("S1", T0, ref="k1"), foreign_row("x7", T2))
    assert led.owners() == {}


def test_owners_gives_a_ref_tied_to_two_ids_to_the_one_that_absorbs_it(tmp_path):
    led = ledger_of(
        tmp_path,
        staged_row("S1"),
        staged_row("S2"),
        uploaded_row("S2", T1),
        foreign_row("k", T1_PLUS),
        scored_row("S2", at=T1_PLUS, ref="k"),
        scored_row("S1", at=T1_PLUS, ref="k"),  # names an id with no upload to absorb it
    )
    assert led.owners() == {"k": "S2"}


def test_owners_credits_each_absorbed_ref_to_the_upload_it_pairs_with(tmp_path):
    # one id, two ref-less uploads: each absorbs the twin nearest to it
    led = ledger_of(
        tmp_path,
        staged_row("S1"),
        uploaded_row("S1", T2),
        uploaded_row("S1", T0),
        foreign_row("k0", "2026-09-05T00:01:00.000Z"),
        foreign_row("k2", "2026-09-05T02:01:00.000Z"),
        scored_row("S1", at="2026-09-05T02:01:00.000Z", ref="k2"),
        scored_row("S1", at="2026-09-05T00:01:00.000Z", ref="k0"),
    )
    assert led.owners() == {"k0": "S1", "k2": "S1"}
    assert [label(r) for r in led.arrivals()] == ["S1", "S1"]


def test_lock_state_and_latest_final(tmp_path):
    led = SubmissionLedger(tmp_path / "s.jsonl")
    assert led.lock_state() is None and led.latest_final() is None
    led.append(LedgerRow(event="lock", ts=T0, reason="r0"))
    assert led.lock_state().reason == "r0"
    led.append(LedgerRow(event="unlock", ts=T1, reason="extended"))
    assert led.lock_state() is None
    led.append(
        LedgerRow(
            event="final",
            ts=T2,
            rule="best_sealed",
            slots=1,
            chosen=["S1"],
            table=[],
            metric="accuracy",
            params={},
            holdout_unseals=2,
            profile_sha256="p" * 64,
        )
    )
    led.append(LedgerRow(event="lock", ts=T2, reason="final"))
    assert led.latest_final().chosen == ["S1"] and led.lock_state().reason == "final"


def test_bad_row_is_located(tmp_path):
    path = tmp_path / "s.jsonl"
    append_ledger_row(path, LedgerRow(event="note", ts=T0, text="hi"))
    with path.open("a", encoding="utf-8") as f:
        f.write('{"event": "lock", "ts": "x"}\n')
    with pytest.raises(ValidationFailed, match="s.jsonl:2"):
        SubmissionLedger(path)


def test_a_last_line_still_being_written_is_not_a_row_for_a_reader(tmp_path):
    """spec 2026-09-28 §4.2: a reader takes no lock, so a last line without its newline is a row
    still being written. A writer reads strictly: a torn row it met inside the lock is a crashed
    writer's, and appending after it would glue two rows together."""
    path = tmp_path / "s.jsonl"
    append_ledger_row(path, _staged("S1"))
    whole = path.read_bytes()
    with path.open("ab") as f:
        f.write(_uploaded("S1", T1).model_dump_json(exclude_none=True).encode()[:25])
    assert complete_length(path) == len(whole)
    assert [r.event for r in SubmissionLedger(path, complete_only=True).rows] == ["staged"]
    with pytest.raises(ValidationFailed, match="s.jsonl:2"):
        SubmissionLedger(path)
    assert complete_length(tmp_path / "absent.jsonl") == 0
    assert SubmissionLedger(tmp_path / "absent.jsonl", complete_only=True).rows == []


def test_a_bad_whole_row_still_fails_a_reader(tmp_path):
    path = tmp_path / "s.jsonl"
    append_ledger_row(path, LedgerRow(event="note", ts=T0, text="hi"))
    with path.open("a", encoding="utf-8") as f:
        f.write('{"event": "lock", "ts": "x"}\n')
    with pytest.raises(ValidationFailed, match="s.jsonl:2"):
        SubmissionLedger(path, complete_only=True)


def test_an_unknown_event_is_newer_format(tmp_path):
    path = tmp_path / "s.jsonl"
    append_ledger_row(path, LedgerRow(event="note", ts=T0, text="hi"))
    with path.open("ab") as f:
        f.write(b'{"event": "paused", "ts": "2026-09-05T01:00:00.000Z"}\n')
    for complete_only in (False, True):
        with pytest.raises(ValidationFailed, match=r"^newer_format: .*paused"):
            SubmissionLedger(path, complete_only=complete_only)


def test_latest_score_is_by_platform_time_and_a_manual_score_counts_as_oldest(tmp_path):
    """spec 2026-09-28 §4.6: not file order -- a later sync may append an older upload's score."""
    led = SubmissionLedger(tmp_path / "s.jsonl")
    led.append(_staged("S1"))
    led.append(_scored("S1", "k2", T2))
    led.append(_scored("S1", "k1", T1))  # appended later, happened earlier
    assert led.latest_score("S1").platform_ref == "k2"
    manual = LedgerRow(event="scored", ts=T2, submission_id="S1", source="manual", public=0.1)
    led.append(manual)
    assert led.latest_score("S1").platform_ref == "k2"  # no at: older than any platform time
    led.append(_scored("S1", "k2", T2).model_copy(update={"public": 0.6}))
    assert led.latest_score("S1").public == 0.6  # the same moment, a later row: the correction
    only_manual = SubmissionLedger(tmp_path / "m.jsonl")
    for ts, public in ((T0, 0.1), (T1, 0.2)):
        only_manual.append(
            LedgerRow(event="scored", ts=ts, submission_id="S2", source="manual", public=public)
        )
    assert only_manual.latest_score("S2").public == 0.2


def _errored(sid, ref, at, status="SubmissionStatus.COMPLETE"):
    return LedgerRow(
        event="errored",
        ts=T2,
        submission_id=sid,
        source="platform",
        at=at,
        platform_ref=ref,
        platform_status=status,
    )


def test_outcome_for_ref_is_the_newest_scored_or_errored_row_of_that_entry(tmp_path):
    """spec 2026-10-09 §4.1 (amended): what sync compares a platform entry with."""
    led = SubmissionLedger(tmp_path / "s.jsonl")
    led.append(_errored("S1", "k1", T1))
    led.append(_scored("S1", "k2", T1))
    assert led.outcome_for_ref("S1", "k1").event == "errored"
    led.append(_scored("S1", "k1", T1))
    assert led.outcome_for_ref("S1", "k1").event == "scored"
    led.append(_errored("S1", "k1", T1, "SubmissionStatus.ERROR"))
    assert led.outcome_for_ref("S1", "k1").platform_status == "SubmissionStatus.ERROR"
    led.append(LedgerRow(event="note", ts=T2, text="not an outcome"))
    assert led.outcome_for_ref("S1", "k1").event == "errored"
    assert led.outcome_for_ref("S1", "k3") is None and led.outcome_for_ref("S2", "k1") is None
    assert led.score_for_ref("S1", "k1").public == 0.5  # score_for_ref still reads scored only


def test_score_for_ref_is_the_newest_row_of_that_entry(tmp_path):
    led = SubmissionLedger(tmp_path / "s.jsonl")
    led.append(_scored("S1", "k1", T1))
    led.append(_scored("S1", "k2", T2))
    led.append(_scored("S1", "k1", T1).model_copy(update={"public": 0.6}))
    assert led.score_for_ref("S1", "k1").public == 0.6
    assert led.score_for_ref("S1", "k3") is None and led.score_for_ref("S2", "k1") is None
