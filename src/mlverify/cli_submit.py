"""``mlverify submit``: submission governance commands. Every command ends with a VERDICT line."""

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
    parse_opts,
    run_command,
)
from mlverify.core.errors import ValidationFailed
from mlverify.core.log import FieldValue, Status
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import stamp
from mlverify.measure.metrics import effective_params, get_metric
from mlverify.measure.plugins import load_plugins
from mlverify.submit.actions import record, score, upload
from mlverify.submit.adopt import adopt
from mlverify.submit.final import final, lock, unlock
from mlverify.submit.profile import init_profile, load_profile
from mlverify.submit.report import StatusView, report
from mlverify.submit.report import status as status_view
from mlverify.submit.schema import PlatformProfile, Quota
from mlverify.submit.select import differs_line, select, selection_lines, unticked_line
from mlverify.submit.stage import StageSpec, stage, verify
from mlverify.submit.sync import sync

submit_app = typer.Typer(no_args_is_help=True, help="submission governance commands")
ledger_app = typer.Typer(no_args_is_help=True, help="where the submissions ledger lives")
submit_app.add_typer(ledger_app, name="ledger")

DatasetOpt = Annotated[str, typer.Option("--dataset", help="test dataset name")]
IdOpt = Annotated[str, typer.Option("--id", help="submission id (path-safe, under 32 chars)")]
PluginOpt = Annotated[
    list[str] | None, typer.Option("--plugin", help="python module to import (registers writers)")
]
DETAIL_MAX = 160  # characters of the platform's reply a VERDICT carries
OUTDATED_HINT = "the platform CLI says it is outdated; upgrade the CLI that kaggle_command runs"


