"""``mlverify train``: training-layer commands. Every command ends with a VERDICT line."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from mlverify.cli_common import (
    CmdResult,
    ConfigsRootOpt,
    DataRootOpt,
    JsonOpt,
    parse_csv,
    run_command,
)
from mlverify.core.errors import ValidationFailed
from mlverify.core.log import FieldValue, Status
from mlverify.core.paths import resolve_data_root
from mlverify.data.evidence_ref import evidence_count, labels_field
from mlverify.train.disk import DEFAULT_MIN_FREE_GIB, UNKNOWN, free_gib, unavailable
from mlverify.train.run import RunSpec, train_run
from mlverify.train.status import status as status_view
from mlverify.train.status import upload_run

train_app = typer.Typer(no_args_is_help=True, help="training commands")

RunOpt = Annotated[str, typer.Option("--run", help="run id (path-safe name)")]


@train_app.command(
    "run", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def run_cmd(
    ctx: typer.Context,
    run: RunOpt,
    dataset: Annotated[str, typer.Option("--dataset", help="dataset name")],
    plan: Annotated[str, typer.Option("--plan", help="plan id")],
    export: Annotated[
        list[Path] | None,
        typer.Option("--export", help="mlverify data export directory (repeatable)"),
    ] = None,
    trained_on: Annotated[
        str | None, typer.Option("--trained-on", help="comma-separated subsets (when no --export)")
    ] = None,
    venv: Annotated[
        Path | None, typer.Option("--venv", help="framework virtualenv directory")
    ] = None,
    config: Annotated[
        Path | None, typer.Option("--config", help="config file to hash and copy")
    ] = None,
    seed: Annotated[int | None, typer.Option("--seed")] = None,
    framework: Annotated[
        str, typer.Option("--framework", help="free text, e.g. 'ultralytics 8.3.0'")
    ] = "",
    cwd: Annotated[
        Path | None, typer.Option("--cwd", help="where the command runs (default: here)")
    ] = None,
    checkpoints: Annotated[
        list[str] | None, typer.Option("--checkpoints", help="glob relative to --cwd (repeatable)")
    ] = None,
    final: Annotated[
        str | None, typer.Option("--final", help="glob of THE checkpoint (exactly one file)")
    ] = None,
    upload: Annotated[
        list[str] | None,
        typer.Option("--upload", help="remote:path (rclone) or a directory (repeatable)"),
    ] = None,
    resume: Annotated[
        bool, typer.Option("--resume", help="add an attempt to an existing training run")
    ] = False,
    notes: Annotated[str, typer.Option("--notes")] = "",
    evidence: Annotated[
        list[str] | None,
        typer.Option("--evidence", help="NAME=PATH of a file the run reads (repeatable)"),
    ] = None,
    labels: Annotated[
        list[str] | None,
        typer.Option("--labels", help="label_set id the run trains with (repeatable)"),
    ] = None,
    require_clean: Annotated[
        bool,
        typer.Option(
            "--require-clean", help="FAIL before any write when tracked files have changes"
        ),
    ] = False,
    min_free_gib: Annotated[
        float,
        typer.Option(
            "--min-free-gib",
            help="ABORT before any write when a disk the run writes to has less free space "
            "(GiB); 0 only records the measurement",
        ),
    ] = DEFAULT_MIN_FREE_GIB,
    code_root: Annotated[
        list[Path] | None,
        typer.Option("--code-root", help="another directory whose code the run uses (repeatable)"),
    ] = None,
    authorization: Annotated[
        str | None,
        typer.Option(
            "--authorization",
            help="authorization id: FAIL before any write unless every claim it binds holds",
        ),
    ] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Run a training command and record it as a run: -- COMMAND... after the options."""

    def fn() -> CmdResult:
        try:
            spec = RunSpec(
                run_id=run,
                dataset=dataset,
                plan_id=plan,
                exports=list(export or []),
                trained_on=parse_csv(trained_on),
                venv=venv,
                config=config,
                seed=seed,
                framework=framework,
                cwd=cwd,
                checkpoints=list(checkpoints or []),
                final=final,
                uploads=list(upload or []),
                resume=resume,
                notes=notes,
                evidence=list(evidence or []),
                labels=list(labels or []),
                require_clean=require_clean,
                min_free_gib=min_free_gib,
                code_roots=list(code_root or []),
                authorization=authorization,
                command=list(ctx.args),
                on_line=lambda line: typer.echo(line, nl=False, err=json_mode),
                data_root=data_root,
                configs_root=configs_root,
            )
        except ValidationError as e:
            raise ValidationFailed(str(e), location="mlverify train run") from e
        res = train_run(spec)
        fields: dict[str, FieldValue] = {
            "run": run,
            "attempt": res.attempt.n,
            "exit_code": res.attempt.exit_code if res.attempt.exit_code is not None else -1,
            "duration_s": res.attempt.duration_s or 0.0,
            "checkpoints": len(res.record.checkpoints),
            "final": res.final.sha256[:12] if res.final else "none",
            "uploaded": res.uploaded,
            "verified": res.verified,
            "seed": spec.seed if spec.seed is not None else "none",
            "venv": spec.venv.name if spec.venv is not None else "inherited",
            "receipts": res.receipts,
            "denied": res.denied,
            "provenance": res.provenance,
            "evidence": res.evidence,
            "labels": res.labels,
            "commit": res.git.commit[:12] if res.git is not None else "none",
            "free_gib": free_gib(res.disk) if res.disk is not None else UNKNOWN,
            # spec 2026-10-31 §6: always, in the order code, code_snapshot, code_trace.
            "code": res.code,
            "code_snapshot": res.code_snapshot,
            "code_trace": res.code_trace,
        }
        if res.authorization is not None:
            fields["authorization"] = res.authorization
        if res.disk is not None and unavailable(res.disk):
            fields["disk_check"] = "unavailable"
        if res.skipped:
            fields["skipped"] = res.skipped
        if res.observed_beyond:
            fields["observed_beyond_trained_on"] = ",".join(res.observed_beyond)
        if res.receipt_invalid:
            fields["receipt_invalid"] = res.receipt_invalid
        if res.source_audit_missing:
            fields["source_audit"] = "missing"
        if res.evidence_changed:
            fields["evidence_changed"] = ",".join(res.evidence_changed)
        if res.git is not None:
            fields["modified"] = res.git.modified
            fields["untracked"] = res.git.untracked
        if res.git_changed:
            fields["git_changed"] = ",".join(res.git_changed)
        if res.untracked_code is not None:  # there is a git root
            fields["untracked_code"] = res.untracked_code
        if res.code_missing:
            fields["code_missing"] = ",".join(res.code_missing)
        if res.code_changed:
            fields["code_changed"] = res.code_changed
        if res.code_trace == "incomplete":
            fields["code_gaps"] = res.code_gaps
        failed = res.attempt.status != "finished" or res.verified < res.uploaded + res.skipped
        status: Status = "FAIL" if failed else ("WARN" if res.warnings else "OK")
        if res.attempt.status != "finished":
            fields["status_attempt"] = res.attempt.status
        human = [f"attempt {res.attempt.n}: {res.attempt.status} (exit {res.attempt.exit_code})"]
        human += [f"warning: {w}" for w in res.warnings]
        if res.disk_failure is not None:
            # spec 2026-10-30 §5.3: the status stays FAIL; the disk is named, not blamed for sure.
            fields["reason"] = res.disk_failure.reason
            if res.disk_failure.evidence is not None:
                fields["disk_evidence"] = res.disk_failure.evidence
            human.append(f"{res.disk_failure.reason}; free space, then --resume")
        return status, fields, res.record.model_dump(mode="json"), human

    # A failure keeps authorization= too: consume's superseded: names no field of its own.
    context: dict[str, FieldValue] = {"run": run, "dataset": dataset, "plan": plan}
    if authorization is not None:
        context["authorization"] = authorization
    run_command("train.run", json_mode, data_root, fn, context=context)


