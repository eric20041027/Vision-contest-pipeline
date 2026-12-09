"""The rules of `mlverify next` for the submission side: stage (gate 4) and upload (gate 5), plus
the checks the later gates share (``rules_final``).

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from mlverify.code.schema import CODE_RANK
from mlverify.core.time import parse_stamp
from mlverify.gates.claims import judgement_freshness
from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import Item, TestSide
from mlverify.gates.rules_eval import eval_subsets, quote, split_command
from mlverify.measure.schema import Judgement, PreRegistration
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.schema import PlatformProfile


def past_deadline(inputs: GateInputs, profile: PlatformProfile) -> bool:
    """Whether ``stage`` and ``upload`` would refuse with ``past_deadline:`` now (mirrors
    ``mlverify.submit.guards.assert_before_deadline``, which reads the clock itself)."""
    deadline = profile.deadline
    return deadline is not None and parse_stamp(inputs.now) >= parse_stamp(deadline)


def refused_while_locked(ledger: SubmissionLedger, submission_id: str | None) -> bool:
    """Whether a locked ledger refuses this write (mirrors
    ``mlverify.submit.guards.assert_unlocked``: after ``final``, re-sending a chosen submission is
    let through)."""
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
    (mirrors ``mlverify.submit.gate.admit``, which loads the claims and the fuse record itself): the
    newest PASS naming the run; for a fusion, one PASS per member whose claim's component is
    that member (``member_not_admitted`` otherwise). ``inputs.judgements`` holds only the claims
    of plan P; a run on P is judged on readings of P, so none that ``admit`` uses is missing."""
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


def admissible(inputs: GateInputs, run: str) -> bool:
    """Whether ``submit stage`` would admit ``run`` as a candidate now: the PASS judgements
    ``admit`` asks for, each of them fresh (it refuses a stale one with ``stale_judgement:``
    and fails loading the card of an unchecked one)."""
    used = admitting(inputs, run)
    return used is not None and all(judgement_freshness(inputs, j) == "fresh" for j in used)


def any_admissible(inputs: GateInputs) -> bool:
    """Whether some candidate of plan P is admissible: what makes gate 4 `ok` once nothing is
    left to do there."""
    return any(admissible(inputs, pr.candidate_run) for pr in _passed(inputs))


def _new_plan_item(inputs: GateInputs, why: str) -> Item:
    return Item("stage", inputs.dataset, split_command(inputs, "<new-plan-id>"), why)


def _init_item(inputs: GateInputs, first: PreRegistration) -> Item | None:
    """``submit init`` of a file profile (the default kind, which needs ``--writer``) -- or, on a
    plan without a sealed subset, a new plan first: ``final`` ranks on one, so ``init`` with
    none can never lead anywhere."""
    plan = inputs.plan
    if plan is None:
        return None
    sealed = eval_subsets(plan, "sealed")
    if not sealed:
        return _new_plan_item(
            inputs,
            f"Plan {plan.plan_id} has no sealed subset, and the final pick ranks on one; write "
            "a new plan (the default subsets include a sealed holdout), then submit init on it.",
        )
    command = (
        f"mlverify submit init --dataset <test-dataset> --eval-dataset {quote(inputs.dataset)} "
        f"--plan {quote(plan.plan_id)} --sealed {quote(sealed[0])} "
        f"--platform <manual|kaggle> --metric {quote(first.metric)} --writer <writer>"
    )
    return Item(
        "stage",
        inputs.dataset,
        command,
        "A candidate passed; set up where and how to submit first. The test dataset must be "
        "imported before init, and a kaggle platform also needs --competition.",
    )


def _stage_command(test: TestSide, run: str) -> str:
    """``submit stage`` as the profile's kind takes it: a file is rendered from a test-side run;
    a kernel names its notebook and version, never a test run, and its ``--code`` snapshot once
    ``require_code`` asks for ``snapshot`` or more (``mlverify.submit.stage._code_gate``)."""
    command = (
        f"mlverify submit stage --dataset {quote(test.name)} --id <submission-id> "
        f"--eval-run {quote(run)}"
    )
    profile = test.profile
    if profile.submission_kind == "file":
        return command + " --test-run <test-run>"
    command += " --kernel <user/notebook> --version <version>"
    if CODE_RANK[profile.require_code] >= CODE_RANK["snapshot"]:
        command += " --code <code-snapshot-id>"
    return command


def _to_stage(inputs: GateInputs, test: TestSide) -> list[tuple[PreRegistration, str]]:
    """(claim, candidate run) for each passed candidate ``submit stage`` would admit and that
    has no staged row yet, once per run."""
    ledger = test.ledger
    assert ledger is not None
    staged = {r.eval_run for r in ledger.of("staged")}
    out: list[tuple[PreRegistration, str]] = []
    for pr in _passed(inputs):
        run = pr.candidate_run
        if run in staged or run in {r for _, r in out}:
            continue
        # not admitted, a stale PASS (the judge step says what brings it back, when something
        # does) or an unchecked one
        if not admissible(inputs, run):
            continue
        out.append((pr, run))
    return out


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
                f"mlverify submit ledger adopt --dataset {quote(test.name)}",
                "submit.yaml says ledger: shared, but no checkout has adopted it yet.",
            )
        ]
    if refused_while_locked(test.ledger, None) or past_deadline(inputs, test.profile):
        return []  # `submit stage` refuses with ledger_locked: / past_deadline:
    pending = _to_stage(inputs, test)
    plan = inputs.plan
    sealed = test.profile.sealed_subset
    if pending and plan is not None and sealed not in eval_subsets(plan, "sealed"):
        return [
            _new_plan_item(
                inputs,
                f"submit.yaml ranks the final pick on {sealed}, which is not a sealed subset of "
                f"plan {plan.plan_id}, so stage refuses (sealed_subset:); write a plan with a "
                "sealed holdout and point submit.yaml at it.",
            )
        ]
    return [
        Item(
            "stage",
            run,
            _stage_command(test, run),
            f"Claim {pr.prereg_id} passed; stage {run} with the run that predicts the test.",
        )
        for pr, run in pending
    ]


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
            then = f"mlverify submit upload --dataset {name} --id {sub}"
        else:
            then = f'mlverify submit record --dataset {name} --id {sub} --at "<YYYY-MM-DD HH:MM>"'
        items.append(
            Item(
                "upload",
                sid,
                f"mlverify submit verify --dataset {name} --id {sub}",
                "Staged but not sent yet; check the files first, then send.",
                then,
            )
        )
    return items
