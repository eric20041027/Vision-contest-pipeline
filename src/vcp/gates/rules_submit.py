"""The rules of `vcp next` for the submission side: stage (gate 4) and upload (gate 5), plus the
checks the later gates share (``rules_final``).

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from vcp.core.time import parse_stamp
from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item, TestSide
from vcp.gates.rules_eval import eval_subsets, quote
from vcp.gates.rules_judge import stale_judgement
from vcp.measure.schema import Judgement, PreRegistration
from vcp.submit.ledger import SubmissionLedger
from vcp.submit.schema import PlatformProfile


def past_deadline(inputs: GateInputs, profile: PlatformProfile) -> bool:
    """Whether ``stage`` and ``upload`` would refuse with ``past_deadline:`` now (mirrors
    ``vcp.submit.guards.assert_before_deadline``, which reads the clock itself)."""
    deadline = profile.deadline
    return deadline is not None and parse_stamp(inputs.now) >= parse_stamp(deadline)


def refused_while_locked(ledger: SubmissionLedger, submission_id: str | None) -> bool:
    """Whether a locked ledger refuses this write (mirrors ``vcp.submit.guards.assert_unlocked``:
    after ``final``, re-sending a chosen submission is let through)."""
    if ledger.lock_state() is None:
        return False
    final = ledger.latest_final()
    chosen = final.chosen if final is not None and final.chosen else []
    return submission_id is None or submission_id not in chosen


def ready(inputs: GateInputs) -> TestSide | None:
    """The test side, when it has a readable ledger; None otherwise."""
    test = inputs.test
    if test is None or test.ledger is None:
        return None
    return test


def _passed(inputs: GateInputs) -> list[PreRegistration]:
    return [
        pr
        for pr in inputs.preregs
        if (j := inputs.judgements.get(pr.prereg_id)) is not None and j.verdict == "PASS"
    ]


def admitting(inputs: GateInputs, run: str) -> list[Judgement] | None:
    """The PASS judgements ``submit stage`` would admit ``run`` on, or None when it would refuse
    (mirrors ``vcp.submit.gate.admit``, which loads the claims and the fuse record itself): the
    newest PASS naming the run; for a fusion, one PASS per member whose claim's component is
    that member (``member_not_admitted`` otherwise)."""
    passing = [
        j for j in inputs.judgements.values() if j.candidate_run == run and j.verdict == "PASS"
    ]
    if not passing:
        return None
    if run not in inputs.fuse_records:
        return [passing[-1]]
    record = inputs.fuse_records[run]
    if record is None:
        return None  # stage's load_record fails on it
    components = {pr.prereg_id: pr.component for pr in inputs.preregs}
    used: list[Judgement] = []
    for member in record.members:
        match = [j for j in passing if components.get(j.prereg_id) == member.run]
        if not match:
            return None
        used.append(match[-1])
    return used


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
    if refused_while_locked(test.ledger, None) or past_deadline(inputs, test.profile):
        return []  # `submit stage` refuses with locked: / past_deadline:
    staged = {r.eval_run for r in test.ledger.of("staged")}
    items: list[Item] = []
    seen: set[str] = set()
    for pr in passed:
        run = pr.candidate_run
        used = admitting(inputs, run)
        if run in staged or run in seen or used is None:
            continue
        if any(stale_judgement(inputs, j) for j in used):
            continue  # `submit stage` refuses with stale_judgement:; the judge step re-judges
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


def upload_items(inputs: GateInputs) -> list[Item]:
    """Gate 5: verify each staged submission, then send it."""
    test = ready(inputs)
    if test is None or test.ledger is None or past_deadline(inputs, test.profile):
        return []
    items: list[Item] = []
    for sid in test.ledger.ids():
        if test.ledger.uploads(sid) or refused_while_locked(test.ledger, sid):
            continue
        name, sub = quote(test.name), quote(sid)
        if test.profile.platform == "kaggle":
            then = f"vcp submit upload --dataset {name} --id {sub}"
        else:
            then = f'vcp submit record --dataset {name} --id {sub} --at "<YYYY-MM-DD HH:MM>"'
        items.append(
            Item(
                "upload",
                sid,
                f"vcp submit verify --dataset {name} --id {sub}",
                "Staged but not sent yet; check the files first, then send.",
                then,
            )
        )
    return items
