"""Assemble the seven gates of `mlverify next` from the rule outputs. Pure: reads a GateInputs
only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import GATE_NAMES, Held, Item
from mlverify.gates.rules_eval import baseline_items, baseline_of, claim_items, data_items
from mlverify.gates.rules_final import backup_items, final_items, rankable
from mlverify.gates.rules_judge import judge_steps
from mlverify.gates.rules_submit import any_admissible, stage_items, upload_items

GateStateName = Literal["ok", "pending", "not_yet"]
ALSO_LIMIT = 5


@dataclass(frozen=True)
class GateState:
    gate: int
    name: str
    state: GateStateName


@dataclass(frozen=True)
class Report:
    dataset: str
    plan: str | None
    test: str | None
    gates: tuple[GateState, ...]  # always seven, gate 1 first
    items: tuple[Item, ...]  # every pending item, in gate order
    held: tuple[Held, ...]  # claims with no command that is safe to suggest; a person decides
    unreadable_runs: int
    unreadable_profiles: int

    @property
    def next(self) -> Item | None:
        return self.items[0] if self.items else None

    @property
    def also(self) -> tuple[Item, ...]:
        return self.items[1 : 1 + ALSO_LIMIT]


def _prerequisites(inputs: GateInputs) -> dict[int, bool]:
    """What makes a gate with no items `ok` rather than `not_yet`. For admission that is a
    candidate `submit stage` would admit (``any_admissible``), not merely a claim: with every
    claim judged FAIL or INVALID, or the only PASS stale or short of a fused run's other
    members, nothing is left to do there and nothing was admitted either."""
    ledger = inputs.test.ledger if inputs.test is not None else None
    return {
        1: True,
        2: inputs.plan is not None,
        3: baseline_of(inputs) is not None,
        4: any_admissible(inputs),
        5: ledger is not None and bool(ledger.ids()),
        # an upload final can rank (not a probe, not errored), or a final already made
        6: ledger is not None and (ledger.latest_final() is not None or bool(rankable(ledger))),
        7: ledger is not None and ledger.latest_final() is not None,
    }


def build_report(inputs: GateInputs) -> Report:
    judging, held = judge_steps(inputs)
    items = tuple(
        [
            *data_items(inputs),
            *baseline_items(inputs),
            *claim_items(inputs),
            *judging,
            *stage_items(inputs),
            *upload_items(inputs),
            *final_items(inputs),
            *backup_items(inputs),
        ]
    )
    pending = {item.gate for item in items}
    ready = _prerequisites(inputs)
    gates = tuple(
        GateState(
            gate,
            name,
            "pending" if gate in pending else ("ok" if ready[gate] else "not_yet"),
        )
        for gate, name in GATE_NAMES.items()
    )
    return Report(
        dataset=inputs.dataset,
        plan=inputs.plan.plan_id if inputs.plan is not None else None,
        test=inputs.test.name if inputs.test is not None else None,
        gates=gates,
        items=items,
        held=tuple(held),
        unreadable_runs=inputs.unreadable_runs,
        unreadable_profiles=inputs.unreadable_profiles,
    )
