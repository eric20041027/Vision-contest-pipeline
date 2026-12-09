import json

import pytest

from helpers import noisy_predictions
from mlverify.core.config import dump_yaml_model
from mlverify.core.errors import IntegrityError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.fuse.schema import FuseRecord, MemberRecord
from mlverify.measure.judge import JudgeSpec, judge_prereg
from mlverify.measure.ledger import JUDGEMENTS_LEDGER, READINGS_LEDGER, ReadingsLedger, append_row
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.prereg import PreregLogEntry, create_prereg, prereg_path, registered_claims
from mlverify.measure.runs import load_run
from mlverify.measure.schema import Judgement, PreRegistration
from mlverify.submit.gate import admit, failed_claims, latest_judgements, unjudged_claims
from submit_fixtures import (
    EVAL,
    STAMP,
    ingest_run,
    random_scores,
    seed_eval_runs,
    seed_judgements,
)


def test_candidate_needs_a_pass_judgement(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    good = load_run(pair.roots.data, "good")
    gate = admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None)
    assert gate.admission == "PASS" and gate.judgements == ["p-good"] and gate.reason == ""
    bad = load_run(pair.roots.data, "bad")
    with pytest.raises(ValidationFailed, match="not_admitted") as ei:
        admit(pair.roots.data, pair.eval_paths, bad, None, "candidate", None)
    assert ei.value.fields == {"run": "bad"}
    assert set(latest_judgements(pair.eval_paths)) == {"p-good", "p-bad"}


@pytest.mark.parametrize("verdicts", [("PASS", "FAIL"), ("FAIL", "PASS")])
def test_same_prereg_uses_its_latest_judgement(pair, verdicts):
    seed_eval_runs(pair)
    ledger = pair.eval_paths.measure_dir / JUDGEMENTS_LEDGER
    for verdict in verdicts:
        append_row(ledger, _judgement("p", "good", verdict))
    good = load_run(pair.roots.data, "good")
    if verdicts[-1] == "FAIL":
        with pytest.raises(ValidationFailed, match="not_admitted"):
            admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None)
    else:
        gate = admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None)
        assert gate.admission == "PASS" and gate.judgements == ["p"]


def test_waived_kinds_need_a_reason(pair):
    seed_eval_runs(pair)
    bad = load_run(pair.roots.data, "bad")
    gate = admit(pair.roots.data, pair.eval_paths, bad, None, "baseline", "first anchor")
    assert gate.admission == "waived" and gate.reason == "first anchor"
    with pytest.raises(ValidationFailed, match="reason_required"):
        admit(pair.roots.data, pair.eval_paths, bad, None, "probe", None)


def test_replaced_predictions_make_the_judgement_stale(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    ds, plan = pair.eval_ds, pair.eval_plan
    samples = ds.subset("valA", plan, paths=pair.eval_paths)
    # Neither a reordering nor a dropped sample: cls predictions are re-sorted by sample_id
    # before hashing, so merely reordering a full sample list reproduces the same sha256, and
    # cls requires every sample present, so dropping one is rejected by check_predictions before
    # admit() is ever reached. noisy_predictions keeps full coverage while guaranteeing
    # different content, which is what a stale judgement needs.
    shuffled = noisy_predictions(samples, ds.card, seed=42, flip=1.0)
    ingest_run(
        pair,
        "good",
        ds,
        "fixed-v1",
        "valA",
        shuffled,
        weights=pair.weights["good"],
        trained_on=("train",),
        replace=True,
    )
    good = load_run(pair.roots.data, "good")
    with pytest.raises(ValidationFailed, match="stale_judgement") as ei:
        admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None)
    assert ei.value.fields == {"prereg": "p-good"}


def _judgement(pid, candidate, verdict):
    return Judgement(
        prereg_id=pid,
        ts=STAMP,
        baseline_run="base",
        candidate_run=candidate,
        metric="accuracy",
        metric_version="1",
        params={},
        higher_is_better=True,
        per_subset={},
        bases_positive=2,
        sigma_p=None,
        verdict=verdict,
        reasons=[],
        reading_ids=[],
        bootstrap={"resamples": 50, "seed": 0},
    )


def _prereg(pair, pid, component, candidate):
    pr = PreRegistration(
        prereg_id=pid,
        claim="x",
        component=component,
        component_class="model",
        baseline_run="base",
        candidate_run=candidate,
        metric="accuracy",
        subsets=["valA", "valB"],
        created_at=STAMP,
    )
    path = prereg_path(pair.eval_paths, pid)
    dump_yaml_model(pr, path)
    append_row(
        pair.eval_paths.prereg_log,
        PreregLogEntry(prereg_id=pid, sha256=sha256_file(path), ts=STAMP),
    )


