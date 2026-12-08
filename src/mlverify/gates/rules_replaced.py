"""The step of `mlverify next` for a claim whose measured predictions were replaced after it was
written. `eval judge` records INVALID ``prediction_replaced`` for such a claim, a reading of the
new file cannot be taken back, and predictions that were measured cannot be claimed again -- so
the step is never a measure, and never a judgement that could still be avoided: the file is put
back, or, when no command is safe to suggest, the claim is held for a person.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from dataclasses import replace

from mlverify.gates.claims import (
    Cell,
    claim_measured,
    held_sha,
    judge_command,
    judgement_freshness,
    replaced_cells,
)
from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import Held, Item
from mlverify.gates.rules_eval import fuse_build_command, ingest_command
from mlverify.measure.judge import PREDICTION_REPLACED
from mlverify.measure.runs import is_fused
from mlverify.measure.schema import Judgement, PreRegistration, RunCard

SHA_SHOWN = 12
NEW_CLAIM = (
    "The new predictions need a new run id and a new claim, on subsets where they were never "
    "measured."
)


def _card(inputs: GateInputs, run: str) -> RunCard:
    return next(c for c in inputs.runs if c.run_id == run)


def _judged_on(inputs: GateInputs, j: Judgement) -> list[tuple[str, str, str]]:
    """(run, subset, sha256) of each reading ``j`` cites whose run holds other predictions (or
    none) for that subset now: the files that, put back, make the judgement fresh again."""
    cards = {c.run_id: c for c in inputs.runs}
    out: list[tuple[str, str, str]] = []
    for rid in j.reading_ids:
        r = inputs.readings.by_id.get(rid)
        card = cards.get(r.run_id) if r is not None else None
        if r is None or card is None or card.plan_id != r.plan_id:
            continue
        if held_sha(card, r.subset) != r.prediction_sha:
            out.append((r.run_id, r.subset, r.prediction_sha))
    return out


def _only_file(inputs: GateInputs, pr: PreRegistration, cell: Cell) -> str | None:
    """The one file that, put back, leaves ``cell`` with nothing replaced -- or None when no
    file does: more than one measured file was replaced, or the file the card holds now was
    measured too (putting another back replaces that one)."""
    run, subset, gone = cell
    measured = claim_measured(inputs, pr, run, subset)
    if len(gone) != 1 or held_sha(_card(inputs, run), subset) in measured:
        return None
    return gone[0]


def _built_from_current(inputs: GateInputs, run: str, subset: str) -> bool:
    """Whether the fused ``run``'s file for ``subset`` was built from the files its members hold
    now (fuse.json records the last build): `fuse build --replace` then writes the same file
    again and changes nothing. False when the record or a member's file is not there to
    compare."""
    record = inputs.fuse_records.get(run)
    built = record.subsets.get(subset) if record is not None else None
    if record is None or built is None:
        return False
    cards = {c.run_id: c for c in inputs.runs}
    return all(
        m.run in cards and held_sha(cards[m.run], subset) == built.member_sha256.get(m.run)
        for m in record.members
    )


def _put_back(inputs: GateInputs, run: str, subset: str) -> tuple[str, str | None, str]:
    """(command, then, note): what writes a file of ``run`` again. ``eval ingest --replace`` of
    the subset. A fused run (``eval ingest`` refuses one) is built again -- which gives another
    file only once a member's file differs from the last build's, so while none does, the
    member's file comes first: `next` cannot name it (fuse.json keeps the last build only)."""
    card = _card(inputs, run)
    if not is_fused(card):
        return ingest_command(inputs, run, subset, existing=True) + " --replace", None, ""
    build = fuse_build_command(inputs, card, subset) + " --replace"
    if not _built_from_current(inputs, run, subset):
        note = (
            f" {run} is a fused run: fuse build writes that file again once its members hold "
            "the predictions they held then."
        )
        return build, None, note
    member = ingest_command(inputs, "<member-run>", subset, existing=True) + " --replace"
    note = (
        f" {run} is a fused run built from the files its members hold now, so building it "
        "again changes nothing: put back the member file that was replaced first (a fused "
        "member is built again the same way, not ingested)."
    )
    return member, build, note


