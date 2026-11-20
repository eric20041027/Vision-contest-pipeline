"""The rules of `vcp next` for the submission side: stage (gate 4), and later the upload, final
and backup gates.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item
from vcp.gates.rules_eval import eval_subsets, quote
from vcp.measure.schema import PreRegistration


def _passed(inputs: GateInputs) -> list[PreRegistration]:
    return [
        pr
        for pr in inputs.preregs
        if (j := inputs.judgements.get(pr.prereg_id)) is not None and j.verdict == "PASS"
    ]


def _init_item(inputs: GateInputs, first: PreRegistration) -> Item | None:
    plan = inputs.plan
    if plan is None:
        return None
    sealed = eval_subsets(plan, "sealed")
    sealed_arg = quote(sealed[0]) if sealed else "<sealed-subset>"
    command = (
        f"vcp submit init --dataset <test-dataset> --eval-dataset {quote(inputs.dataset)} "
        f"--plan {quote(plan.plan_id)} --sealed {sealed_arg} "
        f"--platform <manual|kaggle> --metric {quote(first.metric)}"
    )
    return Item(
        "stage",
        inputs.dataset,
        command,
        "A candidate passed; set up where and how to submit first.",
    )


def stage_items(inputs: GateInputs) -> list[Item]:
    """Gate 4, second half: set up the test side, then stage each passed candidate once."""
    passed = _passed(inputs)
    if not passed:
        return []
    test = inputs.test
    if test is None:
        item = _init_item(inputs, passed[0])
        return [item] if item is not None else []
    if test.adopt_needed or test.ledger is None:
        return [
            Item(
                "stage",
                test.name,
                f"vcp submit ledger adopt --dataset {quote(test.name)}",
                "submit.yaml says ledger: shared, but no checkout has adopted it yet.",
            )
        ]
    staged = {r.eval_run for r in test.ledger.of("staged")}
    items: list[Item] = []
    seen: set[str] = set()
    for pr in passed:
        run = pr.candidate_run
        if run in staged or run in seen:
            continue
        seen.add(run)
        command = (
            f"vcp submit stage --dataset {quote(test.name)} --id <submission-id> "
            f"--eval-run {quote(run)} --test-run <test-run>"
        )
        if test.profile.submission_kind == "kernel":
            command += " --kernel <user/notebook>"
        items.append(
            Item(
                "stage",
                run,
                command,
                f"Claim {pr.prereg_id} passed; stage {run} with the run that predicts the test.",
            )
        )
    return items
