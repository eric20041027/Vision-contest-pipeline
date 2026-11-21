"""The rules of `vcp next` for the submission side: stage (gate 4), and later the upload, final
and backup gates.

Every rule is a pure function of ``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from vcp.backup.schema import BackupRow
from vcp.backup.status import local_ok
from vcp.core.time import parse_stamp
from vcp.gates.inputs import GateInputs
from vcp.gates.model import Item, TestSide
from vcp.gates.rules_eval import eval_subsets, quote, with_plugins
from vcp.measure.schema import PreRegistration
from vcp.submit.ledger import SubmissionLedger
from vcp.submit.schema import PlatformProfile


def _past_deadline(inputs: GateInputs, profile: PlatformProfile) -> bool:
    """Whether ``stage`` and ``upload`` would refuse with ``past_deadline:`` now (mirrors
    ``vcp.submit.guards.assert_before_deadline``, which reads the clock itself)."""
    deadline = profile.deadline
    return deadline is not None and parse_stamp(inputs.now) >= parse_stamp(deadline)


def _refused_while_locked(ledger: SubmissionLedger, submission_id: str | None) -> bool:
    """Whether a locked ledger refuses this write (mirrors ``vcp.submit.guards.assert_unlocked``:
    after ``final``, re-sending a chosen submission is let through)."""
    if ledger.lock_state() is None:
        return False
    final = ledger.latest_final()
    chosen = final.chosen if final is not None and final.chosen else []
    return submission_id is None or submission_id not in chosen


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
    if _refused_while_locked(test.ledger, None) or _past_deadline(inputs, test.profile):
        return []  # `submit stage` refuses with locked: / past_deadline:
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
    if test is None or test.ledger is None or _past_deadline(inputs, test.profile):
        return []
    items: list[Item] = []
    for sid in test.ledger.ids():
        if test.ledger.uploads(sid) or _refused_while_locked(test.ledger, sid):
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


def _uploaded_since(ledger: SubmissionLedger, ts: str) -> bool:
    """Whether any upload was recorded after ``ts`` (the latest final's)."""
    return any(parse_stamp(r.ts) > parse_stamp(ts) for r in ledger.of("uploaded"))


def final_items(inputs: GateInputs) -> list[Item]:
    """Gate 6: sealed readings, the final pick, then (best boards) the recorded selection."""
    test = _ready(inputs)
    if test is None or test.ledger is None:
        return []
    ledger = test.ledger
    name = quote(test.name)
    final = ledger.latest_final()
    lock = ledger.lock_state()
    if final is None and lock is not None:
        return [
            Item(
                "final",
                test.name,
                f'vcp submit unlock --dataset {name} --reason "<why>"',
                f"The ledger is locked since {lock.ts} ({lock.reason}) without a final pick; "
                "stage, upload and final are refused until it is unlocked.",
            )
        ]
    redo = final is not None and lock is None and _uploaded_since(ledger, final.ts)
    if final is None or redo:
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


def _after(ts: str, than: str) -> bool:
    return parse_stamp(ts) > parse_stamp(than)


def _good_verify(row: BackupRow, pushes: list[BackupRow]) -> bool:
    """A verify row that found nothing wrong at a destination, over at least the tiers the
    latest push there sent. ``local_ok`` (``vcp.backup.status``) is the drift / stamps /
    completeness half; the copies half is read from ``copies`` the way ``backup verify`` counts
    them. Unlike ``backup status``'s ``passed`` it does not ask for tier 3: a tier-1 push
    verified at tier 1 is a finished backup of what was pushed."""
    if row.dest is None or row.error or row.copies is None or not local_ok(row):
        return False
    if row.copies.get("missing", 0) or row.copies.get("mismatch", 0):
        return False
    there = [p for p in pushes if p.dest == row.dest]
    return bool(there) and (row.tier or 0) >= (there[-1].tier or 0)


def _manifest_item(test: TestSide, older: bool) -> Item:
    why = "The final pick is locked; list the evidence behind it."
    if older:
        why = (
            "Every manifest was written before the final pick, so none covers it; list the "
            "evidence again."
        )
    return Item(
        "backup",
        test.name,
        f"vcp backup manifest --dataset {quote(test.name)} --conclusion all",
        why,
    )


def backup_items(inputs: GateInputs) -> list[Item]:
    """Gate 7: manifest, push, verify, once the final pick is locked. Only a manifest written
    after the latest ``final`` covers it."""
    test = _ready(inputs)
    final = test.ledger.latest_final() if test is not None and test.ledger is not None else None
    if test is None or final is None:
        return []
    name = quote(test.name)
    every = [m for m in test.backup.of("manifest") if m.manifest_id]
    manifests = [m for m in every if _after(m.ts, final.ts)]
    if not manifests:
        return [_manifest_item(test, older=bool(every))]
    manifest = str(manifests[-1].manifest_id)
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
    if any(_good_verify(v, pushes) for v in test.backup.of("verify", manifest)):
        return []
    last = pushes[-1]
    where = f"--dest {quote(last.dest or '<dest>')} --tier {last.tier or 1}"
    if last.failed:
        return [
            Item(
                "backup",
                manifest,
                f"vcp backup push --dataset {name} --manifest {mid} {where}",
                f"The last push did not verify {len(last.failed)} file(s); push again.",
            )
        ]
    return [
        Item(
            "backup",
            manifest,
            f"vcp backup verify --dataset {name} --manifest {mid} {where}",
            "Check the copy file by file, over the tiers the push sent.",
        )
    ]