@train_app.command("upload")
def upload_cmd(
    run: RunOpt,
    dest: Annotated[str, typer.Option("--dest", help="remote:path (rclone) or a directory")],
    only: Annotated[
        str | None, typer.Option("--only", help="'final' to upload only the final checkpoint")
    ] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
) -> None:
    """Upload a run's registered checkpoints and verify them (idempotent)."""

    # 5-8: no configs-root option here -- this command reads a run under the data root and
    # nothing under the configs root; the option was declared and never used.

    def fn() -> CmdResult:
        if only not in (None, "final"):
            raise ValidationFailed(f"--only accepts 'final', got {only!r}")
        root = resolve_data_root(data_root)
        record, out = upload_run(root, run, dest, only_final=only == "final")
        verified = sum(1 for r in out.records if r.verified)
        fields: dict[str, FieldValue] = {
            "run": run,
            "dest": dest,
            "uploaded": out.uploaded,
            "verified": verified,
            "skipped": out.skipped,
        }
        status: Status = "FAIL" if verified < len(out.records) else "OK"
        human = [f"{r.name}: {'verified' if r.verified else 'NOT verified'}" for r in out.records]
        return status, fields, record.model_dump(mode="json"), human

    run_command("train.upload", json_mode, data_root, fn, context={"run": run})


