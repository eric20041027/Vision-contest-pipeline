"""The report of `mlverify next`: seven gates, every pending item in gate order."""

from __future__ import annotations

from mlverify.gates.report import build_report
from mlverify.measure.anchors import anchor_key, set_anchor
from mlverify.measure.metrics import params_key
from mlverify.measure.schema import Anchor

from .builders import (
    TS,
    inputs_for,
    write_backup_row,
    write_dataset,
    write_final,
    write_judgement,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
)

TEST = "demo-test"


def _anchored_baseline(roots, paths) -> None:
    write_run(roots, "baseline")
    reading = write_reading(paths, "baseline", "valA")
    key = anchor_key("fixed-v1", "valA", "accuracy", params_key(reading.params))
    anchor = Anchor(
        run_id="baseline",
        reading_id=reading.reading_id,
        value=reading.value,
        tolerance=0.01,
        set_at=TS,
    )
    set_anchor(paths, key, anchor)


def _states(report) -> list[str]:
    return [g.state for g in report.gates]


def test_items_come_in_gate_order(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate")
    write_run(roots, "extra")  # no reading, no claim: gate 3 has something to do
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    write_profile(roots, TEST, eval_dataset="demo")
    report = build_report(inputs_for(roots, test=TEST))
    gates = [i.gate for i in report.items]
    assert gates == sorted(gates)
    assert {i.step for i in report.items} >= {"claim", "stage"}
    assert report.next is not None
    assert report.next.step == "claim"


def test_also_holds_at_most_five(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    for n in range(8):
        write_run(roots, f"extra{n}")
    report = build_report(inputs_for(roots))
    assert len(report.items) >= 8
    assert len(report.also) == 5
    assert report.also == report.items[1:6]


def test_gate_states(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    report = build_report(inputs_for(roots))
    assert [g.gate for g in report.gates] == [1, 2, 3, 4, 5, 6, 7]
    assert [g.name for g in report.gates][:4] == ["data", "baseline", "claim", "admission"]
    assert _states(report) == ["ok", "ok", "pending", "not_yet", "not_yet", "not_yet", "not_yet"]


def test_admission_is_ok_only_once_a_claim_has_passed(roots):
    """A gate with nothing to do is `ok` when its prerequisite holds; for admission that is a
    PASS, not merely a claim -- after a FAIL or an INVALID nothing was admitted."""
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    for verdict in ("FAIL", "INVALID"):
        write_judgement(paths, "p1", verdict)
        report = build_report(inputs_for(roots))
        assert not [i for i in report.items if i.gate == 4]
        assert _states(report)[2:4] == ["pending", "not_yet"], verdict
    write_judgement(paths, "p1", "PASS")
    report = build_report(inputs_for(roots))
    assert [i.step for i in report.items if i.gate == 4] == ["stage"]  # submit init
    assert _states(report)[3] == "pending"


def test_nothing_pending_means_every_gate_is_ok(roots):
    paths = write_dataset(roots)
    _anchored_baseline(roots, paths)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    paths_t = write_profile(roots, TEST, eval_dataset="demo")
    profile = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, profile, "staged", "s1", eval_run="candidate")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    write_final(paths_t, profile, ["s1"])
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1")
    write_backup_row(paths_t, "verify", "m1")
    report = build_report(inputs_for(roots, test=TEST))
    assert report.next is None
    assert report.items == ()
    assert _states(report) == ["ok"] * 7
