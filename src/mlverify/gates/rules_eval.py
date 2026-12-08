"""The rules of `mlverify next` for the evaluation side: the data, baseline and claim steps, and the
command builders every later gate shares (quoting, ``--plugin``, ``--params``, ingest-before-
measure).

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping

from mlverify.core.errors import MLverifyError
from mlverify.data.split import SplitPlan
from mlverify.fuse.ablate import variant_id
from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import Item
from mlverify.measure.anchors import anchor_key
from mlverify.measure.measure import default_subsets
from mlverify.measure.metrics import params_key
from mlverify.measure.runs import is_fused
from mlverify.measure.schema import Reading, RunCard

PLACEHOLDER_CANDIDATE = "<candidate-run>"
_PLACEHOLDER = re.compile(r"<[A-Za-z0-9_|./-]+>")


def quote(value: str) -> str:
    """A value taken from a record, safe to paste into a shell; <placeholders> stay as they are."""
    if _PLACEHOLDER.fullmatch(value):
        return value
    return shlex.quote(value)


def eval_subsets(plan: SplitPlan, role: str) -> list[str]:
    """Names of the subsets with this role, in plan order."""
    return [s.name for s in plan.subsets if s.role == role]


def with_plugins(command: str, inputs: GateInputs) -> str:
    """The command with one ``--plugin X`` appended per plugin."""
    return command + "".join(f" --plugin {p}" for p in inputs.plugins)


def _eval_readings(inputs: GateInputs) -> list[Reading]:
    """This dataset's readings on plan P taken on an eval subset, in ledger order."""
    if inputs.plan is None:
        return []
    subsets = set(eval_subsets(inputs.plan, "eval"))
    return [
        r for r in inputs.readings.rows if r.plan_id == inputs.plan.plan_id and r.subset in subsets
    ]


def baseline_of(inputs: GateInputs) -> tuple[str, str] | None:
    """(baseline run B, its metric M); None before any reading.

    With an anchor on plan P: the first such anchor's run and its reading's metric. Otherwise the
    earliest eval-subset reading on P.
    """
    if inputs.plan is None:
        return None
    prefix = f"{inputs.plan.plan_id}/"
    for key, anchor in inputs.anchors.items():
        if not key.startswith(prefix):
            continue
        reading = inputs.readings.by_id.get(anchor.reading_id)
        metric = reading.metric if reading is not None else key.split("/")[2]
        return anchor.run_id, metric
    readings = _eval_readings(inputs)
    if readings:
        return readings[0].run_id, readings[0].metric
    return None


def data_items(inputs: GateInputs) -> list[Item]:
    """Gate 1: audit the data, then write the split plan."""
    if inputs.plan is not None:
        return []
    name = inputs.dataset
    items: list[Item] = []
    if not inputs.has_audit:
        against = quote(inputs.test.name) if inputs.test is not None else "<test-dataset>"
        items.append(
            Item(
                "audit",
                name,
                f"mlverify data audit --name {quote(name)} --against {against}",
                "Look for near-duplicates and overlap with the test set before writing the split.",
            )
        )
    items.append(
        Item(
            "split",
            name,
            split_command(inputs, "<plan-id>"),
            "A split plan is written once and can never be changed.",
        )
    )
    return items


def split_command(inputs: GateInputs, plan_id: str) -> str:
    """``data split`` of a new plan, grouping by the audit's duplicate groups when it found any.
    The default subsets include a sealed holdout."""
    command = f"mlverify data split --name {quote(inputs.dataset)} --plan-id {quote(plan_id)}"
    if inputs.has_audit_groups:
        command += " --group-from-audit"
    return command


def ingest_command(
    inputs: GateInputs, run: str, subset: str | None = None, *, existing: bool = False
) -> str:
    """``eval ingest`` of one subset (default: the plan's first eval subset). A new run names
    the subsets it trained on; an existing one does not -- ``ingest`` refuses a ``--trained-on``
    that differs from the card's, and keeps the card's when it is left out."""
    plan = inputs.plan
    assert plan is not None
    evals = eval_subsets(plan, "eval")
    first = subset or (evals[0] if evals else "<eval-subset>")
    command = (
        f"mlverify eval ingest --run {quote(run)} --dataset {quote(inputs.dataset)} "
        f"--plan {quote(plan.plan_id)} --subset {quote(first)} --format <format> "
        "--src <predictions>"
    )
    if not existing:
        trained = ",".join(quote(t) for t in eval_subsets(plan, "train")) or "<train-subsets>"
        command += f" --trained-on {trained}"
    return with_plugins(command, inputs)


def params_suffix(params: Mapping[str, str]) -> str:
    """`` --params k=v`` per metric param, in key order (the form measure / anchor take)."""
    return "".join(f" --params {quote(f'{k}={params[k]}')}" for k in sorted(params))