def test_fusion_candidate_needs_every_member_admitted(pair):
    seed_eval_runs(pair)
    ingest_run(
        pair,
        "fused",
        pair.eval_ds,
        "fixed-v1",
        "valA",
        random_scores(pair.eval_ds.subset("valA", pair.eval_plan, paths=pair.eval_paths), seed=5),
        weights=None,
        trained_on=("train",),
    )
    fuse = FuseRecord(
        run_id="fused",
        recipe_id="r",
        recipe_sha256="s" * 64,
        method="mean",
        method_version="1",
        params={},
        members=[
            MemberRecord(run="good", weight=1.0, trained_on=["train"]),
            MemberRecord(run="bad", weight=1.0, trained_on=["train"]),
        ],
        mlverify_version="0",
    )
    ledger = pair.eval_paths.measure_dir / JUDGEMENTS_LEDGER
    _prereg(pair, "r-admit-good", "good", "fused")
    append_row(ledger, _judgement("r-admit-good", "fused", "PASS"))
    fused = load_run(pair.roots.data, "fused")
    with pytest.raises(ValidationFailed, match="member_not_admitted") as ei:
        admit(pair.roots.data, pair.eval_paths, fused, fuse, "candidate", None)
    assert ei.value.fields == {"member": "bad"}
    _prereg(pair, "r-admit-bad", "bad", "fused")
    append_row(ledger, _judgement("r-admit-bad", "fused", "FAIL"))
    with pytest.raises(ValidationFailed, match="member_not_admitted"):
        admit(pair.roots.data, pair.eval_paths, fused, fuse, "candidate", None)
    append_row(ledger, _judgement("r-admit-bad", "fused", "PASS"))
    gate = admit(pair.roots.data, pair.eval_paths, fused, fuse, "candidate", None)
    assert gate.judgements == ["r-admit-good", "r-admit-bad"]


def test_failed_claims_needs_every_claim_of_the_run_to_have_failed():
    latest = {
        "p1": _judgement("p1", candidate="good", verdict="PASS"),
        "p2": _judgement("p2", candidate="good", verdict="FAIL"),
        "p3": _judgement("p3", candidate="bad", verdict="INVALID"),
        "p4": _judgement("p4", candidate="bad", verdict="FAIL"),
    }
    assert failed_claims(latest, "good") == []
    assert failed_claims(latest, "bad") == ["p3", "p4"]
    assert failed_claims(latest, "never-claimed") == []


