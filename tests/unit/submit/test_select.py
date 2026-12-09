"""The shared judgement of what was ticked on the platform (spec 2026-10-30 §3.4, controller
rulings C1 and C4): ``selection_state`` and the lines that say it."""

from datetime import timedelta

import pytest

from mlverify.core.errors import ValidationFailed
from mlverify.core.time import parse_stamp, stamp
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.profile import load_profile
from mlverify.submit.schema import LedgerRow, PlatformProfile
from mlverify.submit.select import (
    Resolved,
    SelectionState,
    differs_line,
    label,
    owned_note,
    parse_entry,
    resolve,
    select,
    selection_lines,
    selection_state,
    unticked_line,
)
from submit_fixtures import (
    EVAL,
    STAMP,
    TEST,
    final_row,
    foreign_row,
    ledger_of,
    scored_row,
    seed_ledger,
    selected_row,
    staged_row,
    uploaded_row,
)

NOW = parse_stamp("2026-10-20T00:00:00.000Z")


def _at(hours: float) -> str:
    return stamp(NOW + timedelta(hours=hours))


def _profile(**over) -> PlatformProfile:
    base = dict(
        dataset=TEST,
        eval_dataset=EVAL,
        plan_id="fixed-v1",
        sealed_subset="holdout",
        platform="manual",
        board_rule="best",
        metric="accuracy",
        writer="scores_csv",
        final_slots=2,
        deadline=None,
        created_at=STAMP,
    )
    return PlatformProfile(**{**base, **over})


def up(*sids):
    """Our uploads, one an hour apart, the last five hours before NOW at the earliest."""
    return [uploaded_row(sid, _at(-5 + i)) for i, sid in enumerate(sids)]


def up_refs(*pairs):
    """Our uploads with a platform ref, ``(id, ref)`` pairs, timed as ``up`` times them."""
    return [uploaded_row(sid, _at(-5 + i), ref=ref) for i, (sid, ref) in enumerate(pairs)]


@pytest.mark.parametrize(
    ("hours_left", "warn", "words"),
    [
        (72, 48, "none"),
        (47, 48, "missing"),
        (-1, 48, "missing"),
        (71, 72, "missing"),
        (1, None, "none"),
        (-1, None, "none"),
    ],
)
def test_missing_starts_selection_warn_hours_before_the_deadline(tmp_path, hours_left, warn, words):
    st = selection_state(
        ledger_of(tmp_path, *up("S1", "S2")),
        _profile(deadline=_at(hours_left), selection_warn_hours=warn),
        NOW,
    )
    assert st.words == words and st.chosen is None
    assert st.due_at == (None if warn is None else _at(hours_left - warn))


def test_zero_warn_hours_means_from_the_deadline_moment(tmp_path):
    ledger = ledger_of(tmp_path, *up("S1"))
    on_time = _profile(deadline=_at(0), selection_warn_hours=0)
    assert selection_state(ledger, on_time, NOW).words == "missing"
    early = _profile(deadline=_at(1), selection_warn_hours=0)
    assert selection_state(ledger, early, NOW).words == "none"


def test_without_a_deadline_the_final_row_is_the_moment_to_select(tmp_path):
    ledger = ledger_of(tmp_path, *up("S1", "S2"))
    st = selection_state(ledger, _profile(), NOW)
    assert st.words == "none" and st.due_at is None and st.deadline is None
    fin = final_row(["S1"], 1)
    ledger.append(fin)
    st = selection_state(ledger, _profile(), NOW)
    assert st.words == "missing" and st.due_at == fin.ts
    off = selection_state(ledger, _profile(selection_warn_hours=None), NOW)
    assert off.words == "none" and off.due_at is None


def test_a_selection_equal_to_final_with_the_right_count_is_ok(tmp_path):
    fin, sel = final_row(["S1", "S2"], 2), selected_row(["S2", "S1"])
    ledger = ledger_of(tmp_path, *up("S1", "S2"), fin, sel)
    st = selection_state(ledger, _profile(), NOW)
    assert st.to_json() == {
        "chosen": ["S2", "S1"],
        "recorded_at": sel.ts,
        "words": "ok",
        "expected": 2,
        "final": ["S1", "S2"],
        "due_at": fin.ts,
        "resolved": ["S2", "S1"],
    }
    assert not st.warns