def _measured_by_default(plan: SplitPlan, card: RunCard) -> list[str]:
    """The subsets ``eval measure --run R`` reads when none is named: the clean eval subsets
    of ``mlverify.measure.measure.default_subsets`` (receipts aside: they need the disk)."""
    try:
        return default_subsets(plan, card, unseal=False)
    except MLverifyError:  # trained_on names a subset the plan lacks; measure fails on it as well
        return [s for s in eval_subsets(plan, "eval") if s not in card.trained_on]


def predictions_command(inputs: GateInputs, card: RunCard, subset: str) -> tuple[str, str]:
    """(command, note): what writes ``card``'s predictions on ``subset``. ``eval ingest`` into
    the existing run; for a fused run (``eval ingest`` refuses one with ``fusion_run:``) ``fuse
    build``, once every member has ``subset`` -- ``mlverify.fuse.build.resolve_subsets`` refuses
    otherwise, so the first member in recipe order without it is ingested first (a member with
    no card on P is a new run; a fused member is followed down to its own members). ``note`` is
    empty, or a sentence (with a leading space) naming that member and the build after it."""
    return _predictions(inputs, card, subset, frozenset())


def _member_note(member: str, run: str, lacks: str) -> str:
    return (
        f" Member {member} of {run} has {lacks}; add them there first, fuse build of {run} "
        "comes after."
    )


def _predictions(
    inputs: GateInputs, card: RunCard, subset: str, seen: frozenset[str]
) -> tuple[str, str]:
    if not is_fused(card):
        return ingest_command(inputs, card.run_id, subset, existing=True), ""
    record = inputs.fuse_records.get(card.run_id)
    if record is not None and card.run_id not in seen:
        cards = {c.run_id: c for c in inputs.runs}
        for m in record.members:
            member = cards.get(m.run)
            if member is None:  # `fuse build` fails to load it (check_members)
                lacks = f"no run card on this plan and so no predictions on {subset}"
                note = _member_note(m.run, card.run_id, lacks)
                return ingest_command(inputs, m.run, subset), note
            if subset not in member.predictions:
                command, deeper = _predictions(inputs, member, subset, seen | {card.run_id})
                lacks = f"no predictions on {subset} either"
                return command, deeper + _member_note(m.run, card.run_id, lacks)
    return fuse_build_command(inputs, card, subset), ""


def fuse_build_command(inputs: GateInputs, card: RunCard, subset: str) -> str:
    """``fuse build`` of one subset of the fused run ``card``, its recipe named from fuse.json
    (a placeholder when that is missing or does not load)."""
    record = inputs.fuse_records.get(card.run_id)
    recipe = quote(record.recipe_id) if record is not None else "<recipe-id>"
    command = (
        f"mlverify fuse build --dataset {quote(inputs.dataset)} --recipe {recipe} "
        f"--run {quote(card.run_id)} --subsets {quote(subset)}"
    )
    return with_plugins(command, inputs)


def measure_or_ingest(
    inputs: GateInputs,
    card: RunCard | None,
    item: Item,
) -> Item:
    """``item`` (an ``eval measure`` of ``card``'s run), unless the run has no predictions on a
    subset that measure reads -- ``measure`` refuses then, so the predictions come first."""
    plan = inputs.plan
    if card is None or plan is None:
        return item
    lacking = [s for s in _measured_by_default(plan, card) if s not in card.predictions]
    if not lacking:
        return item
    command, note = predictions_command(inputs, card, lacking[0])
    return Item(
        item.step,
        item.subject,
        command,
        f"{card.run_id} has no predictions on {', '.join(lacking)}, which eval measure reads; "
        f"add them first.{note}",
    )


def _anchor_item(inputs: GateInputs, readings: list[Reading]) -> Item | None:
    """The anchor step, unless some reading is already anchored."""
    plan = inputs.plan
    assert plan is not None
    for r in readings:
        if anchor_key(plan.plan_id, r.subset, r.metric, params_key(r.params)) in inputs.anchors:
            return None
    first = readings[0]
    command = (
        f"mlverify eval anchor --run {quote(first.run_id)} --subset {quote(first.subset)} "
        f"--metric {quote(first.metric)}"
    )
    command += params_suffix(first.params)
    return Item(
        "baseline",
        first.run_id,
        with_plugins(command, inputs),
        "Freeze the baseline's reading as the guardrail every later run must reproduce.",
    )


