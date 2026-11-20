"""The rules of `vcp next` for the submission side: stage (gate 4), and later the upload, final
and backup gates.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item, TestSide
from vcp.gates.rules_eval import eval_subsets, quote, with_plugins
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


def _ready(inputs: GateInputs) -> TestSide | None:
    """The test side, when it has a readable ledger; None otherwise."""
    test = inputs.test
    if test is None or test.ledger is None:
        return None
    return test


def upload_items(inputs: GateInputs) -> list[Item]:
    """Gate 5: verify each staged submission, then send it."""
    test = _ready(inputs)
    if test is None or test.ledger is None:
        return []
    items: list[Item] = []
    for sid in test.ledger.ids():
        if test.ledger.uploads(sid):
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


def _has_sealed_reading(inputs: GateInputs, test: TestSide, run: str) -> bool:
    profile = test.profile
    return any(
        r.run_id == run
        and r.plan_id == profile.plan_id
        and r.subset == profile.sealed_subset
        and r.metric == profile.metric
        for r in inputs.readings.rows
    )


def _unsealed_items(inputs: GateInputs, test: TestSide) -> list[Item]:
    """One measure step per uploaded candidate whose eval run has no sealed reading."""
    ledger = test.ledger
    assert ledger is not None
    profile = test.profile
    items: list[Item] = []
    seen: set[str] = set()
    for sid in ledger.ids():
        row = ledger.staged(sid)
        if row is None or row.kind != "candidate" or not ledger.uploads(sid):
            continue
        run = row.eval_run
        if run is None or run in seen or _has_sealed_reading(inputs, test, run):
            continue
        seen.add(run)
        command = (
            f"vcp eval measure --run {quote(run)} --subsets {quote(profile.sealed_subset)} "
            f'--metrics {quote(profile.metric)} --unseal --reason "<why now>"'
        )
        items.append(
            Item(
                "final",
                run,
                with_plugins(command, inputs),
                "The final pick ranks by sealed readings; opening the holdout is recorded and "
                "counted at the final pick.",
            )
        )
    return items


def final_items(inputs: GateInputs) -> list[Item]:
    """Gate 6: sealed readings, the final pick, then (best boards) the recorded selection."""
    test = _ready(inputs)
    if test is None or test.ledger is None:
        return []
    ledger = test.ledger
    name = quote(test.name)
    final = ledger.latest_final()
    if final is None:
        if not any(ledger.uploads(sid) for sid in ledger.ids()):
            return []
        items = _unsealed_items(inputs, test)
        if items:
            return items
        return [
            Item(
                "final",
                test.name,
                f"vcp submit final --dataset {name}",
                "Near the end: pick the final submissions from sealed readings and seal it.",
            )
        ]
    chosen = final.chosen or []
    if test.profile.board_rule == "best" and ledger.latest_selected() is None and chosen:
        record = ",".join(quote(c) for c in chosen)
        return [
            Item(
                "final",
                test.name,
                f"vcp submit select --dataset {name} --record {record}",
                "Tick these on the platform, then record what you actually ticked.",
            )
        ]
    return []


def _good_verify(test: TestSide, manifest: str) -> bool:
    return any(not r.failed for r in test.backup.of("verify", manifest))


def backup_items(inputs: GateInputs) -> list[Item]:
    """Gate 7: manifest, push, verify, once the final pick is locked."""
    test = _ready(inputs)
    if test is None or test.ledger is None or test.ledger.latest_final() is None:
        return []
    name = quote(test.name)
    manifests = test.backup.of("manifest")
    if not manifests:
        return [
            Item(
                "backup",
                test.name,
                f"vcp backup manifest --dataset {name} --conclusion all",
                "The final pick is locked; list the evidence behind it.",
            )
        ]
    manifest = manifests[-1].manifest_id
    if manifest is None:
        return []
    mid = quote(manifest)
    pushes = test.backup.of("push", manifest)
    if not pushes:
        return [
            Item(
                "backup",
                manifest,
                f"vcp backup push --dataset {name} --manifest {mid} --dest <dest>",
                "Copy the evidence somewhere else.",
            )
        ]
    if _good_verify(test, manifest):
        return []
    dest = pushes[-1].dest or "<dest>"
    return [
        Item(
            "backup",
            manifest,
            f"vcp backup verify --dataset {name} --manifest {mid} --dest {quote(dest)}",
            "Check the copy file by file.",
        )
    ]