def test_expected_is_never_more_than_the_entries_there_are(tmp_path):
    ledger = ledger_of(tmp_path, *up("S1"), selected_row(["S1"]))
    st = selection_state(ledger, _profile(final_slots=2), NOW)
    assert st.words == "ok" and st.expected == 1


def test_expected_is_at_least_one(tmp_path):
    st = selection_state(ledger_of(tmp_path, selected_row(["S1"])), _profile(), NOW)
    assert st.expected == 1 and st.words == "ok"


def test_the_slots_of_the_newest_final_row_win_over_final_slots(tmp_path):
    ledger = ledger_of(tmp_path, *up("S1", "S2"), final_row(["S1"], 1), selected_row(["S1"]))
    st = selection_state(ledger, _profile(final_slots=2), NOW)
    assert st.words == "ok" and st.expected == 1 and st.slots == 1
    # an older final row does not count once a newer one overrode the slots
    ledger.append(final_row(["S1", "S2"], 2))
    again = selection_state(ledger, _profile(final_slots=1), NOW)
    assert again.slots == 2 and again.expected == 2 and again.words == "slots,differs"


def test_count_and_set_both_wrong_say_slots_then_differs(tmp_path):
    ledger = ledger_of(
        tmp_path, *up("S1", "S2", "S3"), final_row(["S1"], 1), selected_row(["S2", "S3"])
    )
    st = selection_state(ledger, _profile(), NOW)
    assert st.words == "slots,differs" and st.warns


def test_each_word_can_stand_alone(tmp_path):
    base = [*up("S1", "S2", "S3")]
    wrong_count = ledger_of(tmp_path / "a", *base, selected_row(["S1"]))
    assert selection_state(wrong_count, _profile(), NOW).words == "slots"
    other_set = ledger_of(
        tmp_path / "b", *base, final_row(["S1", "S2"], 2), selected_row(["S1", "S3"])
    )
    st = selection_state(other_set, _profile(), NOW)
    assert st.words == "differs" and st.warns


def test_without_a_final_row_nothing_is_compared_with_it(tmp_path):
    ledger = ledger_of(tmp_path, *up("S1", "S2"), selected_row(["S2"]))
    st = selection_state(ledger, _profile(final_slots=1), NOW)
    assert st.words == "ok" and st.final is None


def test_the_newest_selected_row_is_the_selection(tmp_path):
    first, second = selected_row(["S2"], ts=_at(-3)), selected_row(["S1"], ts=_at(-2))
    ledger = ledger_of(tmp_path, *up("S1", "S2"), final_row(["S1"], 1), first, second)
    st = selection_state(ledger, _profile(), NOW)
    assert st.words == "ok" and st.chosen == ["S1"] and st.recorded_at == second.ts


def test_latest_selected_is_the_last_row_in_ledger_order(tmp_path):
    assert ledger_of(tmp_path / "none", *up("S1")).latest_selected() is None
    late, early = selected_row(["S1"], ts=_at(-1)), selected_row(["S2"], ts=_at(-9))
    ledger = ledger_of(tmp_path / "some", *up("S1", "S2"), late, early)
    assert ledger.latest_selected() is early  # file order, not the stamps


def test_foreign_entries_count_and_are_labelled_foreign_ref(tmp_path):
    foreign = foreign_row("k9", _at(-3))
    ledger = ledger_of(tmp_path, *up("S1"), foreign, selected_row(["S1", "foreign:k9"]))
    st = selection_state(ledger, _profile(), NOW)
    assert st.words == "ok" and st.expected == 2
    assert label(foreign) == "foreign:k9" and label(uploaded_row("S1", _at(-1))) == "S1"


def test_board_rule_last_is_never_checked(tmp_path):
    profile = _profile(board_rule="last", deadline=_at(-1))
    ledger = ledger_of(tmp_path, *up("S1", "S2"))
    assert selection_state(ledger, profile, NOW).words == "none"
    ledger.append(final_row(["S1"], 1))
    ledger.append(selected_row(["S2"]))
    st = selection_state(ledger, profile, NOW)
    assert st.words == "none" and st.chosen == ["S2"] and not st.warns
    assert st.final == ["S1"] and st.expected == 1 and st.due_at == _at(-49)


