"""The rules of `mlverify next` for the end of a contest: the final pick (gate 6) and the backup of
the evidence behind it (gate 7).

Gate 6 asks for what ``mlverify submit final`` will check: a usable sealed reading for every upload
it ranks (``sealed_reading``), then the dry run. Every rule is a pure function of
``GateInputs``: nothing is read from disk here.
"""

from __future__ import annotations

from mlverify.backup.schema import BackupRow
from mlverify.backup.status import local_ok
from mlverify.core.time import parse_stamp
from mlverify.gates.inputs import GateInputs
from mlverify.gates.model import Item, TestSide
from mlverify.gates.rules_eval import params_suffix, predictions_command, quote, with_plugins
from mlverify.gates.rules_submit import past_deadline, ready
from mlverify.measure.schema import RunCard
from mlverify.submit.final import (
    RESEND_REASON,
    _differing_selection,
    _errored,
    _reupload_target,
    sealed_reading,
)
from mlverify.submit.ledger import SubmissionLedger

# --- gate 6: final ----------------------------------------------------------------------------


def _sealed_size(inputs: GateInputs, test: TestSide) -> int:
    """How many samples the plan puts in the sealed subset: what a full sealed reading counts
    (``mlverify.submit.final._rank_candidates`` reads it from the same plan)."""
    plan = inputs.plan
    if plan is None or plan.plan_id != test.profile.plan_id:
        return 0
    return len(plan.ids_in(test.profile.sealed_subset))


def _sealed_item(inputs: GateInputs, test: TestSide, run: str, card: RunCard | None) -> Item:
    """What gets ``run`` a usable sealed reading: its sealed predictions first, then the
    recorded unseal."""
    profile = test.profile
    if card is not None and profile.sealed_subset not in card.predictions:
        command, note = predictions_command(inputs, card, profile.sealed_subset)
        return Item(
            "final",
            run,
            command,
            f"The final pick ranks by sealed readings, and {run} has no predictions on "
            f"{profile.sealed_subset} yet.{note}",
        )
    command = (
        f"mlverify eval measure --run {quote(run)} --subsets {quote(profile.sealed_subset)} "
        f'--metrics {quote(profile.metric)} --unseal --reason "<why now>"'
    )
    command += params_suffix(profile.metric_params)
    return Item(
        "final",
        run,
        with_plugins(command, inputs),
        "The final pick ranks by sealed readings. Opening the holdout is logged and counted at "
        "the final pick, so measure it right before the final.",
    )


def _sent(ledger: SubmissionLedger) -> list[str]:
    """The staged ids ``final`` would consider: uploaded, and not a probe."""
    return [
        sid
        for sid in ledger.ids()
        if (row := ledger.staged(sid)) is not None and row.kind != "probe" and ledger.uploads(sid)
    ]


def rankable(ledger: SubmissionLedger) -> list[str]:
    """The ids ``final`` ranks once they have a sealed reading: uploaded, not a probe, and the
    newest upload not ``errored`` on the platform (``mlverify.submit.final._errored``)."""
    return [sid for sid in _sent(ledger) if not _errored(ledger, sid)]


def _unsealed_items(inputs: GateInputs, test: TestSide) -> list[Item]:
    """One step per uploaded submission ``final`` ranks (not a probe, not errored on the
    platform) whose eval run has no usable sealed reading: none, a stale one or a partial one."""
    ledger = test.ledger
    assert ledger is not None
    cards = {c.run_id: c for c in inputs.runs}
    size = _sealed_size(inputs, test)
    items: list[Item] = []
    seen: set[str] = set()
    for sid in rankable(ledger):
        row = ledger.staged(sid)
        assert row is not None
        run = row.eval_run
        if run is None or run in seen:
            continue
        card = cards.get(run)
        if card is not None:
            _, why = sealed_reading(
                inputs.readings, card, test.profile, test.sealed_params_key, size
            )
            if why == "":
                continue
        seen.add(run)
        items.append(_sealed_item(inputs, test, run, card))
    return items


def _uploaded_since(ledger: SubmissionLedger, ts: str) -> bool:
    """Whether any upload was recorded after ``ts`` (the latest final's)."""
    return any(parse_stamp(r.ts) > parse_stamp(ts) for r in ledger.of("uploaded"))


def _final_item(test: TestSide) -> Item:
    name = quote(test.name)
    return Item(
        "final",
        test.name,
        f"mlverify submit final --dataset {name} --dry-run",
        "Check the pick with the dry run first; the real final locks the ledger, so it belongs "
        "to the end of the contest.",
        f"mlverify submit final --dataset {name}",
    )


