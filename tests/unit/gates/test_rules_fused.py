"""Fused runs in `mlverify next`: admitted member by member through `mlverify fuse ablate`."""

from __future__ import annotations

from legacy_names import fuse_under_the_other_name
from mlverify.fuse.build import record_path
from mlverify.gates.report import build_report
from mlverify.gates.rules_eval import claim_items
from mlverify.gates.rules_final import final_items
from mlverify.gates.rules_judge import held_claims, judge_items
from mlverify.gates.rules_submit import stage_items
from mlverify.measure.anchors import anchor_key, set_anchor
from mlverify.measure.metrics import params_key
from mlverify.measure.schema import Anchor

from .accepted import refusals
from .builders import (
    AFTER,
    TS,
    fuse_ablate,
    inputs_for,
    rebuild_fused,
    replace_predictions,
    write_dataset,
    write_fused_run,
    write_judgement,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
)

TEST = "demo-test"


def _members(roots):
    """A dataset with an anchored baseline and two measured members ``a`` and ``b``."""
    paths = write_dataset(roots)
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
    for m in ("a", "b"):
        write_run(roots, m)
        for s in ("valA", "valB"):
            write_reading(paths, m, s)
    return paths


def test_a_fused_run_is_claimed_through_fuse_ablate(roots):
    _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    (item,) = claim_items(inputs_for(roots))
    assert item.step == "claim"
    assert item.subject == "fuse-ens"
    assert item.command == (
        "mlverify fuse ablate --dataset demo --recipe ens --preregister --metric accuracy "
        "--bases valA,valB"
    )


def test_a_fused_run_without_its_record_uses_a_recipe_placeholder(roots):
    _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    record_path(roots.data, "fuse-ens").unlink()
    (item,) = claim_items(inputs_for(roots))
    assert "--recipe <recipe-id>" in item.command


def test_after_ablate_the_variants_are_measured_first_and_never_claimed(roots):
    _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    fuse_ablate(roots, "ens", ["a", "b"])
    inputs = inputs_for(roots)
    assert claim_items(inputs) == []  # variants are baselines, the full recipe a candidate
    items = judge_items(inputs)
    assert [i.subject for i in items] == ["ens-admit-a", "ens-admit-b"]
    assert [i.command for i in items] == [
        "mlverify eval measure --run fuse-ens-minus-a --metrics accuracy",
        "mlverify eval measure --run fuse-ens-minus-b --metrics accuracy",
    ]


def test_variants_built_without_preregister_are_not_ablated_themselves(roots):
    _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    write_fused_run(roots, "ens-minus-a", ["b"])
    write_fused_run(roots, "ens-minus-b", ["a"])
    items = claim_items(inputs_for(roots))
    assert [i.subject for i in items] == ["fuse-ens"]


def _ablated_and_measured(roots):
    paths = _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    claims = fuse_ablate(roots, "ens", ["a", "b"])
    for run in ("fuse-ens", "fuse-ens-minus-a", "fuse-ens-minus-b"):
        for s in ("valA", "valB"):
            write_reading(paths, run, s, ts="2026-11-03T00:00:00.000Z")
    write_profile(roots, "demo-test", eval_dataset="demo")
    return paths, claims


def test_a_fused_candidate_is_staged_only_when_every_member_passed(roots):
    paths, _ = _ablated_and_measured(roots)
    write_judgement(paths, "ens-admit-a", "PASS")
    write_judgement(paths, "ens-admit-b", "FAIL")
    inputs = inputs_for(roots)
    assert stage_items(inputs) == []  # stage would say member_not_admitted
    # one member's PASS admits nothing: gate 4 has nothing to do and is not `ok`
    assert {g.gate: g.state for g in build_report(inputs).gates}[4] == "not_yet"
    write_judgement(paths, "ens-admit-b", "PASS")
    (item,) = stage_items(inputs_for(roots))
    assert item.subject == "fuse-ens"


