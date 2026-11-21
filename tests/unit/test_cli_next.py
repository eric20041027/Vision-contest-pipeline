"""`vcp next`: the command, its output, and the two guarantees that matter (it writes nothing,
and every command it suggests exists)."""

from __future__ import annotations

import hashlib
import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import typer.main
from gates.builders import (
    LATER,
    TS,
    add_plan,
    inputs_for,
    paths_of,
    replace_predictions,
    write_audit,
    write_backup_row,
    write_dataset,
    write_final,
    write_fused_run,
    write_judgement,
    write_ledger_row,
    write_prereg,
    write_profile,
    write_reading,
    write_run,
    write_train_run,
)
from typer.testing import CliRunner

from helpers import cls_samples, make_card
from vcp.cli import app
from vcp.data.dataset import Dataset
from vcp.gates import build_report, load_inputs
from vcp.gates.model import STEP_GATE
from vcp.measure.anchors import anchor_key, set_anchor
from vcp.measure.metrics import params_key
from vcp.measure.runs import FUSE_FRAMEWORK
from vcp.measure.schema import Anchor

runner = CliRunner()
TEST = "demo-test"


def _roots_args(roots) -> list[str]:
    return ["--data-root", str(roots.data), "--configs-root", str(roots.configs)]


def _next(roots, *extra: str):
    return runner.invoke(app, ["next", *extra, *_roots_args(roots)])


def _verdict(text: str) -> str:
    lines = [line for line in text.splitlines() if line.startswith("VERDICT ")]
    assert lines, text
    return lines[-1]


def _bare_dataset(roots, name: str = "demo"):
    """A dataset card and samples, no split plan."""
    paths = paths_of(roots, name)
    Dataset.from_parts(
        make_card("cls", name=name, image_root=f"raw/{name}"), cls_samples(40, seed=1)
    ).save(paths)
    return paths


def _anchored(roots, paths) -> None:
    write_run(roots, "baseline")
    reading = write_reading(paths, "baseline", "valA")
    key = anchor_key("fixed-v1", "valA", "accuracy", params_key(reading.params))
    set_anchor(
        paths,
        key,
        Anchor(
            run_id="baseline",
            reading_id=reading.reading_id,
            value=reading.value,
            tolerance=0.01,
            set_at=TS,
        ),
    )


def test_next_on_a_missing_dataset_fails(roots):
    r = _next(roots, "--dataset", "nope")
    assert r.exit_code == 1, r.output
    v = _verdict(r.output)
    assert "status=FAIL" in v
    assert "dataset=nope" in v
    assert "dataset card not found" in v


def test_a_missing_dataset_with_json_still_names_the_dataset(roots):
    r = _next(roots, "--dataset", "nope", "--json")
    assert r.exit_code == 1
    doc = json.loads(r.stdout)
    assert doc["status"] == "FAIL"
    assert doc["fields"]["dataset"] == "nope"


def test_a_failure_keeps_the_plan_and_test_it_was_asked_about(roots):
    r = _next(roots, "--dataset", "nope", "--plan", "fixed-v1", "--test", "nope-test", "--json")
    assert r.exit_code == 1
    fields = json.loads(r.stdout)["fields"]
    assert (fields["dataset"], fields["plan"], fields["test"]) == ("nope", "fixed-v1", "nope-test")


def test_an_unknown_metric_fails_not_aborts(roots):
    paths = write_dataset(roots)
    write_prereg(paths, "c1", baseline="a", candidate="b", metric="no-such-metric")
    r = _next(roots, "--dataset", "demo")
    assert r.exit_code == 1, r.output
    v = _verdict(r.output)
    assert "status=FAIL" in v
    assert "unknown_metric:" in v


def test_next_on_a_fresh_dataset_points_at_the_audit(roots):
    _bare_dataset(roots)
    r = _next(roots, "--dataset", "demo")
    assert r.exit_code == 0, r.output
    assert "gate=1 step=audit pending=2" in _verdict(r.output)
    assert "next: vcp data audit --name demo" in r.stdout
    assert "gate 1 data" in r.stdout
    assert "      why: " in r.stdout
    assert "also: vcp data split --name demo --plan-id <plan-id>" in r.stdout
    assert r.stdout.splitlines()[0] == "dataset demo | plan none | test none"


def test_the_human_output_is_ascii_only(roots):
    """A cp950 console cannot show a middle dot or any other non-ASCII character."""
    _bare_dataset(roots)
    r = _next(roots, "--dataset", "demo")
    assert r.exit_code == 0, r.output
    for line in r.stdout.splitlines():
        assert line.isascii(), line


