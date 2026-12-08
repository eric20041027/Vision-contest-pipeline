"""Would the real CLI accept a command `mlverify next` suggests, in the state it was suggested for?

Checked without running it: the subcommand and every ``--option`` must exist, and the
combinations a command refuses outright must not be there.
"""

from __future__ import annotations

import shlex

import typer.main

from mlverify.cli import app
from mlverify.gates.inputs import GateInputs
from mlverify.measure.runs import FUSE_FRAMEWORK


def _walk(root, tokens: list[str]):
    """Follow the subcommand names down the command tree; return the command and what is left."""
    cmd = root
    rest = list(tokens)
    while hasattr(cmd, "commands") and rest and rest[0] in cmd.commands:
        cmd = cmd.commands[rest.pop(0)]
    return cmd, rest


def _options(tokens: list[str]) -> dict[str, str | bool]:
    out: dict[str, str | bool] = {}
    for i, token in enumerate(tokens):
        if token.startswith("--"):
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            out[token] = nxt if nxt is not None and not nxt.startswith("--") else True
    return out


def _unknown(tokens: list[str]) -> list[str]:
    cmd, rest = _walk(typer.main.get_command(app), tokens[1:])
    if hasattr(cmd, "commands"):
        return ["no such subcommand"]
    names = {o for p in cmd.params for o in getattr(p, "opts", []) if o.startswith("--")}
    return [
        f"{t} is not an option of {cmd.name}" for t in rest if t.startswith("--") and t not in names
    ]


def _stage(opts: dict[str, str | bool], inputs: GateInputs) -> list[str]:
    profile = inputs.test.profile if inputs.test is not None else None
    if profile is None:
        return []
    kernel = profile.submission_kind == "kernel"
    found: list[str] = []
    if kernel and "--test-run" in opts:
        found.append("a kernel stage takes no --test-run")
    if kernel and not {"--kernel", "--version"} <= set(opts):
        found.append("a kernel stage needs --kernel and --version")
    if kernel and profile.require_code in ("snapshot", "traced") and "--code" not in opts:
        found.append("this profile needs the notebook's --code")
    if not kernel and ("--test-run" not in opts or {"--kernel", "--version"} & set(opts)):
        found.append("a file stage needs --test-run and no kernel options")
    return found


def _fuse_build(opts: dict[str, str | bool], inputs: GateInputs) -> list[str]:
    """``mlverify.fuse.build.resolve_subsets``: every member needs predictions on every subset named
    (``check_members`` before it: and a run card on the recipe's plan)."""
    record = inputs.fuse_records.get(str(opts.get("--run")))
    if record is None:
        return []
    cards = {c.run_id: c for c in inputs.runs}
    subsets = str(opts.get("--subsets", "")).split(",")
    return [
        f"member {m.run} has no predictions for subset {s}"
        for s in subsets
        for m in record.members
        if m.run not in cards or s not in cards[m.run].predictions
    ]


def _combinations(tokens: list[str], inputs: GateInputs) -> list[str]:
    """Combinations the real command refuses."""
    opts = _options(tokens)
    what = " ".join(tokens[1:3])
    found: list[str] = []
    if what == "submit stage":
        found += _stage(opts, inputs)
    if what == "fuse build":
        found += _fuse_build(opts, inputs)
    if what == "submit init":
        if "--writer" not in opts:
            found.append("a file profile needs --writer")
        if opts.get("--sealed") == "<sealed-subset>":
            found.append("the plan has no sealed subset to name")
    if what == "eval ingest":
        card = next((c for c in inputs.runs if c.run_id == opts.get("--run")), None)
        if card is not None and card.source.framework == FUSE_FRAMEWORK:
            found.append("ingest refuses a fused run")
        if card is not None and "--trained-on" in opts:
            found.append("an existing run keeps its trained_on")
    ledger = inputs.test.ledger if inputs.test is not None else None
    if what == "submit upload" and ledger is not None:
        if ledger.uploads(str(opts.get("--id"))) and "--force" not in opts:
            found.append("a second upload of an id needs --force")
    return found


def refusals(command: str, inputs: GateInputs) -> list[str]:
    """Why the real CLI would refuse ``command`` in the state ``inputs`` describes; empty when
    nothing that can be checked without running it stands in the way."""
    tokens = shlex.split(command)
    if not tokens or tokens[0] != "mlverify":
        return ["not a mlverify command"]
    return _unknown(tokens) + _combinations(tokens, inputs)
