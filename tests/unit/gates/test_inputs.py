"""`mlverify.gates.inputs.load_inputs`: how a contest's records become one snapshot."""

from __future__ import annotations

import pytest

from helpers import make_card
from mlverify.core.errors import ValidationFailed
from mlverify.gates.inputs import load_inputs

from .builders import (
    LATER,
    add_plan,
    inputs_for,
    paths_of,
    write_audit,
    write_dataset,
    write_judgement,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
)


def test_a_missing_dataset_card_fails(roots):
    with pytest.raises(ValidationFailed, match="dataset card not found"):
        inputs_for(roots, "nothing")


def test_a_fresh_dataset_has_nothing_yet(roots):
    from mlverify.core.config import dump_yaml_model

    paths = paths_of(roots, "demo")
    dump_yaml_model(make_card("cls", name="demo"), paths.card_yaml)
    got = inputs_for(roots)
    assert got.plan is None
    assert got.runs == ()
    assert got.test is None
    assert got.has_audit is False


def test_one_plan_is_chosen_without_asking(roots):
    write_dataset(roots)
    assert inputs_for(roots).plan.plan_id == "fixed-v1"


def test_two_plans_without_a_hint_are_ambiguous(roots):
    paths = write_dataset(roots)
    add_plan(paths, "fixed-v2")
    with pytest.raises(ValidationFailed, match="ambiguous_plan:") as e:
        inputs_for(roots)
    assert "fixed-v1" in str(e.value) and "fixed-v2" in str(e.value)


def test_the_test_profile_picks_the_plan(roots):
    paths = write_dataset(roots)
    add_plan(paths, "fixed-v2")
    write_profile(roots, "demo-test", eval_dataset="demo", plan_id="fixed-v2")
    assert inputs_for(roots).plan.plan_id == "fixed-v2"


def test_claims_judged_on_another_plan_are_left_out(roots):
    """A judgement's readings say which plan its claim belongs to (`eval judge` refuses readings
    of two plans); a claim with no judgement, or one citing no reading, stays."""
    paths = write_dataset(roots)
    for run in ("baseline", "candidate"):
        write_run(roots, run)
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    for run in ("baseline", "candidate"):
        for s in ("valA", "valB"):
            write_reading(paths, run, s, ts=LATER)
    write_judgement(paths, "p1", "PASS")
    write_prereg(paths, "p2", baseline="baseline", candidate="other")
    write_prereg(paths, "p3", baseline="nobody", candidate="other")
    write_judgement(paths, "p3", "FAIL")  # missing_readings: it cites none
    add_plan(paths, "v2")
    on_v1 = inputs_for(roots, plan_id="fixed-v1")
    assert [pr.prereg_id for pr in on_v1.preregs] == ["p1", "p2", "p3"]
    assert set(on_v1.judgements) == {"p1", "p3"}
    on_v2 = inputs_for(roots, plan_id="v2")
    assert [pr.prereg_id for pr in on_v2.preregs] == ["p2", "p3"]
    assert set(on_v2.judgements) == {"p3"}


def test_a_plan_that_disagrees_with_the_test_profile_fails(roots):
    paths = write_dataset(roots)
    add_plan(paths, "fixed-v2")
    write_profile(roots, "demo-test", eval_dataset="demo", plan_id="fixed-v2")
    with pytest.raises(ValidationFailed, match="mismatch:"):
        inputs_for(roots, plan_id="fixed-v1")


def test_a_plan_that_does_not_exist_is_not_found(roots):
    write_dataset(roots)
    with pytest.raises(ValidationFailed, match="not_found:"):
        inputs_for(roots, plan_id="nope")


def test_the_test_dataset_is_found_by_its_eval_dataset(roots):
    write_dataset(roots)
    write_profile(roots, "demo-test", eval_dataset="demo")
    write_profile(roots, "other-test", eval_dataset="other")
    got = inputs_for(roots)
    assert got.test is not None and got.test.name == "demo-test"


