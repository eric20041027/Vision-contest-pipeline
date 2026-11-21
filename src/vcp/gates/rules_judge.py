"""The judge step of `vcp next` (gate 4, first half): each claim's runs measured on the
predictions they hold now, then the judgement -- and a PASS whose readings went stale judged
again.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from collections.abc import Mapping

from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item
from vcp.gates.rules_eval import (
    ingest_command,
    measure_or_ingest,
    params_suffix,
    quote,
    with_plugins,
)
from vcp.measure.judge import _latest
from vcp.measure.schema import Judgement, PreRegistration, RunCard


def stale_judgement(inputs: GateInputs, j: Judgement) -> bool:
    """Whether ``submit stage`` would refuse to admit on ``j`` with ``stale_judgement:``
    (mirrors ``vcp.submit.gate._assert_fresh``, which loads each run card itself): a reading
    it cites is gone, or was taken on predictions the run's card no longer holds."""
    cards = {c.run_id: c for c in inputs.runs}
    for rid in j.reading_ids:
        r = inputs.readings.by_id.get(rid)
        card = cards.get(r.run_id) if r is not None else None
        entry = card.predictions.get(r.subset) if card is not None and r is not None else None
        if entry is None or r is None or entry.sha256 != r.prediction_sha:
            return True
    return False


def _fresh(
    inputs: GateInputs, cards: Mapping[str, RunCard], run: str, subset: str, pr: PreRegistration
) -> bool:
    """Whether ``eval judge`` has a usable reading of ``run`` here: its newest one for the
    claim's metric and params (``vcp.measure.judge._latest``), taken on the predictions the
    card holds now (judge refuses any other, ``_assert_reading_matches_card``). A run with no
    card on this plan cannot be checked; any reading counts."""
    pk = inputs.prereg_params[pr.prereg_id]
    r = _latest(inputs.readings.rows, run, subset, pr.metric, pk)
    if r is None:
        return False
    card = cards.get(run)
    if card is None:
        return True
    entry = card.predictions.get(subset)
    return entry is not None and entry.sha256 == r.prediction_sha


def _judge_command(inputs: GateInputs, pr: PreRegistration) -> str:
    return with_plugins(
        f"vcp eval judge --dataset {quote(inputs.dataset)} --prereg {quote(pr.prereg_id)}",
        inputs,
    )


def _judge_item(inputs: GateInputs, pr: PreRegistration, *, stale: bool) -> Item:
    """The claim's next step: both runs measured on every claimed subset -- the baseline first,
    since ``eval judge`` without its readings appends a permanent FAIL (``missing_readings``)
    -- then the judgement. ``stale``: the claim's PASS cites readings of replaced predictions."""
    candidate = pr.candidate_run
    cards = {c.run_id: c for c in inputs.runs}
    known = set(cards) | {r.run_id for r in inputs.readings.rows}
    if candidate not in known:
        return Item(
            "judge",
            pr.prereg_id,
            ingest_command(inputs, candidate),
            f"The claim's run ({candidate}) has no run card on this plan and no readings yet.",
        )
    if pr.baseline_run not in known:  # preregister does not check it; measure would refuse
        return Item(
            "judge",
            pr.prereg_id,
            ingest_command(inputs, pr.baseline_run),
            f"The claim's baseline ({pr.baseline_run}) has no run card on this plan and no "
            "readings yet.",
        )
    lead = f"The PASS of {pr.prereg_id} rests on replaced predictions. " if stale else ""
    for run, role in ((pr.baseline_run, "baseline"), (candidate, "candidate")):
        missing = [s for s in pr.subsets if not _fresh(inputs, cards, run, s, pr)]
        if not missing:
            continue
        why = f"{lead}Measure the {role} on the claimed subsets still missing: {', '.join(missing)}"
        if role == "baseline":
            why += "; judging without them appends a permanent FAIL (missing_readings)"
        command = f"vcp eval measure --run {quote(run)} --metrics {quote(pr.metric)}"
        measure = Item(
            "judge",
            pr.prereg_id,
            with_plugins(command + params_suffix(pr.params), inputs),
            why + ".",
            _judge_command(inputs, pr) if stale else None,
        )
        return measure_or_ingest(inputs, cards.get(run), measure)
    why = "The candidate has a reading on every claimed subset."
    if stale:
        why = f"{lead}Judge it again on the new readings."
    return Item("judge", pr.prereg_id, _judge_command(inputs, pr), why)


def judge_items(inputs: GateInputs) -> list[Item]:
    """Gate 4, first half: one step per claim that has no judgement yet, or whose PASS no
    longer matches the runs' predictions."""
    if inputs.plan is None:
        return []
    items: list[Item] = []
    for pr in inputs.preregs:
        j = inputs.judgements.get(pr.prereg_id)
        if j is None:
            items.append(_judge_item(inputs, pr, stale=False))
        elif j.verdict == "PASS" and stale_judgement(inputs, j):
            items.append(_judge_item(inputs, pr, stale=True))
    return items