def _send_again(test: TestSide, sid: str, why: str, reason: str) -> Item:
    """``sid`` sent once more: ``upload --force`` (an id that went up before needs it), or on a
    manual platform by hand and then ``record``."""
    name, sub = quote(test.name), quote(sid)
    if test.profile.platform == "manual":
        command = f'mlverify submit record --dataset {name} --id {sub} --at "<YYYY-MM-DD HH:MM>"'
        return Item("final", sid, command, f"{why}upload {sid} again by hand, then record it.")
    command = f'mlverify submit upload --dataset {name} --id {sub} --force "{reason}"'
    return Item("final", sid, command, f"{why}send {sid} again.")


def _errored_items(inputs: GateInputs, test: TestSide) -> list[Item]:
    """When every upload ``final`` would rank errored on the platform, ``final`` ranks nothing
    and refuses (``no_sealed_readings: ... errored``); what it asks for is a new upload."""
    ledger = test.ledger
    assert ledger is not None
    if past_deadline(inputs, test.profile):
        return []
    why = "Its newest upload errored on the platform (no score), so final can rank nothing; "
    return [_send_again(test, sid, why, "<why again>") for sid in _sent(ledger)]


def _resend_item(inputs: GateInputs, test: TestSide, chosen: list[str]) -> Item | None:
    """``board_rule: last``: the final pick sent again when another upload is the last one.
    Mirrors ``mlverify.submit.final.resend_hint``, which says it in prose for a person."""
    ledger = test.ledger
    assert ledger is not None
    target = _reupload_target(test.profile, ledger, chosen) if chosen else None
    if target is None or past_deadline(inputs, test.profile):
        return None
    why = f"The board counts the last upload, and the last one is not the final pick {target}; "
    return _send_again(test, target, why, RESEND_REASON)


def _selection_item(test: TestSide, chosen: list[str]) -> Item | None:
    """``board_rule: best``: the selection recorded on the platform, until the newest
    ``selected`` row is the final pick (``mlverify.submit.final._differing_selection``). Its time
    does not matter: recording the same set again writes no row."""
    ledger = test.ledger
    assert ledger is not None
    if test.profile.board_rule != "best" or not chosen:
        return None
    selected = ledger.latest_selected()
    if selected is not None and _differing_selection(ledger, chosen) is None:
        return None
    record = ",".join(quote(c) for c in chosen)
    why = "Tick these on the platform, then record what you actually ticked."
    if selected is not None:
        said = ",".join(selected.chosen or []) or "nothing"
        why = (
            f"The recorded selection ({said}) is not the final pick; tick the pick on the "
            "platform, then record it again."
        )
    return Item(
        "final",
        test.name,
        f"mlverify submit select --dataset {quote(test.name)} --record {record}",
        why,
    )


def final_items(inputs: GateInputs) -> list[Item]:
    """Gate 6: sealed readings, the final pick, then the re-send (``last`` boards) or the
    recorded selection (``best`` boards)."""
    test = ready(inputs)
    if test is None or test.ledger is None:
        return []
    ledger = test.ledger
    final = ledger.latest_final()
    lock = ledger.lock_state()
    if final is None and lock is not None:
        return [
            Item(
                "final",
                test.name,
                f'mlverify submit unlock --dataset {quote(test.name)} --reason "<why>"',
                f"The ledger is locked since {lock.ts} ({lock.reason}) without a final pick; "
                "stage, upload and final are refused until it is unlocked.",
            )
        ]
    if final is None or (lock is None and _uploaded_since(ledger, final.ts)):
        if not any(ledger.uploads(sid) for sid in ledger.ids()):
            return []
        if not rankable(ledger):  # only probes, or only errored uploads: final ranks nothing
            return _errored_items(inputs, test)
        return _unsealed_items(inputs, test) or [_final_item(test)]
    chosen = list(final.chosen or [])
    item = _resend_item(inputs, test, chosen) or _selection_item(test, chosen)
    return [item] if item is not None else []


# --- gate 7: backup ---------------------------------------------------------------------------


def _after(ts: str, than: str) -> bool:
    return parse_stamp(ts) > parse_stamp(than)


def _good_verify(row: BackupRow, pushes: list[BackupRow]) -> bool:
    """A verify row that found nothing wrong at a destination, over at least the tiers the
    latest push there sent. ``local_ok`` (``mlverify.backup.status``) is the drift / stamps /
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
        f"mlverify backup manifest --dataset {quote(test.name)} --conclusion all",
        why,
    )


def backup_items(inputs: GateInputs) -> list[Item]:
    """Gate 7: manifest, push, verify, once the final pick is locked. Only a manifest written
    after the latest ``final`` covers it."""
    test = ready(inputs)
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
                f"mlverify backup push --dataset {name} --manifest {mid} --dest <dest>",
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
                f"mlverify backup push --dataset {name} --manifest {mid} {where}",
                f"The last push did not verify {len(last.failed)} file(s); push again.",
            )
        ]
    return [
        Item(
            "backup",
            manifest,
            f"mlverify backup verify --dataset {name} --manifest {mid} {where}",
            "Check the copy file by file, over the tiers the push sent.",
        )
    ]