def _after_put_back(inputs: GateInputs, run: str, subset: str, sha: str) -> GateInputs:
    """``inputs`` as they would read once ``run`` holds ``sha`` for ``subset`` again: the card,
    and the replace event the put-back writes (the file it takes away is the current one)."""
    card = _card(inputs, run)
    entry = card.predictions.get(subset)
    if entry is None:
        return inputs  # an ingest into a subset without predictions replaces nothing
    predictions = {**card.predictions, subset: entry.model_copy(update={"sha256": sha})}
    after = card.model_copy(update={"predictions": predictions})
    events = (*(inputs.replacements.get(run) or ()), (subset, inputs.now, entry.sha256))
    return replace(
        inputs,
        runs=tuple(after if c.run_id == run else c for c in inputs.runs),
        replacements={**inputs.replacements, run: events},
    )


def _standing(inputs: GateInputs, pr: PreRegistration) -> int:
    """How a claim stands, as a rank a put-back made for another claim must not lower: 2 -- a
    fresh PASS, or not judged yet with nothing replaced; 1 -- not judged yet, with a replaced
    file that can still be put back; 0 -- the rest (FAIL, INVALID, a PASS that is not fresh, a
    claim with only INVALID left)."""
    j = inputs.judgements.get(pr.prereg_id)
    if j is not None:
        return 2 if j.verdict == "PASS" and judgement_freshness(inputs, j) == "fresh" else 0
    cells = replaced_cells(inputs, pr)
    if not cells:
        return 2
    return 1 if all(_only_file(inputs, pr, cell) is not None for cell in cells) else 0


def _cost(inputs: GateInputs, pr: PreRegistration, run: str, subset: str, sha: str) -> str:
    """What putting ``sha`` back would cost another claim, as a clause for a ``Held``; empty
    when nothing. Claims share runs (every claim names the baseline) but not the moment they
    were written: the file one claim was judged on can be a file a later claim never saw, and
    putting it back replaces the one that claim measured -- its PASS goes stale, or INVALID
    becomes its only verdict.

    A fused run built from its members' current files comes back through a member's file
    (``_member_cost``)."""
    others = [o for o in inputs.preregs if o.prereg_id != pr.prereg_id]
    hurt = _lowered(inputs, _after_put_back(inputs, run, subset, sha), others)
    if hurt:
        return f"Putting it back would cost another claim its standing ({', '.join(hurt)})"
    at_risk = _member_cost(inputs, others, run, subset)
    if at_risk:
        return (
            f"It comes back through the file of a member of {run}, and putting that back could "
            f"cost another claim its standing ({', '.join(at_risk)})"
        )
    return ""


def _lowered(inputs: GateInputs, after: GateInputs, claims: list[PreRegistration]) -> list[str]:
    """The claims whose standing is lower in ``after`` than in ``inputs``."""
    return sorted(o.prereg_id for o in claims if _standing(after, o) < _standing(inputs, o))


def _member_cost(
    inputs: GateInputs, others: list[PreRegistration], run: str, subset: str
) -> list[str]:
    """The claims a put-back of a member's file could cost, for a fused ``run`` built from the
    files its members hold now. `next` cannot name the member, but it can rule members out: one
    whose history holds no replacement of ``subset`` is not the file to put back. For a member
    some claim names, the put-back is tried on its last replaced file; a member whose history
    does not load puts every standing claim that names it at risk. Members no claim names have
    nothing to lose."""
    record = inputs.fuse_records.get(run)
    if record is None or not _built_from_current(inputs, run, subset):
        return []
    at_risk: set[str] = set()
    for member in (m.run for m in record.members):
        naming = [o for o in others if member in (o.baseline_run, o.candidate_run)]
        if not naming:
            continue
        events = inputs.replacements.get(member)
        if events is None:
            at_risk.update(o.prereg_id for o in naming if _standing(inputs, o) > 0)
            continue
        replaced = [old for event_subset, _, old in events if event_subset == subset]
        if replaced:
            after = _after_put_back(inputs, member, subset, replaced[-1])
            at_risk.update(_lowered(inputs, after, others))
    return sorted(at_risk)


