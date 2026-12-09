"""The admission gate (spec 8): a candidate is a PASS judgement, never a good-looking number."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from mlverify.core.errors import ValidationFailed
from mlverify.core.paths import DatasetPaths
from mlverify.fuse.schema import FuseRecord
from mlverify.measure.ledger import READINGS_LEDGER, ReadingsLedger
from mlverify.measure.prereg import (
    bound_judgements,
    claim_params_key,
    load_prereg,
    measured_subsets,
    registered_claims,
)
from mlverify.measure.runs import load_run
from mlverify.measure.schema import Judgement, PreRegistration, RunCard
from mlverify.submit.schema import CandidateKind, Gate


def latest_judgements(eval_paths: DatasetPaths) -> dict[str, Judgement]:
    """The newest judgement of every claim (a re-judged claim's last ledger row wins).

    Only rows made under this configs root's claim text count (C-3,
    ``prereg.bound_judgements``): a PASS another checkout earned under a laxer claim of the
    same id admits nothing here."""
    latest: dict[str, Judgement] = {}
    for j in bound_judgements(eval_paths)[0]:
        latest[j.prereg_id] = j
    return latest


FAILED_CANDIDATE = "failed_candidate"
UNJUDGED_CANDIDATE = "unjudged_candidate"


def failed_claims(latest: dict[str, Judgement], run_id: str) -> list[str]:
    """The claims whose newest judgement names ``run_id`` as the candidate, when none of them
    is a PASS (FAIL and INVALID both count as not passing). ``[]`` when any is a PASS or the run
    was never a candidate."""
    named = [j for j in latest.values() if j.candidate_run == run_id]
    if not named or any(j.verdict == "PASS" for j in named):
        return []
    return sorted(j.prereg_id for j in named)


def unjudged_claims(
    claims: Iterable[PreRegistration],
    latest: dict[str, Judgement],
    readings: ReadingsLedger,
    run_id: str,
) -> list[str]:
    """The claims that name ``run_id`` as their candidate and were never judged, although the
    run has a reading for the claim's metric and params on a claimed subset.

    Claim, measure, look, and skip the judge: ``failed_claims`` reads judgements only, so a
    candidate whose answer was seen but never recorded would pass it. One claimed subset is
    enough -- the number is known. A claim whose cell was never measured says nothing yet.
    ``claims`` is ``mlverify.measure.prereg.registered_claims``; ``latest`` is
    ``latest_judgements``.
    """
    return sorted(
        pr.prereg_id
        for pr in claims
        if pr.candidate_run == run_id
        and pr.prereg_id not in latest
        and measured_subsets(readings, pr, claim_params_key(pr))
    )


def _assert_fresh(data_root: Path, j: Judgement, readings: ReadingsLedger) -> None:
    """Every reading the judgement rests on must still describe the run's current bytes."""
    for rid in j.reading_ids:
        r = readings.by_id.get(rid)
        if r is None:
            raise ValidationFailed(
                f"stale_judgement: {j.prereg_id!r} cites reading {rid[:12]} which is not in "
                "the readings ledger",
                fields={"prereg": j.prereg_id},
            )
        entry = load_run(data_root, r.run_id).predictions.get(r.subset)
        now = entry.sha256 if entry is not None else None
        if now != r.prediction_sha:
            raise ValidationFailed(
                f"stale_judgement: {j.prereg_id!r} judged {r.run_id}/{r.subset} at prediction "
                f"sha {r.prediction_sha[:12]}, the run now has {(now or 'none')[:12]}; "
                "put the judged predictions back to keep this judgement, or write a new claim "
                "on subsets where the new predictions were never measured",
                fields={"prereg": j.prereg_id},
            )


def _assert_no_open_claim(eval_paths: DatasetPaths, run_id: str) -> None:
    """A baseline is a run nobody claims anything about, or one whose claim passed: not a
    candidate that failed, and not one that was measured and left without a verdict."""
    latest = latest_judgements(eval_paths)
    failed = failed_claims(latest, run_id)
    if failed:
        raise ValidationFailed(
            f"{FAILED_CANDIDATE}: run {run_id!r} is the candidate of "
            f"{failed} and none of them passed; a candidate without a passing claim "
            "is not ranked as a baseline (use --kind probe to see its score)",
            fields={"run": run_id},
        )
    unjudged = unjudged_claims(
        [pr for pr, _ in registered_claims(eval_paths)],
        latest,
        ReadingsLedger(eval_paths.measure_dir / READINGS_LEDGER),
        run_id,
    )
    if unjudged:
        raise ValidationFailed(
            f"{UNJUDGED_CANDIDATE}: run {run_id!r} is the candidate of {unjudged}, was measured "
            "on their subsets and was never judged; judge them first (mlverify eval judge "
            f"--dataset {eval_paths.name} --prereg <id>), or use --kind probe to see its score",
            fields={"run": run_id},
        )


def admit(
    data_root: Path,
    eval_paths: DatasetPaths,
    eval_card: RunCard,
    fuse: FuseRecord | None,
    kind: CandidateKind,
    reason: str | None,
) -> Gate:
    if kind != "candidate":
        if not reason:
            raise ValidationFailed(
                f"reason_required: kind={kind} needs --reason", fields={"kind": kind}
            )
        if kind == "baseline":
            _assert_no_open_claim(eval_paths, eval_card.run_id)
        return Gate(admission="waived", judgements=[], reason=reason)
    latest = latest_judgements(eval_paths)
    passing = [
        j for j in latest.values() if j.candidate_run == eval_card.run_id and j.verdict == "PASS"
    ]
    if not passing:
        raise ValidationFailed(
            f"not_admitted: no PASS judgement names {eval_card.run_id!r} as its candidate run",
            fields={"run": eval_card.run_id},
        )
    used: list[Judgement] = []
    if fuse is None:
        used.append(passing[-1])
    else:
        for m in fuse.members:
            match = [j for j in passing if load_prereg(eval_paths, j.prereg_id).component == m.run]
            if not match:
                raise ValidationFailed(
                    f"member_not_admitted: member {m.run!r} of {eval_card.run_id!r} has no PASS "
                    "admission judgement (run `mlverify fuse ablate --preregister` and judge it)",
                    fields={"member": m.run},
                )
            used.append(match[-1])
    readings = ReadingsLedger(eval_paths.measure_dir / READINGS_LEDGER)
    for j in used:
        _assert_fresh(data_root, j, readings)
    return Gate(admission="PASS", judgements=[j.prereg_id for j in used], reason=reason or "")
