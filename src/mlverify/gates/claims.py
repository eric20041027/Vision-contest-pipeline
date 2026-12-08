"""What `mlverify next` reads off a claim and its judgement: whether a PASS still rests on the
predictions its runs hold, and which measured files were replaced after the claim was written.

Every function is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from typing import Literal

from mlverify.gates.inputs import GateInputs
from mlverify.gates.rules_eval import quote, with_plugins
from mlverify.measure.judge import measured_shas, replaced_shas
from mlverify.measure.schema import Judgement, PreRegistration, RunCard

Freshness = Literal["fresh", "stale", "unchecked"]
# a run's subset, and the measured files (sha256) a replacement after the claim took away
Cell = tuple[str, str, tuple[str, ...]]


def held_sha(card: RunCard, subset: str) -> str | None:
    """The sha256 of the predictions ``card`` holds for ``subset`` now, if any."""
    entry = card.predictions.get(subset)
    return entry.sha256 if entry is not None else None


def judgement_freshness(inputs: GateInputs, j: Judgement) -> Freshness:
    """What ``mlverify.submit.gate._assert_fresh`` would find in the readings ``j`` cites, as far as
    ``next`` can check it (``_assert_fresh`` loads each reading's run card itself; ``next``
    holds the cards of plan P).

    ``stale`` -- ``submit stage`` refuses with ``stale_judgement:``: a cited reading is not in
    the readings ledger, or its run's card, on the reading's own plan, holds other predictions
    (or none) for the reading's subset now. ``unchecked`` -- a reading's run has no card here on
    that plan (gone, unreadable, or another plan than P): nothing to compare with, so not
    stale, and ``eval judge`` and ``submit stage`` would both fail loading the card. It wins
    over ``stale``: nothing ``next`` could suggest gets past the missing card."""
    cards = {c.run_id: c for c in inputs.runs}
    found: Freshness = "fresh"
    for rid in j.reading_ids:
        r = inputs.readings.by_id.get(rid)
        if r is None:
            found = "stale"
            continue
        card = cards.get(r.run_id)
        if card is None or card.plan_id != r.plan_id:
            return "unchecked"
        if held_sha(card, r.subset) != r.prediction_sha:
            found = "stale"
    return found


def claim_measured(inputs: GateInputs, pr: PreRegistration, run: str, subset: str) -> set[str]:
    """The files of ``run`` on ``subset`` that have a reading for this claim's metric and
    params, as sha256s."""
    pk = inputs.prereg_params[pr.prereg_id]
    return measured_shas(inputs.readings.rows, run, subset, pr.metric, pk)


def replaced_cells(inputs: GateInputs, pr: PreRegistration) -> list[Cell]:
    """The cells `eval judge` would record as ``prediction_replaced`` for this claim, in its
    order (mirrors ``mlverify.measure.judge._replaced_after_measuring``, which loads the cards and
    histories itself; both ask ``replaced_shas``). Empty for a claim the prereg log does not
    hold (`eval judge` refuses it) and for a run whose history does not load."""
    logged_at = inputs.claimed_at.get(pr.prereg_id)
    if logged_at is None:
        return []
    cards = {c.run_id: c for c in inputs.runs}
    cells: list[Cell] = []
    for run in dict.fromkeys((pr.baseline_run, pr.candidate_run)):
        card = cards.get(run)
        events = inputs.replacements.get(run)
        if card is None or not events:
            continue
        for subset in pr.subsets:
            measured = claim_measured(inputs, pr, run, subset)
            gone = replaced_shas(events, subset, held_sha(card, subset), measured, logged_at)
            if gone:
                cells.append((run, subset, tuple(gone)))
    return sorted(cells, key=lambda c: f"{c[0]}/{c[1]}")


def judge_command(inputs: GateInputs, pr: PreRegistration) -> str:
    return with_plugins(
        f"mlverify eval judge --dataset {quote(inputs.dataset)} --prereg {quote(pr.prereg_id)}",
        inputs,
    )