def test_selection_lines_and_differs_line(tmp_path):
    missing = selection_state(ledger_of(tmp_path / "a"), _profile(deadline=_at(24)), NOW)
    assert selection_lines(missing) == [
        "selection: missing (deadline 2026-10-21T00:00:00.000Z, "
        "warning since 2026-10-19T00:00:00.000Z)"
    ]
    both = selection_state(
        ledger_of(
            tmp_path / "b",
            *up("S1", "S2", "S3"),
            final_row(["S1"], 1),
            selected_row(["S2", "S3"]),
        ),
        _profile(),
        NOW,
    )
    assert selection_lines(both) == [
        "selection: 2 recorded, 1 expected (slots=1)",
        "selection: final chose S1; recorded S2,S3 (not selected: S1; selected, not final: S2,S3)",
    ]
    assert differs_line(["S1", "S2"], ["S1"]) == (
        "selection: final chose S1,S2; recorded S1 (not selected: S2; selected, not final: -)"
    )
    assert differs_line([], ["S1"]) == (
        "selection: final chose -; recorded S1 (not selected: -; selected, not final: S1)"
    )


def test_a_missing_line_without_a_deadline_names_the_final_row(tmp_path):
    fin = final_row(["S1"], 1)
    st = selection_state(ledger_of(tmp_path, *up("S1"), fin), _profile(), NOW)
    assert selection_lines(st) == [f"selection: missing (no deadline, warning since {fin.ts})"]


@pytest.mark.parametrize("selected", [False, True])
def test_nothing_to_say_when_none_or_ok(tmp_path, selected):
    rows = [*up("S1", "S2")] + ([selected_row(["S1", "S2"])] if selected else [])
    st = selection_state(ledger_of(tmp_path, *rows), _profile(), NOW)
    assert st.words == ("ok" if selected else "none") and selection_lines(st) == []


@pytest.mark.parametrize(
    ("entry", "parsed"),
    [
        ("S3", ("S3", None)),
        ("S3@123", ("S3", "123")),
        (" S3 @ 123 ", ("S3", "123")),
        ("S3@1@2", ("S3", "1@2")),
        ("foreign:a@b", (None, "a@b")),
        ("foreign:123", (None, "123")),
    ],
)
def test_parse_entry_splits_at_the_first_at_after_the_prefix(entry, parsed):
    assert parse_entry(entry) == parsed


@pytest.mark.parametrize(
    ("entry", "parsed"), [("S3@", ("S3", "")), ("@123", ("", "123")), ("S3 @ ", ("S3", ""))]
)
def test_parse_entry_leaves_an_empty_side_for_the_caller_to_refuse(entry, parsed):
    assert parse_entry(entry) == parsed


def _ledger_with_ours_and_a_teammates(tmp_path):
    """S1 uploaded with ref k1 (also written as foreign); S2 uploaded without a ref, its
    platform copy k9 foreign and tied to S2 by a score; x7 is a teammate's."""
    return ledger_of(
        tmp_path,
        staged_row("S1"),
        staged_row("S2"),
        uploaded_row("S1", "2026-09-05T00:00:00.000Z", ref="k1"),
        foreign_row("k1", "2026-09-05T00:00:00.000Z"),
        uploaded_row("S2", "2026-09-05T01:00:00.000Z"),
        foreign_row("k9", "2026-09-05T01:01:00.000Z"),
        scored_row("S2", at="2026-09-05T01:01:00.000Z", ref="k9"),
        foreign_row("x7", "2026-09-05T02:00:00.000Z"),
    )


def test_resolve_names_the_label_and_the_shot(tmp_path):
    led = _ledger_with_ours_and_a_teammates(tmp_path)
    assert resolve(led, "S1") == Resolved("S1", "S1", None)
    assert resolve(led, "S1@k1") == Resolved("S1", "S1", "k1")
    assert resolve(led, "foreign:k9") == Resolved("S2", "S2", "k9")  # read as S2
    assert resolve(led, "foreign:x7") == Resolved("foreign:x7", None, "x7")