def test_two_test_datasets_are_ambiguous(roots):
    write_dataset(roots)
    write_profile(roots, "t-a", eval_dataset="demo")
    write_profile(roots, "t-b", eval_dataset="demo")
    with pytest.raises(ValidationFailed, match="ambiguous_test:") as e:
        inputs_for(roots)
    assert "t-a" in str(e.value) and "t-b" in str(e.value)
    assert inputs_for(roots, test="t-b").test.name == "t-b"


def test_a_test_profile_for_another_dataset_fails(roots):
    write_dataset(roots)
    write_profile(roots, "t-x", eval_dataset="other")
    with pytest.raises(ValidationFailed, match="mismatch:"):
        inputs_for(roots, test="t-x")


def test_an_unreadable_profile_is_counted(roots):
    write_dataset(roots)
    broken = paths_of(roots, "broken-test").submit_yaml
    broken.parent.mkdir(parents=True)
    broken.write_text("dataset: [unclosed\n", encoding="utf-8", newline="\n")
    got = inputs_for(roots)
    assert got.unreadable_profiles == 1
    assert got.test is None


def test_an_unreadable_run_card_is_counted_not_fatal(roots):
    write_dataset(roots)
    write_run(roots, "good")
    bad = roots.data / "runs" / "x" / "run.yaml"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"\xff\xfe\x00garbage")
    got = inputs_for(roots)
    assert got.unreadable_runs == 1
    assert [r.run_id for r in got.runs] == ["good"]


def test_runs_are_this_dataset_and_plan_in_creation_order(roots):
    paths = write_dataset(roots)
    add_plan(paths, "fixed-v2")
    write_run(roots, "late", created_at="2026-11-03T00:00:00.000Z")
    write_run(roots, "early", created_at="2026-11-01T00:00:00.000Z")
    write_run(roots, "elsewhere", dataset="other")
    write_run(roots, "otherplan", plan_id="fixed-v2")
    got = inputs_for(roots, plan_id="fixed-v1")
    assert [r.run_id for r in got.runs] == ["early", "late"]


def test_an_unadopted_shared_ledger_is_recorded_not_raised(roots):
    write_dataset(roots)
    write_profile(roots, "demo-test", eval_dataset="demo", ledger="shared")
    got = inputs_for(roots)
    assert got.test.adopt_needed is True
    assert got.test.ledger is None


def test_an_unknown_metric_in_a_claim_fails(roots):
    paths = write_dataset(roots)
    write_prereg(paths, "c1", baseline="a", candidate="b", metric="no-such-metric")
    with pytest.raises(ValidationFailed, match=r"^unknown_metric: .*no-such-metric"):
        inputs_for(roots)


def test_an_unknown_metric_in_the_test_profile_fails(roots):
    write_dataset(roots)
    write_profile(roots, "demo-test", eval_dataset="demo", metric="no-such-metric")
    with pytest.raises(ValidationFailed, match=r"^unknown_metric: .*no-such-metric"):
        inputs_for(roots)


def test_a_test_profile_naming_a_plan_that_does_not_exist_is_not_found(roots):
    paths = write_dataset(roots)
    add_plan(paths, "fixed-v2")
    write_profile(roots, "demo-test", eval_dataset="demo", plan_id="fixed-v9")
    with pytest.raises(ValidationFailed, match=r"^not_found: .*fixed-v9"):
        inputs_for(roots)


def test_audit_files_are_seen(roots):
    paths = write_dataset(roots)
    assert inputs_for(roots).has_audit is False
    write_audit(paths, groups={"s1": "dup0001"})
    got = inputs_for(roots)
    assert got.has_audit is True and got.has_audit_groups is True
    write_audit(paths, groups={})
    got = inputs_for(roots)
    assert got.has_audit is True and got.has_audit_groups is False


def test_loading_creates_nothing(roots):
    write_dataset(roots)
    write_profile(roots, "demo-test", eval_dataset="demo")
    before = sorted(p for p in roots.data.rglob("*"))
    before_c = sorted(p for p in roots.configs.rglob("*"))
    load_inputs(paths_of(roots, "demo"), plan_id=None, test=None)
    assert sorted(roots.data.rglob("*")) == before
    assert sorted(roots.configs.rglob("*")) == before_c