def baseline_items(inputs: GateInputs) -> list[Item]:
    """Gate 2: measure the first run, then anchor its reading."""
    plan = inputs.plan
    if plan is None:
        return []
    readings = _eval_readings(inputs)
    if readings:
        item = _anchor_item(inputs, readings)
        return [item] if item is not None else []
    if inputs.runs:
        card = inputs.runs[0]
        measure = Item(
            "baseline",
            card.run_id,
            with_plugins(f"mlverify eval measure --run {quote(card.run_id)}", inputs),
            "The first run that gets measured becomes the baseline every claim is compared to.",
        )
        return [measure_or_ingest(inputs, card, measure)]
    evals = ", ".join(eval_subsets(plan, "eval"))
    return [
        Item(
            "baseline",
            inputs.dataset,
            ingest_command(inputs, "<run>"),
            f"There is no run yet; ingest one per eval subset ({evals}), "
            "or wrap the training in mlverify train run.",
        )
    ]


def preregister_command(inputs: GateInputs, baseline: str, metric: str, candidate: str) -> str:
    """The claim-registering command, naming the baseline, metric and eval subsets."""
    plan = inputs.plan
    assert plan is not None
    evals = eval_subsets(plan, "eval")
    command = (
        f"mlverify eval preregister --dataset {quote(inputs.dataset)} --id <claim-id> "
        '--claim "<what the candidate improves>" --component "<what changed>" '
        f"--class <model|tuning> --baseline-run {quote(baseline)} "
        f"--candidate-run {quote(candidate)} --metric {quote(metric)} "
        f"--subsets {','.join(quote(e) for e in evals)}{_min_bases(evals)}"
    )
    return with_plugins(command, inputs)


def _min_bases(evals: list[str]) -> str:
    """`` --min-bases 1`` for a plan with a single eval subset: the default of 2 asks for more
    bases than the claim names, which ``eval preregister`` and ``fuse ablate`` refuse."""
    return " --min-bases 1" if len(evals) == 1 else ""


def _variant_recipes(inputs: GateInputs) -> set[str]:
    """The recipe ids ``fuse ablate`` gives the variants of the fused runs here (the recipe
    without one member): those are baselines-to-be, never candidates."""
    return {
        variant_id(rec.recipe_id, m.run)
        for rec in inputs.fuse_records.values()
        if rec is not None
        for m in rec.members
    }


def _ablate_item(inputs: GateInputs, card: RunCard, metric: str) -> Item | None:
    """A fused run is admitted member by member: ``fuse ablate --preregister`` writes one claim
    per member (the recipe with it against the recipe without it). None for a variant, and for
    a one-member recipe (``ablate`` refuses it with ``single_member``)."""
    plan = inputs.plan
    assert plan is not None
    rec = inputs.fuse_records.get(card.run_id)
    if rec is not None and (rec.recipe_id in _variant_recipes(inputs) or len(rec.members) < 2):
        return None
    recipe = quote(rec.recipe_id) if rec is not None else "<recipe-id>"
    evals = eval_subsets(plan, "eval")
    command = (
        f"mlverify fuse ablate --dataset {quote(inputs.dataset)} --recipe {recipe} --preregister "
        f"--metric {quote(metric)} --bases {','.join(quote(e) for e in evals)}{_min_bases(evals)}"
    )
    return Item(
        "claim",
        card.run_id,
        with_plugins(command, inputs),
        "A fused run is admitted member by member: ablate writes one claim per member (the "
        "recipe with it against the recipe without it) before the full recipe is measured.",
    )


def claim_items(inputs: GateInputs) -> list[Item]:
    """Gate 3: write the claim before the candidate is measured. A run some claim already
    names (as candidate or baseline) needs none; a fused run gets its claims from ablate."""
    base = baseline_of(inputs)
    if base is None:
        return []
    baseline, metric = base
    measured = {r.run_id for r in inputs.readings.rows}
    named = {pr.candidate_run for pr in inputs.preregs} | {pr.baseline_run for pr in inputs.preregs}
    items: list[Item] = []
    for card in inputs.runs:
        if card.run_id in measured or card.run_id in named:
            continue
        if is_fused(card):
            item = _ablate_item(inputs, card, metric)
            if item is not None:
                items.append(item)
            continue
        items.append(
            Item(
                "claim",
                card.run_id,
                preregister_command(inputs, baseline, metric, card.run_id),
                "Write the claim before measuring this run; a claim written after the reading "
                "is refused.",
            )
        )
    if items:
        return items
    settled = all(pr.prereg_id in inputs.judgements for pr in inputs.preregs)
    passed = any(j.verdict == "PASS" for j in inputs.judgements.values())
    if inputs.preregs and not (settled and not passed):
        return []
    return [
        Item(
            "claim",
            inputs.dataset,
            preregister_command(inputs, baseline, metric, PLACEHOLDER_CANDIDATE),
            "Write the next claim first, then train or measure the candidate.",
        )
    ]