def test_resolve_does_not_check_the_entry_and_does_not_write(tmp_path):
    led = _ledger_with_ours_and_a_teammates(tmp_path)
    size = led.path.stat().st_size
    # not_found / not_staged are the caller's checks: resolve only names what it is given
    assert resolve(led, "S9@nope") == Resolved("S9", "S9", "nope")
    assert resolve(led, "foreign:nope") == Resolved("foreign:nope", None, "nope")
    assert led.path.stat().st_size == size


def test_resolve_reads_the_ledger_it_is_given_at_the_time_of_asking(tmp_path):
    # the ref's owner can change with a later sync: the label follows, the stored entry does not
    led = ledger_of(
        tmp_path,
        staged_row("S2"),
        uploaded_row("S2", "2026-09-05T01:00:00.000Z"),
        foreign_row("k9", "2026-09-05T01:01:00.000Z"),
    )
    assert resolve(led, "foreign:k9") == Resolved("foreign:k9", None, "k9")
    led.append(scored_row("S2", at="2026-09-05T01:01:00.000Z", ref="k9"))
    assert resolve(led, "foreign:k9") == Resolved("S2", "S2", "k9")


def test_seed_ledger_writes_the_profile_and_the_configs_ledger(roots):
    rows = [staged_row("S1"), *up("S1")]
    paths = seed_ledger(roots, _profile(), *rows)
    assert paths.submit_yaml.is_file() and paths.configs_submissions_log.is_file()
    assert load_profile(paths)[0] == _profile()
    assert paths.configs_submissions_log.read_bytes().count(b"\n") == 2


def _kw(roots) -> dict:
    return {"data_root": roots.data, "configs_root": roots.configs}


def _seeded(roots, *extra: LedgerRow, **over):
    """S1 S2 S3 staged, S1 S2 uploaded, a foreign upload k9; ``extra`` rows after them."""
    return seed_ledger(
        roots,
        _profile(**over),
        staged_row("S1"),
        staged_row("S2"),
        staged_row("S3"),
        uploaded_row("S1", stamp()),
        uploaded_row("S2", stamp()),
        foreign_row("k9", stamp()),
        *extra,
    )


def _events(paths) -> list[str]:
    return [r.event for r in SubmissionLedger(paths.configs_submissions_log).rows]


def test_select_records_the_ticked_ids_once(roots):
    paths = _seeded(roots, final_slots=3)
    out = select(TEST, ["S1", "S2", "foreign:k9"], message="web", **_kw(roots))
    assert out.written
    assert (out.row.event, out.row.source, out.row.message) == ("selected", "manual", "web")
    assert out.row.chosen == ["S1", "S2", "foreign:k9"] and out.state.words == "ok"
    again = select(TEST, ["foreign:k9", "S2", "S1"], **_kw(roots))
    assert not again.written and again.row == out.row and again.state.words == "ok"
    assert _events(paths).count("selected") == 1


@pytest.mark.parametrize(
    ("entries", "word"),
    [
        ([], "invalid:"),
        (["S1", "S1"], "invalid:"),
        (["S9"], "not_staged:"),
        (["S3"], "not_uploaded:"),
        (["foreign:zz"], "not_found:"),
    ],
)
def test_select_refuses_and_writes_nothing(roots, entries, word):
    paths = _seeded(roots)
    before = paths.configs_submissions_log.read_bytes()
    with pytest.raises(ValidationFailed, match=f"^{word}") as ei:
        select(TEST, entries, **_kw(roots))
    assert paths.configs_submissions_log.read_bytes() == before
    if word != "invalid:":
        assert ei.value.fields["id"] == entries[0]


def test_select_names_the_first_entry_that_fails_in_input_order(roots):
    _seeded(roots)
    with pytest.raises(ValidationFailed, match="^not_uploaded:") as ei:
        select(TEST, ["S1", "S3", "S9"], **_kw(roots))
    assert ei.value.fields["id"] == "S3"
    with pytest.raises(ValidationFailed, match="^not_staged:") as ei:
        select(TEST, ["S1", "S9", "S3"], **_kw(roots))
    assert ei.value.fields["id"] == "S9"


