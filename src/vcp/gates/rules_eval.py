"""The rules of `vcp next` for the evaluation side: the data, baseline, claim and judge steps.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping

from vcp.data.split import SplitPlan
from vcp.fuse.ablate import variant_id
from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item
from vcp.measure.anchors import anchor_key
from vcp.measure.metrics import params_key
from vcp.measure.prereg import measured_subsets
from vcp.measure.runs import FUSE_FRAMEWORK
from vcp.measure.schema import PreRegistration, Reading, RunCard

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
        items.append(
            Item(
                "audit",
                name,
                f"vcp data audit --name {name}",
                "Look for near-duplicates and overlap with the test set before writing the split.",
            )
        )
    split = f"vcp data split --name {name} --plan-id <plan-id>"
    if inputs.has_audit_groups:
        split += " --group-from-audit"
    items.append(
        Item("split", name, split, "A split plan is written once and can never be changed.")
    )
    return items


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
        f"vcp eval ingest --run {quote(run)} --dataset {quote(inputs.dataset)} "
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


def _anchor_item(inputs: GateInputs, readings: list[Reading]) -> Item | None:
    """The anchor step, unless some reading is already anchored."""
    plan = inputs.plan
    assert plan is not None
    for r in readings:
        if anchor_key(plan.plan_id, r.subset, r.metric, params_key(r.params)) in inputs.anchors:
            return None
    first = readings[0]
    command = (
        f"vcp eval anchor --run {quote(first.run_id)} --subset {quote(first.subset)} "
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
        run = inputs.runs[0].run_id
        return [
            Item(
                "baseline",
                run,
                with_plugins(f"vcp eval measure --run {quote(run)}", inputs),
                "The first run that gets measured becomes the baseline every claim is compared to.",
            )
        ]
    evals = ", ".join(eval_subsets(plan, "eval"))
    return [
        Item(
            "baseline",
            inputs.dataset,
            ingest_command(inputs, "<run>"),
            f"There is no run yet; ingest one per eval subset ({evals}), "
            "or wrap the training in vcp train run.",
        )
    ]


def preregister_command(inputs: GateInputs, baseline: str, metric: str, candidate: str) -> str:
    """The claim-registering command, naming the baseline, metric and eval subsets."""
    plan = inputs.plan
    assert plan is not None
    command = (
        f"vcp eval preregister --dataset {quote(inputs.dataset)} --id <claim-id> "
        '--claim "<what the candidate improves>" --component "<what changed>" '
        f"--class <model|tuning> --baseline-run {quote(baseline)} "
        f"--candidate-run {quote(candidate)} --metric {quote(metric)} "
        f"--subsets {','.join(quote(e) for e in eval_subsets(plan, 'eval'))}"
    )
    return with_plugins(command, inputs)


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
    bases = ",".join(quote(e) for e in eval_subsets(plan, "eval"))
    command = (
        f"vcp fuse ablate --dataset {quote(inputs.dataset)} --recipe {recipe} --preregister "
        f"--metric {quote(metric)} --bases {bases}"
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
        if card.source.framework == FUSE_FRAMEWORK:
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


def _unmeasured(inputs: GateInputs, pr: PreRegistration, run: str) -> list[str]:
    """The claimed subsets on which ``run`` has no reading for the claim's metric and params
    (``measured_subsets`` asks it of the candidate; asked here of either side)."""
    side = pr.model_copy(update={"candidate_run": run})
    done = measured_subsets(inputs.readings, side, inputs.prereg_params[pr.prereg_id])
    return [s for s in pr.subsets if s not in done]


def _judge_item(inputs: GateInputs, pr: PreRegistration) -> Item:
    """The claim's next step: both runs measured on every claimed subset -- the baseline first,
    since ``eval judge`` without its readings appends a permanent FAIL (``missing_readings``)
    -- then the judgement."""
    candidate = pr.candidate_run
    known = {c.run_id for c in inputs.runs} | {r.run_id for r in inputs.readings.rows}
    if candidate not in known:
        return Item(
            "judge",
            pr.prereg_id,
            ingest_command(inputs, candidate),
            f"The claim's run ({candidate}) has no run card on this plan and no readings yet.",
        )
    for run, role in ((pr.baseline_run, "baseline"), (candidate, "candidate")):
        missing = _unmeasured(inputs, pr, run)
        if not missing:
            continue
        why = f"Measure the {role} on the claimed subsets still missing: {', '.join(missing)}"
        if role == "baseline":
            why += "; judging without them appends a permanent FAIL (missing_readings)"
        return Item(
            "judge",
            pr.prereg_id,
            with_plugins(
                f"vcp eval measure --run {quote(run)} --metrics {quote(pr.metric)}", inputs
            ),
            why + ".",
        )
    return Item(
        "judge",
        pr.prereg_id,
        with_plugins(
            f"vcp eval judge --dataset {quote(inputs.dataset)} --prereg {quote(pr.prereg_id)}",
            inputs,
        ),
        "The candidate has a reading on every claimed subset.",
    )


def judge_items(inputs: GateInputs) -> list[Item]:
    """Gate 4, first half: one step per claim that has no judgement yet."""
    if inputs.plan is None:
        return []
    return [
        _judge_item(inputs, pr) for pr in inputs.preregs if pr.prereg_id not in inputs.judgements
    ]