def _clip(text: str, limit: int = DETAIL_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def cli_warning_lines(lines: tuple[str, ...]) -> list[str]:
    """The human-readable lines for the platform CLI's warnings (spec 2026-10-30 §4.2): one
    ``cli_warning:`` line each, and the upgrade hint once if any of them says ``outdated``."""
    out = [f"cli_warning: {line}" for line in lines]
    if any("outdated" in line.lower() for line in lines):
        out.append(OUTDATED_HINT)
    return out


def ledger_mode(dataset: str, *, data_root: Path | None, configs_root: Path | None) -> str:
    """The ``ledger=`` VERDICT field (spec 2026-09-28 §5): where this dataset's submit.yaml puts
    the ledger. Read after the command succeeded, so the profile is known to load."""
    paths = DatasetPaths.resolve(dataset, data_root=data_root, configs_root=configs_root)
    return load_profile(paths)[0].ledger


@submit_app.command("init")
def init_cmd(
    dataset: DatasetOpt,
    eval_dataset: Annotated[str, typer.Option("--eval-dataset", help="eval-side dataset")],
    plan: Annotated[str, typer.Option("--plan", help="eval-side plan id (has the sealed subset)")],
    sealed: Annotated[str, typer.Option("--sealed", help="sealed subset `final` ranks on")],
    platform: Annotated[str, typer.Option("--platform", help="manual | kaggle")],
    metric: Annotated[str, typer.Option("--metric", help="metric of the sealed reading")],
    competition: Annotated[str | None, typer.Option("--competition")] = None,
    kind: Annotated[str, typer.Option("--kind", help="file | kernel")] = "file",
    board_rule: Annotated[
        str | None, typer.Option("--board-rule", help="last | best (default by platform)")
    ] = None,
    slots: Annotated[int, typer.Option("--slots", help="final picks (Kaggle allows 2)")] = 1,
    quota: Annotated[int | None, typer.Option("--quota", help="uploads per platform day")] = None,
    day_tz: Annotated[str, typer.Option("--day-tz", help="zone of the platform day")] = "UTC",
    day_start: Annotated[str, typer.Option("--day-start", help="HH:MM wall time")] = "00:00",
    display_tz: Annotated[
        str | None, typer.Option("--display-tz", help="zone `record --at` is read in")
    ] = None,
    deadline: Annotated[
        str | None, typer.Option("--deadline", help="UTC stamp, e.g. 2026-10-22T23:59:00Z")
    ] = None,
    params: Annotated[
        list[str] | None, typer.Option("--params", help="metric param key=value (repeatable)")
    ] = None,
    writer: Annotated[str | None, typer.Option("--writer", help="registered writer")] = None,
    writer_opt: Annotated[
        list[str] | None, typer.Option("--writer-opt", help="writer option key=value")
    ] = None,
    kaggle_command: Annotated[
        str, typer.Option("--kaggle-command", help="how to run the kaggle CLI")
    ] = "kaggle",
    test_plan: Annotated[str, typer.Option("--test-plan")] = "all-v1",
    test_subset: Annotated[str, typer.Option("--test-subset")] = "test",
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Write submit.yaml and the test dataset's single-subset plan."""

    def fn() -> CmdResult:
        metric_params = effective_params(get_metric(metric), parse_opts(params, "--params"))
        rule = board_rule or ("best" if platform == "kaggle" else "last")
        try:
            profile = PlatformProfile(
                dataset=dataset,
                eval_dataset=eval_dataset,
                plan_id=plan,
                sealed_subset=sealed,
                test_plan=test_plan,
                test_subset=test_subset,
                platform=platform,  # type: ignore[arg-type]
                competition=competition,
                submission_kind=kind,  # type: ignore[arg-type]
                board_rule=rule,  # type: ignore[arg-type]
                final_slots=slots,
                quota=None
                if quota is None
                else Quota(per_day=quota, day_tz=day_tz, day_start=day_start),
                display_tz=display_tz,
                deadline=deadline,
                metric=metric,
                metric_params=metric_params,
                writer=writer,
                writer_opts=parse_opts(writer_opt, "--writer-opt"),
                kaggle_command=kaggle_command.split(),
                created_at=stamp(),
            )
        except ValidationError as e:
            raise ValidationFailed(str(e), location="mlverify submit init") from e
        res = init_profile(profile, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "platform": platform,
            "profile": str(res.path),
            "plan": test_plan,
            "plan_created": res.plan_created,
        }
        payload = {"profile": profile.model_dump(mode="json"), "path": str(res.path)}
        return "OK", fields, payload, [f"profile written to {res.path}"]

    run_command(
        "submit.init",
        json_mode,
        data_root,
        fn,
        context={"dataset": dataset, "eval_dataset": eval_dataset, "plan": plan},
    )


@submit_app.command("stage")
def stage_cmd(
    dataset: DatasetOpt,
    submission_id: IdOpt,
    eval_run: Annotated[str, typer.Option("--eval-run", help="eval-side run (judged)")],
    test_run: Annotated[
        str | None, typer.Option("--test-run", help="test-side run the file is rendered from")
    ] = None,
    kind: Annotated[str, typer.Option("--kind", help="candidate | baseline | probe")] = "candidate",
    reason: Annotated[
        str | None, typer.Option("--reason", help="required for baseline / probe")
    ] = None,
    kernel: Annotated[
        str | None, typer.Option("--kernel", help="kernel submissions: user/notebook")
    ] = None,
    version: Annotated[int | None, typer.Option("--version", help="kernel version")] = None,
    output: Annotated[
        str, typer.Option("--output", help="kernel output file name")
    ] = "submission.csv",
    weights: Annotated[
        list[str] | None,
        typer.Option("--weights", help="RUN[:sha] the kernel loads (repeatable)"),
    ] = None,
    code: Annotated[
        str | None,
        typer.Option("--code", help="kernel submissions: the code_snapshot id of the notebook"),
    ] = None,
    writer_opt: Annotated[
        list[str] | None, typer.Option("--writer-opt", help="writer option key=value")
    ] = None,
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Pair, gate, render and record a candidate -- every check before any write."""

    def fn() -> CmdResult:
        load_plugins(plugin)
        try:
            spec = StageSpec(
                dataset=dataset,
                submission_id=submission_id,
                eval_run=eval_run,
                test_run=test_run,
                kind=kind,  # type: ignore[arg-type]
                reason=reason,
                kernel=kernel,
                version=version,
                output=output,
                weights=list(weights or []),
                code=code,
                writer_opts=parse_opts(writer_opt, "--writer-opt"),
                data_root=data_root,
                configs_root=configs_root,
            )
        except ValidationError as e:
            raise ValidationFailed(str(e), location="mlverify submit stage") from e
        res = stage(spec)
        st = res.staged
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "id": submission_id,
            "kind": st.kind,
            "eval_run": st.eval_run,
            "pairing": st.pairing.mode,
            "admission": st.gate.admission,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        if st.test_run:
            fields["test_run"] = st.test_run
        if st.artifact.sha256:
            fields["sha256"] = st.artifact.sha256[:12]
        if st.artifact.writer:
            fields["writer"] = st.artifact.writer
            fields["rows"] = st.artifact.rows or 0
        if st.artifact.kind == "file":
            fields["missing"] = st.artifact.missing or 0
        if st.provenance:
            fields["provenance"] = st.provenance
        if st.code:
            fields["code"] = st.code
        if res.identity:
            fields["identity"] = res.identity
        for check in st.pairing.checks:
            if check.startswith("config_hash="):
                fields["config_hash"] = check.split("=", 1)[1]
                break
        human = [f"staged {submission_id} -> {res.path}"]
        human += [f"check: {c}" for c in st.pairing.checks]
        human += [f"warning: {w}" for w in res.warnings]
        status: Status = "WARN" if res.warnings else "OK"
        return status, fields, st.model_dump(mode="json"), human

    run_command(
        "submit.stage",
        json_mode,
        data_root,
        fn,
        context={
            "dataset": dataset,
            "id": submission_id,
            "eval_run": eval_run,
            **({"test_run": test_run} if test_run is not None else {}),
        },
    )


@submit_app.command("verify")
def verify_cmd(
    dataset: DatasetOpt,
    submission_id: IdOpt,
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Re-hash the artifact and re-render it from the test-side run (bit-level reproduction)."""

    def fn() -> CmdResult:
        load_plugins(plugin)
        checks = verify(dataset, submission_id, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "id": submission_id,
            "checks": len(checks),
        }
        return "OK", fields, {"checks": checks}, [f"ok: {c}" for c in checks]

    run_command(
        "submit.verify", json_mode, data_root, fn, context={"dataset": dataset, "id": submission_id}
    )


@submit_app.command("upload")
def upload_cmd(
    dataset: DatasetOpt,
    submission_id: IdOpt,
    message: Annotated[str | None, typer.Option("--message", help="appended to the id")] = None,
    force: Annotated[
        str | None,
        typer.Option("--force", help="upload an id that went up before; the reason is kept"),
    ] = None,
    no_sync: Annotated[
        bool, typer.Option("--no-sync", help="skip reading the platform's list first (WARN)")
    ] = False,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Read the platform's list into the ledger, then upload a staged submission and record it."""

    def fn() -> CmdResult:
        out = upload(
            dataset,
            submission_id,
            message=message,
            force=force,
            no_sync=no_sync,
            data_root=data_root,
            configs_root=configs_root,
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "id": submission_id,
            "at": str(out.row.at),
            "confirmed": bool(out.row.confirmed),
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
            "sync": out.sync,
            "bound": out.bound,
            "cli_warnings": len(out.cli_warnings),
        }
        if out.row.reason:
            fields["forced"] = True
        if out.row.platform_ref:
            fields["platform_ref"] = out.row.platform_ref
        if out.result.readback:
            fields["readback"] = out.result.readback
        if out.result.exit_code:  # spec 2026-10-04 §6.2: the CLI failed, the list showed it
            fields["exit_code"] = out.result.exit_code
        if out.quota is not None:
            fields.update(out.quota.fields())
        if out.result.detail:  # the platform's redacted reply; the VERDICT is what the log keeps
            fields["detail"] = _clip(out.result.detail)
        human = [out.result.detail] if out.result.detail else []
        if out.result.exit_code:
            human.append(
                f"warning: the upload CLI failed (exit {out.result.exit_code}), but the platform "
                f"lists this upload as {out.row.platform_ref}: it is recorded; do not send it "
                "again"
            )
        if out.sync == "skipped":
            human.append(
                "warning: sync=skipped (--no-sync): the quota was counted from the ledger alone"
            )
        if not out.row.confirmed:
            human.append(
                f"unconfirmed: mlverify could not tie this upload of {submission_id} to an entry "
                f"on the platform. Before uploading it again, look there for a {submission_id} "
                f"entry near {out.row.at}: if there is one, another upload spends a submission. "
                f"`mlverify submit sync --dataset {dataset}` matches it later"
            )
        human += cli_warning_lines(out.cli_warnings)
        ok = (
            out.row.confirmed
            and out.sync == "ok"
            and not out.result.exit_code
            and not out.cli_warnings
        )
        status: Status = "OK" if ok else "WARN"
        return status, fields, out.row.model_dump(mode="json", exclude_none=True), human

    run_command(
        "submit.upload", json_mode, data_root, fn, context={"dataset": dataset, "id": submission_id}
    )


@submit_app.command("record")
def record_cmd(
    dataset: DatasetOpt,
    submission_id: IdOpt,
    at: Annotated[str, typer.Option("--at", help="platform time 'YYYY-MM-DD HH:MM[:SS]'")],
    tz: Annotated[str, typer.Option("--tz", help="platform | utc")] = "platform",
    platform_ref: Annotated[str | None, typer.Option("--platform-ref")] = None,
    message: Annotated[str | None, typer.Option("--message")] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Record an upload you made by hand (the ledger row is the upload's receipt)."""

    def fn() -> CmdResult:
        out = record(
            dataset,
            submission_id,
            at,
            tz=tz,
            platform_ref=platform_ref,
            message=message,
            data_root=data_root,
            configs_root=configs_root,
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "id": submission_id,
            "at": str(out.row.at),
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        if out.quota is not None:
            fields.update(out.quota.fields())
        if any(w.startswith("quota_overflow:") for w in out.warnings):
            fields["quota_overflow"] = True
        if out.prior_uploads:
            fields["already_uploaded"] = out.prior_uploads
        status: Status = "WARN" if out.warnings else "OK"
        human = [f"warning: {w}" for w in out.warnings]
        return status, fields, out.row.model_dump(mode="json", exclude_none=True), human

    run_command(
        "submit.record", json_mode, data_root, fn, context={"dataset": dataset, "id": submission_id}
    )


@submit_app.command("score")
def score_cmd(
    dataset: DatasetOpt,
    submission_id: IdOpt,
    public: Annotated[float | None, typer.Option("--public")] = None,
    private: Annotated[float | None, typer.Option("--private")] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Record a public / private score the platform showed."""

    def fn() -> CmdResult:
        row = score(
            dataset,
            submission_id,
            public=public,
            private=private,
            data_root=data_root,
            configs_root=configs_root,
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "id": submission_id,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        if row.public is not None:
            fields["public"] = row.public
        if row.private is not None:
            fields["private"] = row.private
        return "OK", fields, row.model_dump(mode="json", exclude_none=True), []

    run_command(
        "submit.score", json_mode, data_root, fn, context={"dataset": dataset, "id": submission_id}
    )


@submit_app.command("sync")
def sync_cmd(
    dataset: DatasetOpt,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Read the platform's submission list back into the ledger (scores, foreign uploads)."""

    def fn() -> CmdResult:
        res = sync(dataset, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "platform_rows": res.platform_rows,
            "scored": res.scored,
            "errored": res.errored,
            "foreign": res.foreign,
            "refreshed": res.refreshed,
            "unconfirmed": len(res.unconfirmed),
            "bound": res.bound,
            "cli_warnings": len(res.cli_warnings),
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        human = [f"unconfirmed: {sid}" for sid in res.unconfirmed]
        # spec 2026-10-09 §4.1: a new error WARNs once, on the sync that wrote its row
        human += [
            f"errored: {sid} (the platform finished it without a score)" for sid in res.errored_ids
        ]
        human += cli_warning_lines(res.cli_warnings)  # spec 2026-10-30 §4.2: WARN every time
        warn = res.foreign or res.unconfirmed or res.errored or res.cli_warnings
        status: Status = "WARN" if warn else "OK"
        payload = {
            "matched": res.matched,
            "unconfirmed": res.unconfirmed,
            "refreshed": res.refreshed,
            "bound": res.bound,
            "errored": res.errored_ids,
            "cli_warnings": list(res.cli_warnings),
        }
        return status, fields, payload, human

    run_command("submit.sync", json_mode, data_root, fn, context={"dataset": dataset})


@submit_app.command("final")
def final_cmd(
    dataset: DatasetOpt,
    slots: Annotated[int | None, typer.Option("--slots", help="override final_slots")] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="print the table, write nothing")
    ] = False,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Pick the final submission(s) by the sealed holdout and lock the ledger."""

    def fn() -> CmdResult:
        res = final(
            dataset, slots=slots, dry_run=dry_run, data_root=data_root, configs_root=configs_root
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "chosen": ",".join(res.chosen),
            "ranked": sum(1 for e in (res.row.table or []) if e.eligible),
            "unranked": len(res.unranked),
            "holdout_unseals": res.row.holdout_unseals or 0,
            "dry_run": dry_run,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        if res.needs_reupload:
            fields["needs_reupload"] = res.needs_reupload
        if res.selection is not None:  # best board, and what was ticked is not this choice
            fields["selection"] = res.selection
        human = [
            f"{e.submission_id:>12}  eligible={e.eligible!s:5} sealed={e.sealed_value!r} "
            f"public={e.public!r} {e.why} provenance={e.provenance or '-'}"
            for e in (res.row.table or [])
        ]
        human += [f"warning: {w}" for w in res.warnings]
        if res.resend is not None:
            human.append(
                f"needs_reupload: the board scores the last upload, and that is not "
                f"{res.needs_reupload}; {res.resend}"
            )
        if res.selection is not None:
            if res.recorded == []:  # nothing ticked: no two sides to set against each other
                human.append(unticked_line(res.chosen, res.recorded_at or ""))
            else:
                human.append(differs_line(res.chosen, res.recorded or [], res.resolved))
        if res.next_step is not None:
            human.append(f"next: {res.next_step}")
        warn = bool(res.unranked or res.needs_reupload or res.warnings or res.selection)
        status: Status = "WARN" if warn else "OK"
        return status, fields, res.row.model_dump(mode="json", exclude_none=True), human

    run_command("submit.final", json_mode, data_root, fn, context={"dataset": dataset})


@submit_app.command("select")
def select_cmd(
    dataset: DatasetOpt,
    record: Annotated[
        str | None,
        typer.Option(
            "--record",
            help=(
                "comma-separated entries ticked on the platform: <id>, <id>@<platform ref> for "
                "one shot of an id, foreign:<ref> for another's upload; exactly one of "
                "--record and --none"
            ),
        ),
    ] = None,
    none: Annotated[
        bool,
        typer.Option("--none", help="nothing is ticked: the platform picks by its own rule"),
    ] = False,
    message: Annotated[str | None, typer.Option("--message", help="a note on the ticking")] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Record the final submissions you ticked on the platform (it never calls the platform)."""

    def fn() -> CmdResult:
        out = select(
            dataset,
            None if record is None else parse_csv(record),
            none=none,
            message=message,
            data_root=data_root,
            configs_root=configs_root,
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "selected": len(out.row.chosen or []),
            "written": out.written,
            "selection": out.state.words,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        status: Status = "WARN" if out.state.warns else "OK"
        payload = {
            **out.row.model_dump(mode="json", exclude_none=True),
            "selection": out.state.to_json(),
        }
        return status, fields, payload, [*out.notes, *selection_lines(out.state)]

    run_command("submit.select", json_mode, data_root, fn, context={"dataset": dataset})


@submit_app.command("lock")
def lock_cmd(
    dataset: DatasetOpt,
    reason: Annotated[str, typer.Option("--reason")],
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Stop all staging and uploading (the R0 protocol)."""

    def fn() -> CmdResult:
        row = lock(dataset, reason, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "locked": True,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        return "OK", fields, row.model_dump(mode="json", exclude_none=True), []

    run_command("submit.lock", json_mode, data_root, fn, context={"dataset": dataset})


@submit_app.command("unlock")
def unlock_cmd(
    dataset: DatasetOpt,
    reason: Annotated[str, typer.Option("--reason")],
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Lift a lock (recorded with its reason)."""

    def fn() -> CmdResult:
        row = unlock(dataset, reason, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "locked": False,
            "ledger": ledger_mode(dataset, data_root=data_root, configs_root=configs_root),
        }
        return "OK", fields, row.model_dump(mode="json", exclude_none=True), []

    run_command("submit.unlock", json_mode, data_root, fn, context={"dataset": dataset})


def _status_fields(dataset: str, ledger: str, st: StatusView) -> dict[str, FieldValue]:
    """The VERDICT fields of ``submit status``, in the order they are printed."""
    fields: dict[str, FieldValue] = {
        "dataset": dataset,
        "staged": st.staged,
        "uploaded": st.uploaded,
        "foreign": st.foreign,
        "ledger": ledger,
    }
    if st.quota is None:
        fields["quota"] = "none"
    else:
        fields.update(st.quota.fields())
    if st.deadline_in_hours is not None:
        fields["deadline_in"] = round(st.deadline_in_hours, 1)
    fields["locked"] = st.locked is not None
    fields["current"] = st.current or "none"
    fields["unscored"] = len(st.unscored)
    fields["errored"] = len(st.errored)
    fields["selected"] = "none" if st.selection.chosen is None else len(st.selection.chosen)
    fields["selection"] = st.selection.words
    return fields


def _status_warns(st: StatusView) -> bool:
    """Whether ``submit status`` is a WARN: no quota, none left, a deadline under a day away, a
    lock, an unscored upload, or a selection that is not as it should be. Spec 2026-10-09 §4.3:
    errored is a finished state, so it never WARNs here."""
    return (
        st.quota is None
        or st.quota.remaining == 0
        or (st.deadline_in_hours is not None and st.deadline_in_hours < 24)
        or st.locked is not None
        or bool(st.unscored)
        or st.selection.warns
    )


def _status_lines(st: StatusView) -> list[str]:
    human = [f"unscored: {sid}" for sid in st.unscored]
    human += [f"errored: {sid}" for sid in st.errored]
    human += selection_lines(st.selection)
    human += [f"provenance: {sid}={g}" for sid, g in st.provenance.items()]
    return human


def _status_payload(st: StatusView) -> dict[str, object]:
    return {
        "quota": None if st.quota is None else st.quota.fields(),
        "current": st.current,
        "unscored": st.unscored,
        "errored": st.errored,
        "selection": st.selection.to_json(),
        "provenance": st.provenance,
        "locked": None
        if st.locked is None
        else st.locked.model_dump(mode="json", exclude_none=True),
    }


@submit_app.command("status")
def status_cmd(
    dataset: DatasetOpt,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Quota, deadline, lock, what is on the board, what is unscored. Reads, never writes."""

    def fn() -> CmdResult:
        st = status_view(dataset, data_root=data_root, configs_root=configs_root)
        ledger = ledger_mode(dataset, data_root=data_root, configs_root=configs_root)
        return (
            ("WARN" if _status_warns(st) else "OK"),
            _status_fields(dataset, ledger, st),
            _status_payload(st),
            _status_lines(st),
        )

    run_command("submit.status", json_mode, data_root, fn, context={"dataset": dataset})


@submit_app.command("report")
def report_cmd(
    dataset: DatasetOpt,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Every upload in order with its last-vs-last delta, sealed reading and private score."""

    def fn() -> CmdResult:
        rows = report(dataset, data_root=data_root, configs_root=configs_root)
        human = [
            f"{r.at}  {r.submission_id:>16}  {r.kind:>9}  public={r.public!r} delta={r.delta!r} "
            f"sealed={r.sealed_value!r} private={r.private!r} shift={r.shift!r}"
            + (" errored" if r.errored else "")  # spec 2026-10-09 §4.4
            + (" selected" if r.selected else "")  # spec 2026-10-30 §3.5
            for r in rows
        ]
        payload = {"rows": [r.__dict__ for r in rows]}
        return "OK", {"dataset": dataset, "rows": len(rows)}, payload, human

    run_command("submit.report", json_mode, data_root, fn, context={"dataset": dataset})


@ledger_app.command("adopt")
def adopt_cmd(
    dataset: DatasetOpt,
    sources: Annotated[
        list[Path] | None,
        typer.Option(
            "--from",
            help="another ledger to merge in (repeatable); this checkout's configs ledger is "
            "always included",
        ),
    ] = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Create the shared ledger once (ledger: shared): merge this checkout's configs ledger and
    every --from, or start it empty."""

    def fn() -> CmdResult:
        res = adopt(dataset, sources=sources, data_root=data_root, configs_root=configs_root)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "ledger": "shared",
            "rows": res.rows,
            "sources": res.sources,
            "duplicates": res.duplicates,
        }
        human = [
            f"adopted {res.rows} row(s) from {res.sources} ledger(s) into {res.path} "
            f"({res.duplicates} duplicate(s) dropped)",
            "mlverify no longer reads the configs ledger; whether git keeps it is your call",
        ]
        payload = {
            "path": str(res.path),
            "rows": res.rows,
            "sources": res.sources,
            "duplicates": res.duplicates,
        }
        return "OK", fields, payload, human

    run_command("submit.ledger.adopt", json_mode, data_root, fn, context={"dataset": dataset})