def test_select_records_after_final_locked_the_ledger(roots):
    lock = LedgerRow(event="lock", ts=stamp(), reason="final")
    paths = _seeded(roots, final_row(["S1"], 1), lock)
    assert SubmissionLedger(paths.configs_submissions_log).lock_state() is not None
    assert select(TEST, ["S1"], **_kw(roots)).written


def test_select_records_a_wrong_count_or_a_choice_unlike_final_and_warns(roots):
    _seeded(roots, final_row(["S1"], 1))
    # two ids where the final slots are one, and the set is not final's: both words, in order
    assert select(TEST, ["S1", "S2"], **_kw(roots)).state.words == "slots,differs"
    out = select(TEST, ["S2"], **_kw(roots))
    assert out.written and out.state.words == "differs" and out.state.warns


def test_select_records_a_wrong_count_alone_and_warns(roots):
    _seeded(roots, final_row(["S1"], 2))  # two slots, two entries: two are expected
    out = select(TEST, ["S1"], **_kw(roots))
    assert out.written and out.state.words == "slots" and out.state.warns


def test_board_rule_last_records_and_never_checks(roots):
    _seeded(roots, final_row(["S1"], 1), board_rule="last")
    out = select(TEST, ["S2"], **_kw(roots))
    assert out.written and out.state.words == "none" and not out.state.warns


def test_select_ignores_a_deadline_long_past(roots):
    paths = _seeded(roots, deadline=stamp(parse_stamp(stamp()) - timedelta(days=30)))
    assert select(TEST, ["S1", "S2"], **_kw(roots)).written
    assert _events(paths).count("selected") == 1


def test_a_huge_warn_window_is_clamped_and_still_warns(tmp_path):
    """``selection_warn_hours`` only has to be finite and >= 0; 1e10 hours would overflow the
    date arithmetic, so the window is clamped to a hundred years before it is subtracted."""
    st = selection_state(
        ledger_of(tmp_path, *up("S1", "S2")),
        _profile(deadline=_at(10), selection_warn_hours=1e10),
        NOW,
    )
    assert st.words == "missing" and st.due_at is not None
    assert parse_stamp(st.due_at) < NOW - timedelta(days=365 * 99)


def test_select_survives_a_huge_warn_window(roots):
    deadline = stamp(parse_stamp(stamp()) + timedelta(hours=10))
    paths = _seeded(roots, deadline=deadline, selection_warn_hours=1e10)
    out = select(TEST, ["S1", "S2"], **_kw(roots))
    assert out.written and out.state.due_at is not None
    assert _events(paths).count("selected") == 1


def test_nothing_ticked_is_unticked_and_warns_only_against_a_final(tmp_path):
    rows = [*up("S1", "S2"), sel := selected_row([])]
    st = selection_state(ledger_of(tmp_path / "a", *rows), _profile(deadline=_at(-1)), NOW)
    assert (st.words, st.warns, st.chosen, st.resolved) == ("unticked", False, [], [])
    assert selection_lines(st) == []
    st2 = selection_state(
        ledger_of(tmp_path / "b", *rows, final_row(["S1", "S2"], 2)), _profile(), NOW
    )
    assert st2.words == "unticked,differs" and st2.warns
    assert selection_lines(st2) == [
        f"selection: final chose S1,S2; nothing ticked (recorded {sel.ts}): "
        "the platform picks by its own rule"
    ]
    last = selection_state(
        ledger_of(tmp_path / "c", *rows, final_row(["S1", "S2"], 2)),
        _profile(board_rule="last"),
        NOW,
    )
    assert last.words == "none" and last.chosen == [] and last.resolved == []