def test_a_fused_run_rebuilt_from_a_changed_member_asks_for_the_member_file_first(roots):
    """`fuse build --replace` from the members as they are writes the file the run already
    holds: nothing changes and the same step would come back. The file to put back is a
    member's; `next` cannot tell which one (fuse.json keeps the last build only)."""
    paths, _ = _ablated_and_measured(roots)
    write_judgement(paths, "ens-admit-a", "PASS", ts="2026-11-04T00:00:00.000Z")
    replace_predictions(roots, "a", "valA", ts=AFTER)  # member a ingested again
    rebuild_fused(roots, "ens", "valA", ts=AFTER)  # and the fusion built again from it
    inputs = inputs_for(roots)
    items = judge_items(inputs)
    assert [i.subject for i in items] == ["ens-admit-a", "ens-admit-b"]  # judged PASS, unjudged
    member = (
        "mlverify eval ingest --run <member-run> --dataset demo --plan fixed-v1 --subset valA "
        "--format <format> --src <predictions> --replace"
    )
    build = (
        "mlverify fuse build --dataset demo --recipe ens --run fuse-ens --subsets valA --replace"
    )
    for item in items:
        assert (item.command, item.then) == (member, build)
        assert "prediction_replaced: fuse-ens/valA" in item.why and "member" in item.why
        assert refusals(item.command, inputs) == []
        assert refusals(item.then, inputs) == []
    assert stage_items(inputs) == []
    replace_predictions(roots, "a", "valA", rev=0, ts=AFTER)  # the member's first file again
    for item in judge_items(inputs_for(roots)):
        assert (item.command, item.then) == (build, None)  # now a rebuild writes another file


def test_a_claim_on_a_member_that_never_changed_does_not_hold_the_put_back(roots):
    """Member b has a PASS of its own and was never replaced: it is not the file to put back,
    so nothing that claim stands on is at risk."""
    paths, _ = _ablated_and_measured(roots)
    write_prereg(paths, "p-b", baseline="baseline", candidate="b")
    write_judgement(paths, "p-b", "PASS")
    replace_predictions(roots, "a", "valA", ts=AFTER)
    rebuild_fused(roots, "ens", "valA", ts=AFTER)
    inputs = inputs_for(roots)
    assert held_claims(inputs) == []
    items = judge_items(inputs)
    assert [i.subject for i in items] == ["ens-admit-a", "ens-admit-b"]
    assert all(i.command.startswith("mlverify eval ingest --run <member-run> ") for i in items)


def test_a_member_put_back_is_held_while_it_would_cost_a_claim_on_that_member(roots):
    """Member a's corrected file is what p-a passed on: putting a's first file back, which is
    what brings the fused file back, would make that PASS stale."""
    paths, _ = _ablated_and_measured(roots)
    replace_predictions(roots, "a", "valA", ts=AFTER)
    rebuild_fused(roots, "ens", "valA", ts=AFTER)
    write_prereg(paths, "p-a", baseline="baseline", candidate="a", ts="2026-11-06T00:00:00.000Z")
    for subset in ("valA", "valB"):
        write_reading(paths, "a", subset, ts="2026-11-07T00:00:00.000Z")
    write_judgement(paths, "p-a", "PASS", ts="2026-11-08T00:00:00.000Z")
    inputs = inputs_for(roots)
    assert judge_items(inputs) == []
    held = held_claims(inputs)
    assert [h.subject for h in held] == ["ens-admit-a", "ens-admit-b"]
    for h in held:
        assert "p-a" in h.why and "member" in h.why


def test_a_fused_candidate_with_an_unreadable_record_is_not_staged(roots):
    paths, _ = _ablated_and_measured(roots)
    write_judgement(paths, "ens-admit-a", "PASS")
    write_judgement(paths, "ens-admit-b", "PASS")
    record_path(roots.data, "fuse-ens").write_text("{ not json", encoding="utf-8", newline="\n")
    assert stage_items(inputs_for(roots)) == []


def test_a_fused_run_missing_a_subset_is_built_there_not_ingested(roots):
    """`eval ingest` refuses a fused run (fusion_run:); its subsets come from `fuse build`."""
    paths = _members(roots)
    write_fused_run(roots, "ens", ["a", "b"], subsets=("valA",))
    write_prereg(paths, "p1", baseline="baseline", candidate="fuse-ens")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == (
        "mlverify fuse build --dataset demo --recipe ens --run fuse-ens --subsets valB"
    )


