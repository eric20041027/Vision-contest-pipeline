"""The judge step of `mlverify next` (gate 4, first half): each claim's runs measured on the
predictions they hold now, then the judgement. A claim whose measured predictions were replaced
after it was written goes to ``rules_replaced`` instead: `eval judge` records INVALID for it,
and judging a PASS again would turn it into one.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from collections.abc import Mapping

from mlverify.gates.claims import held_sha, judge_command, judgement_freshness, replaced_cells
from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import Held, Item
from mlverify.gates.rules_eval import (
    ingest_command,
    measure_or_ingest,
    params_suffix,
    quote,
    with_plugins,
)
from mlverify.gates.rules_replaced import replaced_step
from mlverify.measure.judge import _latest
from mlverify.measure.schema import PreRegistration, RunCard


def _fresh(
    inputs: GateInputs, cards: Mapping[str, RunCard], run: str, subset: str, pr: PreRegistration
) -> bool:
    """Whether ``eval judge`` has a usable reading of ``run`` here: its newest one for the
    claim's metric and params (``mlverify.measure.judge._latest``), taken on the predictions the
    card holds now (judge refuses any other, ``_assert_reading_matches_card``). A run with no
    card on this plan cannot be checked; any reading counts."""
    pk = inputs.prereg_params[pr.prereg_id]
    r = _latest(inputs.readings.rows, run, subset, pr.metric, pk)
    if r is None:
        return False
    card = cards.get(run)
    if card is None:
        return True
    return held_sha(card, subset) == r.prediction_sha


def _judge_item(inputs: GateInputs, pr: PreRegistration, *, stale: bool) -> Item:
    """The claim's next step: both runs measured on every claimed subset -- the baseline first,
    since ``eval judge`` without its readings appends a permanent FAIL (``missing_readings``)
    -- then the judgement. ``stale``: the claim's PASS cites readings of predictions the cards
    no longer hold, and no recorded replacement stands in the way of judging it again."""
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
        command = f"mlverify eval measure --run {quote(run)} --metrics {quote(pr.metric)}"
        measure = Item(
            "judge",
            pr.prereg_id,
            with_plugins(command + params_suffix(pr.params), inputs),
            why + ".",
            judge_command(inputs, pr) if stale else None,
        )
        return measure_or_ingest(inputs, cards.get(run), measure)
    why = "The candidate has a reading on every claimed subset."
    if stale:
        why = f"{lead}Judge it again on the new readings."
    return Item("judge", pr.prereg_id, judge_command(inputs, pr), why)


def judge_steps(inputs: GateInputs) -> tuple[list[Item], list[Held]]:
    """Gate 4, first half: one step per claim of plan P that has no judgement yet, or whose
    PASS no longer matches the runs' predictions (``judgement_freshness`` says ``stale``) --
    and the claims held for a person, because the only steps there are cost another claim its
    standing or a PASS its verdict (``rules_replaced.replaced_step``)."""
    items: list[Item] = []
    held: list[Held] = []
    if inputs.plan is None:
        return items, held
    for pr in inputs.preregs:
        j = inputs.judgements.get(pr.prereg_id)
        stale = j is not None and j.verdict == "PASS" and judgement_freshness(inputs, j) == "stale"
        if j is not None and not stale:
            continue
        cells = replaced_cells(inputs, pr)
        step = (
            replaced_step(inputs, pr, cells, j) if cells else _judge_item(inputs, pr, stale=stale)
        )
        if isinstance(step, Held):
            held.append(step)
        else:
            items.append(step)
    return items, held


def judge_items(inputs: GateInputs) -> list[Item]:
    """The steps of ``judge_steps``."""
    return judge_steps(inputs)[0]


def held_claims(inputs: GateInputs) -> list[Held]:
    """The claims ``judge_steps`` holds for a person."""
    return judge_steps(inputs)[1]