def test_ticking_two_shots_of_one_id_counts_one_submission(tmp_path):
    base = [*up_refs(("S1", "1"), ("S1", "2"), ("S3", "3")), final_row(["S1", "S3"], 2)]
    ok = selection_state(
        ledger_of(tmp_path / "a", *base, selected_row(["S3@3", "S1@1"])), _profile(), NOW
    )
    assert ok.words == "ok" and ok.resolved == ["S3", "S1"] and ok.chosen == ["S3@3", "S1@1"]
    assert selection_lines(ok) == []
    st = selection_state(
        ledger_of(tmp_path / "b", *base, selected_row(["S1@1", "S1@2"])), _profile(), NOW
    )
    assert st.words == "slots,differs" and selection_lines(st) == [
        "selection: 2 recorded (1 distinct), 2 expected (slots=2)",
        "selection: final chose S1,S3; recorded S1@1,S1@2 "
        "(not selected: S3; selected, not final: -)",
    ]


def test_a_foreign_ref_later_bound_to_our_upload_is_read_as_that_id(tmp_path):
    t = _at(-5)
    ledger = ledger_of(
        tmp_path,
        uploaded_row("S1", t),
        foreign_row("k9", _at(-5 + 1 / 60)),
        scored_row("S1", at=_at(-5 + 1 / 60), ref="k9"),
        final_row(["S1"], 1),
        selected_row(["foreign:k9"]),
    )
    st = selection_state(ledger, _profile(), NOW)  # 0.16.0 said differs
    assert st.words == "ok" and st.resolved == ["S1"] and st.to_json()["resolved"] == ["S1"]


def test_a_state_without_resolved_reads_as_its_chosen_labels():
    st = SelectionState(
        chosen=["S1", "S2"], recorded_at=STAMP, words="slots", expected=1,
        final=None, due_at=None, slots=1, deadline=None,
    )  # fmt: skip
    assert st.resolved is None and selection_lines(st) == [
        "selection: 2 recorded, 1 expected (slots=1)"
    ]


def test_differs_line_compares_labels_and_prints_the_recorded_entries():
    assert differs_line(["S1", "S3"], ["S1@1", "S1@2"], ["S1", "S1"]) == (
        "selection: final chose S1,S3; recorded S1@1,S1@2 "
        "(not selected: S3; selected, not final: -)"
    )
    assert differs_line(["S1"], ["S2@4", "S2@5", "foreign:x7"], ["S2", "S2", "foreign:x7"]) == (
        "selection: final chose S1; recorded S2@4,S2@5,foreign:x7 "
        "(not selected: S1; selected, not final: S2,foreign:x7)"
    )
    assert differs_line(["S1"], ["foreign:k9"]) == (  # no labels given: the entries themselves
        "selection: final chose S1; recorded foreign:k9 "
        "(not selected: S1; selected, not final: foreign:k9)"
    )


def test_unticked_line_names_the_final_choice_and_the_record_time():
    assert unticked_line(["S1", "S2"], "2026-10-20T00:00:00.000Z") == (
        "selection: final chose S1,S2; nothing ticked (recorded 2026-10-20T00:00:00.000Z): "
        "the platform picks by its own rule"
    )
    assert unticked_line([], "T") == (
        "selection: final chose -; nothing ticked (recorded T): the platform picks by its own rule"
    )


# --- select --none and --record <id>@<ref> (spec 2026-11-01 §3.2, §3.3) ---

T0, T1, T2, T3 = _at(-5), _at(-4), _at(-3), _at(-1)
T2_PLUS = stamp(parse_stamp(T2) + timedelta(minutes=1))


def _shots(roots, *extra: LedgerRow, **over):
    """S1 S2 S3 staged; S1 uploaded twice (refs 11 and 12), S2 once with no ref on the upload
    row, its platform copy k9 foreign and tied to S2 only by a score; 77 is a teammate's."""
    return seed_ledger(
        roots,
        _profile(**over),
        staged_row("S1"),
        staged_row("S2"),
        staged_row("S3"),
        uploaded_row("S1", T0, ref="11"),
        uploaded_row("S1", T1, ref="12"),
        uploaded_row("S2", T2),
        foreign_row("k9", T2_PLUS),
        scored_row("S2", at=T2_PLUS, ref="k9"),
        foreign_row("77", T3),
        *extra,
    )