def test_a_fused_candidate_whose_member_lacks_an_eval_subset_ingests_the_member_first(roots):
    """`fuse build --subsets valB` refuses while a member has no valB (`member 'c' has no
    predictions for subset 'valB'`), so the member's ingest comes first."""
    paths = _members(roots)
    write_run(roots, "c", predictions=("valA",))
    write_fused_run(roots, "ens", ["a", "c"], subsets=("valA",))
    write_prereg(paths, "p1", baseline="baseline", candidate="fuse-ens")
    (item,) = judge_items(inputs_for(roots))
    assert item.command == (
        "mlverify eval ingest --run c --dataset demo --plan fixed-v1 --subset valB "
        "--format <format> --src <predictions>"
    )
    assert "Member c" in item.why and "valB" in item.why and "fuse build" in item.why


def test_a_fused_run_whose_member_has_no_card_ingests_that_member(roots):
    paths = _members(roots)
    write_fused_run(roots, "ens", ["a", "ghost"], subsets=("valA",))
    write_prereg(paths, "p1", baseline="baseline", candidate="fuse-ens")
    (item,) = judge_items(inputs_for(roots))
    assert item.command.startswith("mlverify eval ingest --run ghost --dataset demo ")
    assert "--subset valB " in item.command
    assert item.command.endswith("--trained-on train")  # a new run names what it trained on


def test_a_fused_member_of_a_fused_run_is_followed_down_to_its_own_members(roots):
    """`eval ingest` refuses the fused member too (fusion_run:); its own members come first."""
    paths = _members(roots)
    write_run(roots, "c", predictions=("valA",))
    write_fused_run(roots, "inner", ["a", "c"], subsets=("valA",))
    write_fused_run(roots, "outer", ["fuse-inner", "b"], subsets=("valA",))
    write_prereg(paths, "p1", baseline="baseline", candidate="fuse-outer")
    (item,) = judge_items(inputs_for(roots))
    assert item.command.startswith("mlverify eval ingest --run c ")
    assert "--subset valB " in item.command


def _fused_upload(roots, with_holdout: tuple[str, ...]):
    """Fused run ``fuse-ens`` of ``a`` and ``b`` built on valA and valB, staged as s1 and
    uploaded; the members in ``with_holdout`` also have holdout predictions."""
    write_dataset(roots)
    for m in ("a", "b"):
        extra = ("holdout",) if m in with_holdout else ()
        write_run(roots, m, predictions=("valA", "valB", *extra))
    write_fused_run(roots, "ens", ["a", "b"])
    paths_t = write_profile(roots, TEST, eval_dataset="demo")
    profile = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, profile, "staged", "s1", eval_run="fuse-ens")
    write_ledger_row(paths_t, profile, "uploaded", "s1")


def test_a_fused_run_whose_member_lacks_the_subset_ingests_the_member_first(roots):
    _fused_upload(roots, with_holdout=())
    (item,) = final_items(inputs_for(roots, test=TEST))
    assert item.command.startswith("mlverify eval ingest --run a ")
    assert "--subset holdout " in item.command
    assert "fuse build" not in item.command
    assert "--trained-on" not in item.command  # a keeps the trained_on on its card
    assert "Member a" in item.why and "holdout" in item.why and "fuse build" in item.why


def test_the_first_member_lacking_the_subset_in_member_order_is_ingested(roots):
    _fused_upload(roots, with_holdout=("a",))
    (item,) = final_items(inputs_for(roots, test=TEST))
    assert item.command.startswith("mlverify eval ingest --run b ")
    assert "--subset holdout " in item.command


def test_a_fused_run_whose_members_all_have_the_subset_is_rebuilt(roots):
    _fused_upload(roots, with_holdout=("a", "b"))
    (item,) = final_items(inputs_for(roots, test=TEST))
    assert item.command == (
        "mlverify fuse build --dataset demo --recipe ens --run fuse-ens --subsets holdout"
    )


def test_a_run_that_is_a_claims_baseline_is_not_a_new_candidate(roots):
    paths = _members(roots)
    write_run(roots, "older")
    write_run(roots, "newer")
    write_prereg(paths, "p1", baseline="older", candidate="newer")
    assert claim_items(inputs_for(roots)) == []


def test_next_treats_a_run_fused_under_the_other_name_as_fused(roots):
    from mlverify.measure.runs import run_dir

    _members(roots)
    write_fused_run(roots, "ens", ["a", "b"])
    before = claim_items(inputs_for(roots))
    fuse_under_the_other_name(run_dir(roots.data, "fuse-ens") / "run.yaml")
    assert claim_items(inputs_for(roots)) == before