def replaced_step(
    inputs: GateInputs, pr: PreRegistration, cells: list[Cell], judged: Judgement | None
) -> Item | Held:
    """The step of a claim with ``cells`` replaced (``replaced_cells``), judged PASS and stale
    or not judged yet.

    A stale PASS: the judged file put back, which makes it fresh again. A claim not judged
    yet: the measured file put back when one file settles it, else the judgement that closes
    the claim, since INVALID is then the only verdict left. Held instead when the put-back
    would cost another claim its standing (``_cost``: which claim to keep is not `next`'s to
    choose), and for a PASS no file brings back (`next` never turns a PASS into an INVALID)."""
    claim = pr.prereg_id
    named = ", ".join(f"{run}/{subset}" for run, subset, _ in cells)
    invalid = f"eval judge would record INVALID ({PREDICTION_REPLACED}: {named})"
    kept = _judged_on(inputs, judged) if judged is not None else []
    if kept:
        run, subset, sha = kept[0]
        where = f"{run}/{subset}, sha256 {sha[:SHA_SHOWN]}"
        cost = _cost(inputs, pr, run, subset, sha)
        if cost:
            why = (
                f"The PASS of {claim} was judged on a file that was replaced since ({where}), "
                f"so it cannot be staged. {cost}; `next` suggests neither, a person keeps one "
                f"or the other. Judging {claim} again closes it: {invalid}."
            )
            return Held(claim, why)
        command, then, note = _put_back(inputs, run, subset)
        more = f"; {len(kept) - 1} more after it" if len(kept) > 1 else ""
        why = (
            f"The PASS of {claim} was judged on predictions that were replaced since. Do not "
            f"measure or judge it again: {invalid}. Put the judged file back to keep the PASS "
            f"({where}{more}).{note} {NEW_CLAIM}"
        )
        return Item("judge", claim, command, why, then)
    if judged is not None:
        why = (
            f"The PASS of {claim} is stale and no file brings it back, so it cannot be staged; "
            f"`next` does not suggest judging it again: {invalid}."
        )
        return Held(claim, why)
    files = [_only_file(inputs, pr, cell) for cell in cells]
    if all(f is not None for f in files):
        (run, subset, _), sha = cells[0], files[0]
        assert sha is not None
        where = f"{run}/{subset}, sha256 {sha[:SHA_SHOWN]}"
        cost = _cost(inputs, pr, run, subset, sha)
        if cost:
            why = (
                f"A file measured for claim {claim} was replaced afterwards ({where}): "
                f"{invalid}. {cost}; `next` suggests neither, a person decides: put the file "
                f"back at that cost, or judge {claim} to close it."
            )
            return Held(claim, why)
        command, then, note = _put_back(inputs, run, subset)
        more = f"; {len(cells) - 1} more after it" if len(cells) > 1 else ""
        why = (
            f"Predictions measured for claim {claim} were replaced afterwards: {invalid}. Put "
            f"the measured file back before judging ({where}{more}), and do not measure the "
            f"new one.{note} {NEW_CLAIM}"
        )
        return Item("judge", claim, command, why, then)
    why = (
        f"Claim {claim} can only be judged INVALID ({PREDICTION_REPLACED}: {named}): more than "
        "one version of those predictions was measured, so no file can be put back. Judging "
        f"closes the claim. {NEW_CLAIM}"
    )
    return Item("judge", claim, judge_command(inputs, pr), why)