@train_app.command("status")
def status_cmd(
    run: RunOpt,
    verify: Annotated[bool, typer.Option("--verify", help="re-hash every checkpoint")] = False,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
) -> None:
    """Attempts, checkpoints and their backups. Reads, never writes."""

    # 5-8: no configs-root option here -- this command reads a run under the data root and
    # nothing under the configs root; the option was declared and never used.

    def fn() -> CmdResult:
        st = status_view(resolve_data_root(data_root), run, verify=verify)
        fields: dict[str, FieldValue] = {
            "run": run,
            "attempts": len(st.record.attempts),
            "checkpoints": len(st.record.checkpoints),
            "backed": st.backed,
            "unbacked": len(st.unbacked),
            # 5-10: bytes a later registration of the same path replaced and nothing ever backed
            # up. Reported, never WARNed: no copy of them can appear any more.
            "superseded": len(st.superseded),
            "running": st.running,
            "evidence": evidence_count(st.record.evidence),
            "labels": labels_field(st.record.evidence),
            # spec 2026-10-31 §5.8: always; the run's weakest attempt (a grade never WARNs).
            "code": st.code.grade,
            # 5.5: leftover `*.tmp` files; always reported, > 0 is a WARN (also while running).
            "tmp": len(st.tmp),
        }
        if verify:
            fields["drift"] = len(st.drift)
        if st.missing:
            fields["missing"] = len(st.missing)
        # 5-2: the LAST attempt's command. A --resume may have run a different one, and the
        # record-level command is the FIRST attempt's; older records have neither, so fall back.
        last = st.record.attempts[-1] if st.record.attempts else None
        human = []
        if last is not None:
            human.append(f"attempt {last.n} command: {' '.join(last.command or st.record.command)}")
        human += [f"attempt {a.n}: code={a.grade}" for a in st.code.attempts]
        human += [f"unbacked: {p}" for p in st.unbacked]
        human += [f"superseded: {p}" for p in st.superseded]
        human += [f"missing: {p}" for p in st.missing]
        human += [f"drift: {p}" for p in st.drift]
        human += [f"tmp: {t.path} ({t.bytes} bytes)" for t in st.tmp]
        # What the scan could not read: said, never a status of its own (the VERDICT is as it was).
        human += [f"tmp_scan: skipped {s.path} ({s.error})" for s in st.tmp_skipped]
        warn = bool(st.unbacked or st.missing or st.drift or st.running or st.tmp)
        payload = {
            **st.record.model_dump(mode="json"),
            "drift": st.drift,
            "missing": st.missing,
            "unbacked": st.unbacked,
            "superseded": st.superseded,
            "tmp": [{"path": t.path, "bytes": t.bytes} for t in st.tmp],
            "code": st.code.to_json(),
        }
        return ("WARN" if warn else "OK"), fields, payload, human

    run_command("train.status", json_mode, data_root, fn, context={"run": run})