def test_select_none_writes_an_empty_selection_once_even_after_the_lock(roots):
    _shots(roots, final_row(["S1"], 1), LedgerRow(event="lock", ts=stamp(), reason="final"))
    out = select(TEST, None, none=True, message="let the platform pick", **_kw(roots))
    assert out.written and out.row.chosen == [] and out.row.message == "let the platform pick"
    assert (out.row.event, out.row.source) == ("selected", "manual")
    assert out.state.words == "unticked,differs"
    assert not select(TEST, None, none=True, **_kw(roots)).written
    later = select(TEST, ["S1@11"], **_kw(roots))  # the newest row is the selection again
    assert later.written and later.state.chosen == ["S1@11"] and later.state.words == "ok"


def test_select_none_without_a_final_is_unticked_and_does_not_warn(roots):
    _shots(roots)
    out = select(TEST, None, none=True, **_kw(roots))
    assert out.written and out.state.words == "unticked" and not out.state.warns


@pytest.mark.parametrize(("entries", "none"), [(["S1"], True), ([], True), (None, False)])
def test_record_and_none_are_exactly_one(roots, entries, none):
    paths = _shots(roots)
    before = paths.configs_submissions_log.read_bytes()
    with pytest.raises(ValidationFailed, match="^invalid: give exactly one") as ei:
        select(TEST, entries, none=none, **_kw(roots))
    assert "--record and --none" in str(ei.value)
    assert paths.configs_submissions_log.read_bytes() == before


@pytest.mark.parametrize(
    "entries",
    [
        ["S1@"],
        ["@11"],
        ["S1 @ "],
        ["S1", "S1@11"],
        ["S1@11", "S1"],
        ["S1@11", "foreign:11"],
        ["foreign:k9", "S2@k9"],
        ["S1@11", "S2@11"],
        ["S1@11", "S1@ 11"],
    ],
)
def test_select_refuses_a_malformed_ref_entry(roots, entries):
    paths = _shots(roots)
    before = paths.configs_submissions_log.read_bytes()
    with pytest.raises(ValidationFailed, match="^invalid:"):
        select(TEST, entries, **_kw(roots))
    assert paths.configs_submissions_log.read_bytes() == before


@pytest.mark.parametrize(
    ("entries", "says"),
    [
        (["S1@"], "entry 'S1@' needs an id before @ and a platform ref after it"),
        (["@11"], "entry '@11' needs an id before @ and a platform ref after it"),
        (["S1@11", "S1@ 11"], "names S1@11 twice"),
        (["S1", "S1@11"], "names S1 both alone and as S1@<ref>: record the id, or each of its"),
        (["S1@11", "foreign:11"], "names the platform ref 11 twice"),
        (["S1@11", "S2@11"], "names the platform ref 11 twice"),
    ],
)
def test_the_invalid_checks_say_which_rule_the_input_broke(roots, entries, says):
    _shots(roots)
    with pytest.raises(ValidationFailed, match="^invalid:") as ei:
        select(TEST, entries, **_kw(roots))
    assert says in str(ei.value)


def test_the_invalid_checks_run_in_the_documented_order(roots):
    _shots(roots)
    with pytest.raises(ValidationFailed, match="needs an id before @"):
        select(TEST, ["S1", "S1", "S2@"], **_kw(roots))
    with pytest.raises(ValidationFailed, match="names S1 twice"):
        select(TEST, ["S1", "S1", "S1@11"], **_kw(roots))
    with pytest.raises(ValidationFailed, match="both alone and as"):
        select(TEST, ["S1", "S1@11", "S2@11"], **_kw(roots))
    with pytest.raises(ValidationFailed, match="^invalid: --record needs at least one"):
        select(TEST, [], **_kw(roots))


def test_a_ref_entry_names_one_shot_of_its_id(roots):
    paths = _shots(roots)
    out = select(TEST, ["S1@12", "S2@k9"], **_kw(roots))  # k9 is only on a scored row
    assert out.row.chosen == ["S1@12", "S2@k9"] and out.state.resolved == ["S1", "S2"]
    assert select(TEST, ["S1"], **_kw(roots)).written  # more precise: written
    assert select(TEST, ["S1@11"], **_kw(roots)).written
    assert _events(paths).count("selected") == 3