def test_next_json_puts_the_result_on_stdout(roots):
    _bare_dataset(roots)
    r = _next(roots, "--dataset", "demo", "--json")
    assert r.exit_code == 0, r.output
    result = json.loads(r.stdout)["result"]
    assert result["next"]["step"] == "audit"
    assert len(result["gates"]) == 7
    assert set(result["next"]) == {"gate", "step", "subject", "command", "why", "then"}
    assert result["pending"] == 2
    assert len(result["also"]) == 1
    assert "VERDICT" not in r.stdout
    assert "VERDICT cmd=next" in r.stderr


def test_unreadable_runs_make_next_warn(roots):
    write_dataset(roots)
    bad = roots.data / "runs" / "broken" / "run.yaml"
    bad.parent.mkdir(parents=True)
    bad.write_text("{ not: [valid", encoding="utf-8", newline="\n")
    r = _next(roots, "--dataset", "demo")
    assert r.exit_code == 0, r.output
    v = _verdict(r.output)
    assert "status=WARN" in v
    assert "unreadable_runs=1" in v


def test_nothing_pending_prints_the_all_ok_line(roots):
    paths = write_dataset(roots)
    _anchored(roots, paths)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    paths_t = write_profile(roots, TEST, eval_dataset="demo")
    profile = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, profile, "staged", "s1", eval_run="candidate")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    write_final(paths_t, profile, ["s1"])
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1")
    write_backup_row(paths_t, "verify", "m1")
    r = _next(roots, "--dataset", "demo", "--test", TEST)
    assert r.exit_code == 0, r.output
    assert "next: nothing; every gate is ok" in r.stdout
    assert "gate=done step=done pending=0" in _verdict(r.output)


def _tree_state(root: Path, skip: Path | None = None):
    """Every file's relative path, size, mtime and hash, and the set of directories."""
    files: dict[str, tuple[int, int, str]] = {}
    dirs: set[str] = set()
    for p in sorted(root.rglob("*")):
        if skip is not None and (p == skip or skip in p.parents):
            continue
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            dirs.add(rel)
        else:
            st = p.stat()
            files[rel] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return files, dirs