def test_admit_refuses_a_failed_candidate_as_baseline_but_not_as_probe(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    bad = load_run(pair.roots.data, "bad")
    with pytest.raises(ValidationFailed, match="^failed_candidate: ") as ei:
        admit(pair.roots.data, pair.eval_paths, bad, None, "baseline", "ref")
    assert ei.value.fields == {"run": "bad"} and "--kind probe" in str(ei.value)
    gate = admit(pair.roots.data, pair.eval_paths, bad, None, "probe", "look")
    assert gate.admission == "waived"
    good = load_run(pair.roots.data, "good")
    assert admit(pair.roots.data, pair.eval_paths, good, None, "baseline", "ref").admission == (
        "waived"
    )


def _claim(pair, pid, candidate, *, baseline="good", subsets=("valA", "valB"), min_bases=2):
    """A claim registered the way the CLI does it: refused if the candidate was measured."""
    create_prereg(
        pair.eval_paths,
        PreRegistration(
            prereg_id=pid,
            claim="x",
            component=candidate,
            component_class="model",
            baseline_run=baseline,
            candidate_run=candidate,
            metric="accuracy",
            subsets=list(subsets),
            min_bases=min_bases,
            created_at=STAMP,
        ),
        ReadingsLedger(pair.eval_paths.measure_dir / READINGS_LEDGER),
    )


def _measure(pair, run, subsets=("valA", "valB")):
    measure_run(
        MeasureSpec(
            run_id=run,
            metrics=["accuracy"],
            subsets=list(subsets),
            data_root=pair.roots.data,
            configs_root=pair.roots.configs,
        )
    )


def _judge(pair, pid):
    return judge_prereg(
        JudgeSpec(
            dataset=EVAL,
            prereg_id=pid,
            resamples=50,
            seed=0,
            data_root=pair.roots.data,
            configs_root=pair.roots.configs,
        )
    )


def _as_baseline(pair, run):
    card = load_run(pair.roots.data, run)
    return admit(pair.roots.data, pair.eval_paths, card, None, "baseline", "ref")


def test_a_measured_candidate_that_was_never_judged_cannot_be_a_baseline(pair):
    """Claim, measure, look at the number, skip the judge: the answer was seen, so the run is
    not a baseline until the claim has a verdict."""
    seed_eval_runs(pair)
    _claim(pair, "p-bad", "bad")
    assert _as_baseline(pair, "bad").admission == "waived"  # claimed, nothing measured yet
    _measure(pair, "bad", subsets=["valA"])  # one claimed subset is an answer already
    with pytest.raises(ValidationFailed, match="^unjudged_candidate: ") as ei:
        _as_baseline(pair, "bad")
    message = str(ei.value)
    assert ei.value.fields == {"run": "bad"}
    assert "['p-bad']" in message and "mlverify eval judge" in message and "--kind probe" in message
    bad = load_run(pair.roots.data, "bad")
    gate = admit(pair.roots.data, pair.eval_paths, bad, None, "probe", "look")
    assert gate.admission == "waived"
    _measure(pair, "good")
    _measure(pair, "bad")
    assert _judge(pair, "p-bad").verdict == "FAIL"  # judged: the verdict decides from here on
    with pytest.raises(ValidationFailed, match="^failed_candidate: "):
        _as_baseline(pair, "bad")


def test_a_passed_candidate_with_another_measured_claim_must_have_it_judged_too(pair):
    seed_eval_runs(pair)
    _claim(pair, "p1", "good", baseline="bad")
    _claim(pair, "p2", "good", baseline="bad")
    # a third claim on a subset nobody measures
    _claim(pair, "p-sealed", "good", baseline="bad", subsets=("holdout",), min_bases=1)
    _measure(pair, "good")
    _measure(pair, "bad")
    assert _judge(pair, "p1").verdict == "PASS"
    with pytest.raises(ValidationFailed, match="^unjudged_candidate: ") as ei:
        _as_baseline(pair, "good")
    assert "['p2']" in str(ei.value)  # not p1 (judged), not p-sealed (its subset was not measured)
    _judge(pair, "p2")
    assert _as_baseline(pair, "good").admission == "waived"


def test_unjudged_claims_reads_only_registered_claims_of_that_candidate(pair):
    seed_eval_runs(pair)
    _claim(pair, "p-bad", "bad")
    _measure(pair, "good")
    _measure(pair, "bad")
    claims = [pr for pr, _ in registered_claims(pair.eval_paths)]
    readings = ReadingsLedger(pair.eval_paths.measure_dir / READINGS_LEDGER)
    assert unjudged_claims(claims, {}, readings, "bad") == ["p-bad"]
    assert unjudged_claims(claims, {}, readings, "good") == []  # the baseline of p-bad
    judged = {"p-bad": _judgement("p-bad", "bad", "INVALID")}
    assert unjudged_claims(claims, judged, readings, "bad") == []


def test_a_removed_or_edited_claim_stops_the_baseline_gate_instead_of_opening_it(pair):
    seed_eval_runs(pair)
    _claim(pair, "p-bad", "bad")
    _measure(pair, "bad")
    path = prereg_path(pair.eval_paths, "p-bad")
    kept = path.read_bytes()
    path.write_bytes(kept.replace(b"candidate_run: bad", b"candidate_run: nobody"))
    with pytest.raises(IntegrityError, match="^mismatch: "):
        _as_baseline(pair, "bad")
    path.unlink()
    with pytest.raises(ValidationFailed, match="^not_found: .*yaml is gone") as ei:
        _as_baseline(pair, "bad")
    assert ei.value.fields == {"prereg": "p-bad"}
    path.write_bytes(kept)
    with pytest.raises(ValidationFailed, match="^unjudged_candidate: "):
        _as_baseline(pair, "bad")


def _rewrite_pass(pair, **update):
    """Replace ``p-good``'s PASS row with a copy holding ``update`` (``None`` drops the key, as
    a 0.18 row has none of the four keys 1.0 added)."""
    ledger = pair.eval_paths.measure_dir / JUDGEMENTS_LEDGER
    (row,) = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert row["prereg_id"] == "p-good" and row["verdict"] == "PASS"
    for key, value in update.items():
        if value is None:
            row.pop(key)
        else:
            row[key] = value
    ledger.write_bytes((json.dumps(row) + "\n").encode("utf-8"))


def test_a_pass_made_under_another_claim_text_does_not_admit(pair):
    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=False)
    _rewrite_pass(pair, prereg_sha256="0" * 64)
    good = load_run(pair.roots.data, "good")
    with pytest.raises(ValidationFailed, match="^not_admitted:"):
        admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None)


def test_a_pass_written_before_1_0_still_admits(pair):
    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=False)
    _rewrite_pass(pair, prereg_sha256=None, t_min=None, min_bases=None, plan_id=None)
    good = load_run(pair.roots.data, "good")
    assert admit(pair.roots.data, pair.eval_paths, good, None, "candidate", None).admission == (
        "PASS"
    )