@pytest.mark.parametrize(
    ("entry", "word", "says"),
    [
        ("S1@k9", "not_found:", "S1@k9: no upload of S1 carries the platform ref k9; k9 is S2's"),
        ("S1@zz", "not_found:", "S1@zz: no upload of S1 carries the platform ref zz"),
        ("S3@1", "not_uploaded:", None),
        ("S9@1", "not_staged:", None),
        ("foreign:11", "not_found:", "it is S1's upload: record it as S1@11"),
        ("foreign:zz", "not_found:", "foreign:zz is not a foreign upload in the ledger"),
    ],
)
def test_a_ref_entry_that_is_not_that_ids_upload_fails(roots, entry, word, says):
    paths = _shots(roots)
    before = paths.configs_submissions_log.read_bytes()
    with pytest.raises(ValidationFailed, match=f"^{word}") as ei:
        select(TEST, [entry], **_kw(roots))
    assert ei.value.fields["id"] == entry and (says is None or says in str(ei.value))
    if entry == "foreign:zz":
        assert "record it as" not in str(ei.value)
    assert paths.configs_submissions_log.read_bytes() == before


def test_a_ref_that_two_ids_carry_is_named_with_the_first_id_in_sorted_order(roots):
    seed_ledger(
        roots,
        _profile(),
        staged_row("S1"),
        staged_row("S2"),
        staged_row("S3"),
        uploaded_row("S3", T0, ref="dup"),
        uploaded_row("S2", T1, ref="dup"),
        uploaded_row("S1", T2),
    )
    with pytest.raises(ValidationFailed, match="^not_found:") as ei:
        select(TEST, ["S1@dup"], **_kw(roots))
    assert "dup is S2's upload" in str(ei.value)


def test_the_first_failing_ref_entry_in_input_order_is_named(roots):
    _shots(roots)
    with pytest.raises(ValidationFailed, match="^not_found:") as ei:
        select(TEST, ["S1@11", "S2@zz", "S1@yy"], **_kw(roots))
    assert ei.value.fields["id"] == "S2@zz"


def test_spaces_around_at_are_dropped_before_anything_is_compared(roots):
    paths = _shots(roots)
    assert select(TEST, ["S1 @ 11"], **_kw(roots)).row.chosen == ["S1@11"]
    assert not select(TEST, ["S1@11"], **_kw(roots)).written
    assert not select(TEST, ["  S1@11  "], **_kw(roots)).written
    assert _events(paths).count("selected") == 1


def test_a_foreign_ref_that_is_our_upload_is_recorded_with_a_note(roots):
    _shots(roots)
    out = select(TEST, ["foreign:k9"], **_kw(roots))
    assert out.written and out.row.chosen == ["foreign:k9"] and out.state.resolved == ["S2"]
    assert out.notes == ("note: foreign:k9 is S2's upload; it is read as S2",)
    again = select(TEST, ["foreign:k9"], **_kw(roots))
    assert not again.written and again.notes == out.notes  # not written, still said


def test_a_teammates_foreign_ref_has_no_note_and_a_mixed_row_notes_in_row_order(roots):
    _shots(roots, foreign_row("11", T0))  # S1's own upload 11, also written as a foreign row
    out = select(TEST, ["foreign:77", "S1@11"], **_kw(roots))
    assert out.written and out.notes == ()
    out = select(TEST, ["foreign:k9", "foreign:77", "foreign:11"], **_kw(roots))
    assert out.notes == (
        "note: foreign:k9 is S2's upload; it is read as S2",
        "note: foreign:11 is S1's upload; it is read as S1",
    )
    assert owned_note("foreign:k9", "S2") == "note: foreign:k9 is S2's upload; it is read as S2"


def test_select_none_leaves_notes_empty(roots):
    _shots(roots)
    assert select(TEST, None, none=True, **_kw(roots)).notes == ()


def test_two_shots_of_one_id_are_one_slot_and_the_same_set_final_chose(roots):
    _shots(roots, final_row(["S1"], 1))
    out = select(TEST, ["S1@11", "S1@12"], **_kw(roots))
    assert out.state.resolved == ["S1", "S1"] and out.state.words == "ok"