def test_next_writes_nothing_but_the_command_log(roots):
    paths = write_dataset(roots)
    _anchored(roots, paths)
    write_run(roots, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    paths_t = write_profile(roots, TEST, eval_dataset="demo", ledger="shared")
    side = inputs_for(roots, test=TEST).test
    assert side is not None
    # adopted: the shared ledger file exists, with one staged row
    write_ledger_row(paths_t, side.profile, "staged", "s1", eval_run="candidate")
    index = roots.data / "indexes" / "provenance-abc123.sqlite3"
    index.parent.mkdir(parents=True)
    index.write_bytes(b"not really sqlite")

    logs = roots.data / "logs"
    before = (_tree_state(roots.data, logs), _tree_state(roots.configs))
    r = _next(roots, "--dataset", "demo", "--test", TEST)
    assert r.exit_code == 0, r.output
    assert "gate=5 step=upload" in _verdict(r.output)
    after = (_tree_state(roots.data, logs), _tree_state(roots.configs))
    assert after == before
    assert not (roots.data / "locks").exists()


def _scenario_roots(tmp_path: Path, name: str):
    base = tmp_path / name
    roots = SimpleNamespace(data=base / "data", configs=base / "configs")
    roots.data.mkdir(parents=True)
    roots.configs.mkdir(parents=True)
    return roots


def _staged(roots, paths_t, **fields):
    profile = inputs_for(roots, test=TEST).test.profile
    write_ledger_row(paths_t, profile, "staged", "s1", **fields)
    return profile


def _locked(roots, board_rule: str = "last"):
    """A test dataset with s1 staged, uploaded and the final pick made."""
    write_dataset(roots)
    paths_t = write_profile(roots, TEST, eval_dataset="demo", board_rule=board_rule)
    profile = _staged(roots, paths_t)
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    write_final(paths_t, profile, ["s1"])
    return paths_t


def _scenarios(tmp_path: Path) -> dict[str, SimpleNamespace]:
    """One root per situation; together they make every step appear."""
    out: dict[str, SimpleNamespace] = {}

    def new(name: str) -> SimpleNamespace:
        out[name] = _scenario_roots(tmp_path, name)
        return out[name]

    _bare_dataset(new("bare"))
    write_audit(_bare_dataset(new("bare-groups")), groups={"a": "b"})
    write_dataset(new("no-run"))
    r = new("unanchored")
    paths = write_dataset(r)
    write_run(r, "baseline")
    write_reading(paths, "baseline", "valA")
    write_run(r, "later")
    r = new("claimed-absent")
    paths = write_dataset(r)
    _anchored(r, paths)
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    r = new("claimed-unmeasured")
    paths = write_dataset(r)
    _anchored(r, paths)
    write_run(r, "candidate")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    r = new("claimed-measured")
    paths = write_dataset(r)
    _anchored(r, paths)
    write_run(r, "candidate")
    write_reading(paths, "candidate", "valA")
    write_reading(paths, "candidate", "valB")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    for name, profile in (
        ("pass-no-test", None),
        ("pass-unadopted", {"ledger": "shared"}),
        ("pass-kernel", {"kind": "kernel", "platform": "kaggle"}),
    ):
        r = new(name)
        paths = write_dataset(r)
        _anchored(r, paths)
        write_run(r, "candidate")
        write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
        write_judgement(paths, "p1", "PASS")
        if profile is not None:
            write_profile(r, TEST, eval_dataset="demo", **profile)
    for name, platform in (("staged-manual", "manual"), ("staged-kaggle", "kaggle")):
        r = new(name)
        write_dataset(r)
        paths_t = write_profile(r, TEST, eval_dataset="demo", platform=platform)
        _staged(r, paths_t, eval_run="cand")
    r = new("uploaded")
    write_dataset(r)
    paths_t = write_profile(r, TEST, eval_dataset="demo")
    profile = _staged(r, paths_t, eval_run="cand")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    r = new("uploaded-sealed")
    paths = write_dataset(r)
    write_run(r, "cand", predictions=("valA", "valB", "holdout"))
    paths_t = write_profile(r, TEST, eval_dataset="demo")
    profile = _staged(r, paths_t, eval_run="cand")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    write_reading(paths, "cand", "holdout")
    _locked(new("final-best"), "best")
    _locked(new("backup-manifest"))
    paths_t = _locked(new("backup-push"))
    write_backup_row(paths_t, "manifest", "m1")
    paths_t = _locked(new("backup-verify"))
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1")
    _more_scenarios(new)
    return out


def _passed_scenario(r, **profile):
    paths = write_dataset(r)
    _anchored(r, paths)
    write_reading(paths, "baseline", "valB")
    write_run(r, "candidate")
    write_reading(paths, "candidate", "valA", ts=LATER)
    write_reading(paths, "candidate", "valB", ts=LATER)
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    if profile:
        write_profile(r, TEST, eval_dataset="demo", **profile)
    return paths


def _more_scenarios(new) -> None:
    """The situations the final review found commands the CLI would refuse in."""
    _passed_scenario(
        new("pass-kernel-snapshot"), kind="kernel", platform="kaggle", require_code="snapshot"
    )
    r = new("stale-pass")
    _passed_scenario(r, platform="manual")
    replace_predictions(r, "candidate", "valA")
    r = new("train-run")
    write_dataset(r)
    write_train_run(r, "trained")
    r = new("fused")
    paths = write_dataset(r)
    _anchored(r, paths)
    for m in ("a", "b"):
        write_run(r, m)
        write_reading(paths, m, "valA")
    write_fused_run(r, "ens", ["a", "b"], subsets=("valA",))
    r = new("fused-partial")
    paths = write_dataset(r)
    _anchored(r, paths)
    write_reading(paths, "baseline", "valB")
    for m in ("a", "b"):
        write_run(r, m)
    write_fused_run(r, "ens", ["a", "b"], subsets=("valA",))
    write_prereg(paths, "p1", baseline="baseline", candidate="fuse-ens")
    r = new("no-sealed-plan")
    paths = _bare_dataset(r)
    add_plan(paths, "nosealed", subsets="train:train:0.5,valA:eval:0.25,valB:eval:0.25")
    for run in ("baseline", "candidate"):
        write_run(r, run, plan_id="nosealed")
        for s in ("valA", "valB"):
            write_reading(paths, run, s, plan_id="nosealed")
    write_prereg(paths, "p1", baseline="baseline", candidate="candidate")
    write_judgement(paths, "p1", "PASS")
    r = new("locked-no-final")
    write_dataset(r)
    paths_t = write_profile(r, TEST, eval_dataset="demo")
    profile = _staged(r, paths_t, eval_run="cand")
    write_ledger_row(paths_t, profile, "lock", None, reason="hold")
    r = new("sealed-ingest")
    write_dataset(r)
    write_run(r, "cand")
    paths_t = write_profile(r, TEST, eval_dataset="demo")
    profile = _staged(r, paths_t, eval_run="cand")
    write_ledger_row(paths_t, profile, "uploaded", "s1")
    for platform in ("kaggle", "manual"):
        r = new(f"resend-{platform}")
        write_dataset(r)
        paths_t = write_profile(r, TEST, eval_dataset="demo", platform=platform)
        profile = _staged(r, paths_t)
        write_ledger_row(paths_t, profile, "staged", "s2")
        write_ledger_row(paths_t, profile, "uploaded", "s1", at=TS)
        write_ledger_row(paths_t, profile, "uploaded", "s2", at=LATER)
        write_final(paths_t, profile, ["s1"])
    paths_t = _locked(new("best-differs"), "best")
    profile = inputs_for(out_roots(paths_t), test=TEST).test.profile
    write_ledger_row(paths_t, profile, "selected", None, chosen=[], ts=LATER)
    paths_t = _locked(new("push-failed"))
    write_backup_row(paths_t, "manifest", "m1")
    write_backup_row(paths_t, "push", "m1", tier=3, failed=["data/x"], verified=0)


def out_roots(paths_t) -> SimpleNamespace:
    """The roots a test dataset's paths live under."""
    return SimpleNamespace(data=paths_t.data_root, configs=paths_t.configs_root)


def _options(tokens: list[str]) -> dict[str, str | bool]:
    out: dict[str, str | bool] = {}
    for i, token in enumerate(tokens):
        if token.startswith("--"):
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            out[token] = nxt if nxt is not None and not nxt.startswith("--") else True
    return out


def _refusals(tokens: list[str], inputs) -> list[str]:
    """Combinations the real command refuses, checked without running it."""
    opts = _options(tokens)
    what = " ".join(tokens[1:3])
    profile = inputs.test.profile if inputs.test is not None else None
    found: list[str] = []
    if what == "submit stage" and profile is not None:
        kernel = profile.submission_kind == "kernel"
        if kernel and "--test-run" in opts:
            found.append("a kernel stage takes no --test-run")
        if kernel and not {"--kernel", "--version"} <= set(opts):
            found.append("a kernel stage needs --kernel and --version")
        if kernel and profile.require_code in ("snapshot", "traced") and "--code" not in opts:
            found.append("this profile needs the notebook's --code")
        if not kernel and ("--test-run" not in opts or {"--kernel", "--version"} & set(opts)):
            found.append("a file stage needs --test-run and no kernel options")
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
    if what == "submit upload" and inputs.test is not None and inputs.test.ledger is not None:
        if inputs.test.ledger.uploads(str(opts.get("--id"))) and "--force" not in opts:
            found.append("a second upload of an id needs --force")
    return found


def _walk(root, tokens: list[str]):
    """Follow the subcommand names down the command tree; return the command and what is left."""
    cmd = root
    rest = list(tokens)
    while hasattr(cmd, "commands") and rest and rest[0] in cmd.commands:
        cmd = cmd.commands[rest.pop(0)]
    return cmd, rest


def test_every_suggested_command_uses_real_options(tmp_path):
    root = typer.main.get_command(app)
    commands: list[tuple[str, str, object]] = []
    steps: set[str] = set()
    for name, scenario in _scenarios(tmp_path).items():
        has_test = (scenario.configs / "datasets" / TEST).exists()
        inputs = load_inputs(
            paths_of(scenario, "demo"),
            plan_id=None,
            test=TEST if has_test else None,
            plugins=("json",),
        )
        report = build_report(inputs)
        assert report.items, name
        for item in report.items:
            steps.add(item.step)
            commands.append((name, item.command, inputs))
            if item.then is not None:
                commands.append((name, item.then, inputs))
    assert steps == set(STEP_GATE)
    assert any("--plugin json" in c for _, c, _ in commands)
    seen = {" ".join(shlex.split(c)[1:3]) for _, c, _ in commands}
    assert {"fuse ablate", "fuse build", "submit unlock", "submit upload", "submit record"} <= seen
    for name, command, inputs in commands:
        tokens = shlex.split(command)
        assert tokens[0] == "vcp", command
        cmd, rest = _walk(root, tokens[1:])
        assert not hasattr(cmd, "commands"), f"no such subcommand: {command}"
        names = {o for p in cmd.params for o in getattr(p, "opts", []) if o.startswith("--")}
        for token in rest:
            if token.startswith("--"):
                assert token in names, f"{token} is not an option of {cmd.name}: {command}"
        assert _refusals(tokens, inputs) == [], f"{name}: {command}"
