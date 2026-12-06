"""``mlverify submit`` through the CLI: VERDICT lines, exit codes, --json. Later tasks append to
this file."""

import json
from datetime import timedelta

import pytest
from typer.testing import CliRunner

from mlverify.cli import app
from mlverify.core.config import dump_yaml_model, load_yaml_model
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import parse_stamp, stamp, utc_now
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.schema import LedgerRow, PlatformProfile, Quota
from submit_fixtures import (
    EVAL,
    OUTDATED_WARNING,
    STAMP,
    final_row,
    foreign_row,
    make_pair,
    scored_row,
    seed_ledger,
    selected_row,
    staged_row,
    uploaded_row,
)

runner = CliRunner()


def test_submit_failure_preserves_command_identity(roots):
    result = runner.invoke(
        app,
        ["submit", "stage", "--dataset", "absent", "--id", "s1", "--eval-run", "trial", "--json"],
    )
    assert result.exit_code == 1, result.output
    verdict = result.stderr.strip().splitlines()[-1]
    assert verdict.startswith("VERDICT cmd=submit.stage status=FAIL")
    assert all(field in verdict for field in ("dataset=absent", "id=s1", "eval_run=trial"))
    assert json.loads(result.stdout)["fields"]["id"] == "s1"


@pytest.fixture
def pair(roots, tmp_path):
    return make_pair(roots, tmp_path)


def _verdict(output: str) -> str:
    lines = [line for line in output.splitlines() if line.startswith("VERDICT ")]
    assert lines, output
    return lines[-1]


def _json(r) -> dict:
    return json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))


def _init_args(**over) -> list[str]:
    opts = {
        "--dataset": "beach-test",
        "--eval-dataset": "beach",
        "--plan": "fixed-v1",
        "--sealed": "holdout",
        "--platform": "manual",
        "--metric": "accuracy",
        "--writer": "scores_csv",
        "--quota": "3",
        "--day-tz": "Asia/Taipei",
        "--deadline": "2027-01-01T00:00:00Z",
    }
    opts.update(over)
    args = ["submit", "init"]
    for k, v in opts.items():
        if v is not None:
            args += [k, str(v)]
    return args


def test_init_ok_and_json(pair):
    r = runner.invoke(app, _init_args())
    assert r.exit_code == 0, r.output
    v = _verdict(r.output)
    assert "status=OK" in v and "plan_created=true" in v and "platform=manual" in v
    paths = DatasetPaths.resolve(
        "beach-test", data_root=pair.roots.data, configs_root=pair.roots.configs
    )
    profile = load_yaml_model(paths.submit_yaml, PlatformProfile)
    assert profile.board_rule == "last" and profile.quota.per_day == 3
    assert profile.metric == "accuracy" and profile.deadline == "2027-01-01T00:00:00Z"
    r = runner.invoke(app, [*_init_args(**{"--dataset": "beach-test"}), "--json"])
    assert r.exit_code == 1
    assert _json(r)["status"] == "FAIL" and "exists" in _json(r)["fields"]["reason"]


def test_init_defaults_board_rule_for_kaggle(pair):
    r = runner.invoke(
        app,
        _init_args(
            **{
                "--platform": "kaggle",
                "--competition": "c1",
                "--kaggle-command": "uv tool run kaggle",
            }
        ),
    )
    assert r.exit_code == 0, r.output
    paths = DatasetPaths.resolve(
        "beach-test", data_root=pair.roots.data, configs_root=pair.roots.configs
    )
    profile = load_yaml_model(paths.submit_yaml, PlatformProfile)
    assert profile.board_rule == "best"
    assert profile.kaggle_command == ["uv", "tool", "run", "kaggle"]


def test_init_failures(pair):
    r = runner.invoke(app, _init_args(**{"--day-tz": "Mars/Olympus"}))
    assert r.exit_code == 1 and "status=FAIL" in _verdict(r.output)
    r = runner.invoke(app, _init_args(**{"--metric": "nope"}))
    assert r.exit_code == 2 and "status=ABORT" in _verdict(r.output)
    r = runner.invoke(app, _init_args(**{"--platform": "kaggle"}))
    assert r.exit_code == 1 and "competition" in _verdict(r.output)


def _ready(pair, *, bad_claim=False):
    from submit_fixtures import seed_eval_runs, seed_judgements, seed_test_runs

    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=bad_claim)
    r = runner.invoke(app, _init_args(**{"--writer-opt": "id_field=view_stem"}))
    assert r.exit_code == 0, r.output
    seed_test_runs(pair)


def _stage(sid, eval_run, test_run, *extra):
    return runner.invoke(
        app,
        [
            "submit",
            "stage",
            "--dataset",
            "beach-test",
            "--id",
            sid,
            "--eval-run",
            eval_run,
            "--test-run",
            test_run,
            *extra,
        ],
    )


def test_stage_and_verify_cli(pair):
    _ready(pair)
    r = _stage("S1", "good", "good.test")
    assert r.exit_code == 0, r.output
    v = _verdict(r.output)
    assert "status=WARN" in v and "admission=PASS" in v and "pairing=single" in v
    assert "rows=50" in v and "writer=scores_csv" in v
    assert "missing=0" in v and "config_hash=unchecked" in v
    assert "ledger=configs" in v
    r = _stage("S2", "bad", "bad.test")
    assert r.exit_code == 1 and "not_admitted" in _verdict(r.output)
    r = _stage("S2", "bad", "bad.test", "--kind", "probe", "--reason", "look")
    assert r.exit_code == 0 and "admission=waived" in _verdict(r.output)
    assert "config_hash=" not in _verdict(r.output)
    r = _stage("S3", "bad", "bad.test", "--kind", "royal")
    assert r.exit_code == 1 and "status=FAIL" in _verdict(r.output)
    r = runner.invoke(app, ["submit", "verify", "--dataset", "beach-test", "--id", "S1", "--json"])
    assert r.exit_code == 0, r.output
    assert _json(r)["result"]["checks"][1] == "rebuild=ok"


def test_kernel_options_on_a_file_profile_is_a_verdict_fail(pair):
    _ready(pair)
    r = _stage("S1", "good", "good.test", "--kernel", "u/nb")
    assert r.exit_code == 1, r.output
    assert "kernel_options" in _verdict(r.output)


def test_record_score_cli(pair):
    from mlverify.core.time import utc_now

    _ready(pair)
    assert _stage("S1", "good", "good.test").exit_code == 0
    at = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    base = ["submit", "record", "--dataset", "beach-test", "--id", "S1", "--tz", "utc"]
    r = runner.invoke(app, [*base, "--at", at])
    assert r.exit_code == 0, r.output
    assert "quota=1/3" in _verdict(r.output) and "resets_at=" in _verdict(r.output)
    r = runner.invoke(app, [*base, "--at", "2020-01-01 00:00"])
    assert r.exit_code == 1 and "before the submission" in _verdict(r.output)
    r = runner.invoke(
        app, ["submit", "score", "--dataset", "beach-test", "--id", "S1", "--public", "0.8"]
    )
    assert r.exit_code == 0 and "public=0.8" in _verdict(r.output)
    r = runner.invoke(app, ["submit", "upload", "--dataset", "beach-test", "--id", "S1"])
    assert r.exit_code == 1 and "manual_platform" in _verdict(r.output)
    r = runner.invoke(app, ["submit", "sync", "--dataset", "beach-test"])
    assert r.exit_code == 1 and "manual_platform" in _verdict(r.output)


def test_upload_verdict_carries_the_platform_ref_and_detail_into_the_log(roots, monkeypatch):
    """VCP-037: the platform's reply was printed to the console only; it now rides the VERDICT
    (which the log keeps), clipped, next to the ref the read-back found."""
    from mlverify import cli_submit
    from mlverify.submit.actions import UploadOutcome
    from mlverify.submit.platforms import UploadResult
    from mlverify.submit.schema import LedgerRow

    reply = "Your submission was queued. " + "It is scored when the notebook finishes. " * 5

    def fake_upload(dataset, submission_id, **_):
        ref = "51234" if submission_id == "S1" else None
        row = LedgerRow(
            event="uploaded",
            ts="2026-09-25T08:00:00.000Z",
            submission_id=submission_id,
            at="2026-09-25T08:00:00.000Z",
            source="mlverify",
            platform_ref=ref,
            message=submission_id,
            confirmed=ref is not None,
            profile_sha256="p" * 64,
        )
        readback = "matched" if ref else "not_listed"
        return UploadOutcome(row, UploadResult(ref is not None, ref, reply, readback), None)

    monkeypatch.setattr(cli_submit, "upload", fake_upload)
    # the fake has no submit.yaml behind it for the VERDICT's ledger= to read
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    r = runner.invoke(app, ["submit", "upload", "--dataset", "beach-test", "--id", "S1"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=OK" in v and "confirmed=true" in v
    assert "platform_ref=51234" in v and "readback=matched" in v
    detail = json.loads(v.split("detail=", 1)[1])  # a quoted VERDICT value is a JSON string
    assert len(detail) == 160 and detail.endswith("...") and reply.startswith(detail[:-3])
    assert reply in r.output and "mlverify submit sync" not in r.output  # the console keeps it all
    logged = "".join(p.read_text(encoding="utf-8") for p in (roots.data / "logs").iterdir())
    assert "Your submission was queued" in logged
    r = runner.invoke(app, ["submit", "upload", "--dataset", "beach-test", "--id", "S2"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "confirmed=false" in v
    assert "platform_ref" not in v and "readback=not_listed" in v and "detail=" in v
    assert "look there for a S2 entry near 2026-09-25T08:00:00.000Z" in r.output
    assert "`mlverify submit sync --dataset beach-test` matches it later" in r.output


def test_final_status_report_cli(pair):
    from mlverify.core.time import utc_now

    _ready(pair)
    assert _stage("S1", "good", "good.test").exit_code == 0
    assert (
        _stage("S2", "bad", "bad.test", "--kind", "baseline", "--reason", "anchor").exit_code == 0
    )
    at = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    for sid in ("S1", "S2"):
        r = runner.invoke(
            app,
            ["submit", "record", "--dataset", "beach-test", "--id", sid, "--tz", "utc", "--at", at],
        )
        assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["submit", "status", "--dataset", "beach-test"])
    assert (
        r.exit_code == 0
        and "current=S2" in _verdict(r.output)
        and "unscored=2" in _verdict(r.output)
    )
    assert " errored=0" in _verdict(r.output)  # spec 2026-10-09 §4.3: printed even when 0
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test"])
    assert r.exit_code == 1 and "no_sealed_readings" in _verdict(r.output)
    for run in ("good", "bad"):
        r = runner.invoke(
            app,
            [
                "eval",
                "measure",
                "--run",
                run,
                "--metrics",
                "accuracy",
                "--subsets",
                "holdout",
                "--unseal",
                "--reason",
                "final pick",
            ],
        )
        assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test", "--dry-run"])
    assert r.exit_code == 0, r.output
    v = _verdict(r.output)
    assert "chosen=S1" in v and "needs_reupload=S1" in v and "dry_run=true" in v
    assert "ledger=configs" in v
    # a manual platform has no upload: the re-send goes up by hand and record writes it down
    assert 'mlverify submit record --dataset beach-test --id S1 --at "YYYY-MM-DD HH:MM"' in r.output
    assert "mlverify submit upload" not in r.output
    assert "next:" not in r.output and "selection=" not in v  # a last board has nothing to tick
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test", "--json"])
    assert r.exit_code == 0, r.output
    assert _json(r)["result"]["chosen"] == ["S1"]
    r = runner.invoke(app, ["submit", "report", "--dataset", "beach-test"])
    assert r.exit_code == 0 and "rows=2" in _verdict(r.output)
    r = runner.invoke(app, ["submit", "lock", "--dataset", "beach-test", "--reason", "x"])
    assert r.exit_code == 1 and "locked" in _verdict(r.output)
    r = runner.invoke(app, ["submit", "unlock", "--dataset", "beach-test", "--reason", "extended"])
    assert r.exit_code == 0 and "locked=false" in _verdict(r.output)


def test_status_and_report_cli_show_an_errored_upload_without_warning(pair):
    """spec 2026-10-09 §4.3, §4.4, §5: an upload the platform finished without a score is a
    finished state -- status prints errored= and an errored: line but does not WARN for it, and
    report ends that upload's line with " errored"."""
    from datetime import timedelta

    from mlverify.core.time import parse_stamp, stamp, utc_now
    from mlverify.submit.ledger import SubmissionLedger
    from mlverify.submit.schema import LedgerRow

    _ready(pair)
    assert _stage("S1", "good", "good.test").exit_code == 0
    assert (
        _stage("S2", "bad", "bad.test", "--kind", "baseline", "--reason", "anchor").exit_code == 0
    )
    at = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    for sid in ("S1", "S2"):
        r = runner.invoke(
            app,
            ["submit", "record", "--dataset", "beach-test", "--id", sid, "--tz", "utc", "--at", at],
        )
        assert r.exit_code == 0, r.output
    r = runner.invoke(
        app, ["submit", "score", "--dataset", "beach-test", "--id", "S1", "--public", "0.8"]
    )
    assert r.exit_code == 0, r.output
    led = SubmissionLedger(pair.test_paths.configs_submissions_log)
    s2_at = parse_stamp(str(led.uploads("S2")[0].at))
    led.append(
        LedgerRow(
            event="errored",
            ts=stamp(),
            submission_id="S2",
            source="platform",
            at=stamp(s2_at + timedelta(seconds=3)),
            platform_ref="90000001",
            platform_status="SubmissionStatus.COMPLETE",
        )
    )
    r = runner.invoke(app, ["submit", "status", "--dataset", "beach-test"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=OK" in v and "unscored=0" in v and "errored=1" in v
    assert "errored: S2" in r.output
    r = runner.invoke(app, ["submit", "status", "--dataset", "beach-test", "--json"])
    assert _json(r)["result"]["errored"] == ["S2"] and _json(r)["result"]["unscored"] == []
    r = runner.invoke(app, ["submit", "report", "--dataset", "beach-test"])
    assert r.exit_code == 0, r.output
    lines = {sid: next(x for x in r.output.splitlines() if f" {sid} " in x) for sid in ("S1", "S2")}
    assert lines["S2"].endswith(" errored") and not lines["S1"].endswith(" errored")
    r = runner.invoke(app, ["submit", "report", "--dataset", "beach-test", "--json"])
    rows = {row["submission_id"]: row for row in _json(r)["result"]["rows"]}
    assert (rows["S1"]["errored"], rows["S2"]["errored"]) == (False, True)
    assert rows["S2"]["public"] is None


def test_final_slots_below_one_is_a_verdict_fail(pair):
    _ready(pair)
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test", "--slots", "0"])
    assert r.exit_code == 1, r.output
    v = _verdict(r.output)
    assert "status=FAIL" in v and "slots" in v


def test_stage_rejects_duplicate_columns_without_artifacts(pair):
    _ready(pair)
    r = _stage("dup", "good", "good.test", "--writer-opt", "columns=cat=dog")
    assert r.exit_code == 1, r.output
    assert "duplicate_column" in _verdict(r.output) and "column=dog" in _verdict(r.output)
    assert not pair.test_paths.submission_dir("dup").exists()
    assert not pair.test_paths.configs_submissions_log.exists()


def test_stage_allow_missing_warns_with_count(pair):
    from mlverify.measure.predictions import read_predictions, write_predictions
    from mlverify.measure.runs import load_run, prediction_path, save_run

    _ready(pair)
    card = load_run(pair.roots.data, "good.test")
    path = prediction_path(pair.roots.data, card.run_id, "test")
    sha = write_predictions(path, read_predictions(path)[:-1])
    entry = card.predictions["test"].model_copy(update={"sha256": sha, "samples": 49})
    save_run(pair.roots.data, card.model_copy(update={"predictions": {"test": entry}}))
    r = _stage("missing", "good", "good.test", "--writer-opt", "allow_missing=true")
    assert r.exit_code == 0, r.output
    assert "status=WARN" in _verdict(r.output) and "missing=1" in _verdict(r.output)
    assert "1 samples without a prediction (allow_missing)" in r.output


def test_verify_fusion_checks_output_but_does_not_rehash_members(pair):
    """verify pins the output linkage; member-byte audit belongs to fuse build / backup."""
    from mlverify.fuse.build import BuildSpec, build_run, load_record, write_record
    from mlverify.fuse.recipes import save_recipe
    from mlverify.fuse.schema import Member, Recipe
    from mlverify.measure.runs import prediction_path
    from submit_fixtures import STAMP

    _ready(pair)
    for paths, plan, recipe, members in (
        (pair.eval_paths, "fixed-v1", "eval", ["good", "bad"]),
        (pair.test_paths, "all-v1", "test", ["good.test", "bad.test"]),
    ):
        save_recipe(
            paths,
            Recipe(
                recipe_id=recipe,
                dataset=paths.name,
                plan_id=plan,
                method="mean",
                members=[Member(run=m, weight=1.0) for m in members],
                created_at=STAMP,
            ),
        )
        build_run(BuildSpec(dataset=paths.name, recipe_id=recipe))
    r = _stage("fusion", "fuse-eval", "fuse-test", "--kind", "baseline", "--reason", "anchor")
    assert r.exit_code == 0 and "pairing=fusion" in _verdict(r.output), r.output
    args = ["submit", "verify", "--dataset", "beach-test", "--id", "fusion", "--json"]
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    assert _json(r)["result"]["checks"][1:] == ["rebuild=ok", "fusion_output=ok"]
    prediction_path(pair.roots.data, "good.test", "test").write_text("tampered\n", newline="\n")
    r = runner.invoke(app, args)
    assert r.exit_code == 0, r.output
    assert "fusion_output=ok" in _json(r)["result"]["checks"]
    record = load_record(pair.roots.data, "fuse-test")
    subset = record.subsets["test"].model_copy(update={"output_sha256": "0" * 64})
    write_record(
        pair.roots.data, "fuse-test", record.model_copy(update={"subsets": {"test": subset}})
    )
    r = runner.invoke(app, args)
    assert r.exit_code == 1, r.output
    assert "run=fuse-test" in _verdict(r.output)


def test_upload_cli_passes_force_and_no_sync_and_renders_the_new_fields(roots, monkeypatch):
    from mlverify import cli_submit
    from mlverify.submit.actions import UploadOutcome
    from mlverify.submit.platforms import UploadResult
    from mlverify.submit.schema import LedgerRow

    seen: dict = {}

    def fake_upload(dataset, submission_id, **kw):
        seen.update(kw)
        row = LedgerRow(
            event="uploaded",
            ts="2026-09-28T08:00:00.000Z",
            submission_id=submission_id,
            at="2026-09-28T08:00:00.000Z",
            source="mlverify",
            platform_ref="7",
            message=submission_id,
            confirmed=True,
            profile_sha256="p" * 64,
            reason=kw["force"],
        )
        if kw["no_sync"]:
            return UploadOutcome(row, UploadResult(True, "7", "ok"), None, sync="skipped")
        return UploadOutcome(row, UploadResult(True, "7", "ok"), None, sync="ok", bound=2)

    monkeypatch.setattr(cli_submit, "upload", fake_upload)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "shared")
    base = ["submit", "upload", "--dataset", "beach-test", "--id", "S1"]
    r = runner.invoke(app, [*base, "--force", "scorer was down"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=OK" in v and "forced=true" in v
    assert "sync=ok" in v and "bound=2" in v and "ledger=shared" in v
    assert seen["force"] == "scorer was down" and seen["no_sync"] is False
    r = runner.invoke(app, [*base, "--no-sync"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "sync=skipped" in v and "bound=0" in v
    assert "forced" not in v and "--no-sync" in r.output


def test_upload_cli_prints_cli_warnings_and_the_upgrade_hint(roots, monkeypatch):
    """spec 2026-10-30 §4.2: ``cli_warnings=`` always; > 0 WARNs; a line that says outdated adds
    the upgrade hint; the warning lines are printed as ``cli_warning:``."""
    from mlverify import cli_submit
    from mlverify.cli_submit import OUTDATED_HINT
    from mlverify.submit.actions import UploadOutcome
    from mlverify.submit.platforms import UploadResult

    warnings: list[tuple[str, ...]] = [(OUTDATED_WARNING,)]

    def fake_upload(dataset, submission_id, **_):
        row = LedgerRow(
            event="uploaded",
            ts="2026-10-30T08:00:00.000Z",
            submission_id=submission_id,
            at="2026-10-30T08:00:00.000Z",
            source="mlverify",
            platform_ref="7",
            message=submission_id,
            confirmed=True,
            profile_sha256="p" * 64,
        )
        return UploadOutcome(row, UploadResult(True, "7", "ok"), None, cli_warnings=warnings[0])

    monkeypatch.setattr(cli_submit, "upload", fake_upload)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    base = ["submit", "upload", "--dataset", "beach-test", "--id", "S1"]
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "cli_warnings=1" in v, r.output
    assert f"cli_warning: {OUTDATED_WARNING}" in r.output and OUTDATED_HINT in r.output
    warnings[0] = ("Warning: maintenance tonight", "Warning: rate limited")
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "cli_warnings=2" in v, r.output
    assert "cli_warning: Warning: rate limited" in r.output and OUTDATED_HINT not in r.output
    warnings[0] = ()
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=OK" in v and "cli_warnings=0" in v, r.output
    # the VERDICT's "cli_warnings=0" is not a human line; no line may start with "cli_warning:"
    assert not [x for x in r.output.splitlines() if x.startswith("cli_warning:")], r.output
    assert OUTDATED_HINT not in r.output


def test_cli_warning_lines_name_each_line_and_hint_once_at_the_end():
    from mlverify.cli_submit import OUTDATED_HINT, cli_warning_lines

    assert cli_warning_lines(()) == []
    assert cli_warning_lines(("Warning: a",)) == ["cli_warning: Warning: a"]
    lines = cli_warning_lines(("Warning: Outdated kaggle", "Warning: this is OUTDATED too"))
    assert lines == [
        "cli_warning: Warning: Outdated kaggle",
        "cli_warning: Warning: this is OUTDATED too",
        OUTDATED_HINT,
    ]
    assert OUTDATED_HINT == (
        "the platform CLI says it is outdated; upgrade the CLI that kaggle_command runs"
    )


def test_upload_cli_refuses_an_empty_force_reason(roots):
    r = runner.invoke(
        app, ["submit", "upload", "--dataset", "beach-test", "--id", "S1", "--force", ""]
    )
    v = _verdict(r.output)
    assert r.exit_code == 1 and "status=FAIL" in v and "invalid: --force needs a reason" in v


def test_record_cli_warns_on_an_id_already_uploaded(pair):
    from mlverify.core.time import utc_now

    _ready(pair)
    assert _stage("S1", "good", "good.test").exit_code == 0
    at = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    args = ["submit", "record", "--dataset", "beach-test", "--id", "S1", "--tz", "utc", "--at", at]
    r = runner.invoke(app, args)
    assert r.exit_code == 0 and "already_uploaded" not in _verdict(r.output)
    assert "ledger=configs" in _verdict(r.output)
    r = runner.invoke(app, args)
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "already_uploaded=1" in v
    assert "quota_overflow" not in v and "already_uploaded: S1 was uploaded 1 time(s)" in r.output


def _best_board(roots, *rows, **over):
    """A manual ``best`` board for beach-test with ``rows`` in its configs ledger."""
    profile = PlatformProfile(
        **{
            **dict(
                dataset="beach-test",
                eval_dataset=EVAL,
                plan_id="fixed-v1",
                sealed_subset="holdout",
                platform="manual",
                board_rule="best",
                metric="accuracy",
                writer="scores_csv",
                final_slots=2,
                created_at=STAMP,
            ),
            **over,
        }
    )
    return profile, seed_ledger(roots, profile, *rows)


def test_select_cli_verdict_json_and_blanks(roots):
    profile, paths = _best_board(
        roots,
        staged_row("S1"),
        staged_row("S2"),
        uploaded_row("S1", stamp()),
        uploaded_row("S2", stamp()),
    )
    base = ["submit", "select", "--dataset", "beach-test"]
    r = runner.invoke(app, [*base, "--record", " S1 , S2 ,"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selected=2" in v and "written=true" in v
    assert "selection=ok" in v and "ledger=configs" in v and "dataset=beach-test" in v
    r = runner.invoke(app, [*base, "--record", "S2,S1", "--json"])
    doc = _json(r)
    assert r.exit_code == 0 and doc["status"] == "OK", r.output
    assert doc["fields"]["written"] is False and doc["result"]["chosen"] == ["S1", "S2"]
    assert doc["result"]["event"] == "selected" and doc["result"]["selection"]["words"] == "ok"
    assert set(doc["result"]["selection"]) == {
        "chosen",
        "recorded_at",
        "words",
        "expected",
        "final",
        "due_at",
        "resolved",
    }
    r = runner.invoke(app, [*base, "--record", "S1", "--message", "web"])
    v = _verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v and "selection=slots" in v, r.output
    assert "selected=1" in v and "written=true" in v
    assert "selection: 1 recorded, 2 expected (slots=2)" in r.output
    dump_yaml_model(profile.model_copy(update={"ledger": "shared"}), paths.submit_yaml)
    r = runner.invoke(app, [*base, "--record", "S1"])
    v = _verdict(r.output)
    assert r.exit_code == 1 and "not_adopted:" in v and "dataset=beach-test" in v, r.output


def test_select_cli_failure_keeps_the_dataset_and_writes_nothing(roots):
    _, paths = _best_board(roots, staged_row("S1"))
    before = paths.configs_submissions_log.read_bytes()
    base = ["submit", "select", "--dataset", "beach-test"]
    r = runner.invoke(app, [*base, "--record", "S1", "--json"])
    doc = _json(r)
    assert r.exit_code == 1 and doc["status"] == "FAIL", r.output
    assert "not_uploaded:" in doc["fields"]["reason"]
    assert doc["fields"]["id"] == "S1" and doc["fields"]["dataset"] == "beach-test"
    r = runner.invoke(app, [*base, "--record", " , ,"])
    v = _verdict(r.output)
    assert r.exit_code == 1 and "invalid: --record needs at least one id" in v, r.output
    r = runner.invoke(app, [*base, "--record", ""])  # given, and empty: not the same as absent
    assert r.exit_code == 1 and "invalid: --record needs at least one id" in _verdict(r.output)
    assert paths.configs_submissions_log.read_bytes() == before


def test_select_cli_none_and_ref_entries(roots):
    _, paths = _best_board(
        roots, staged_row("S1"), uploaded_row("S1", stamp(), ref="11"), final_slots=1
    )
    base = ["submit", "select", "--dataset", "beach-test"]
    r = runner.invoke(app, [*base, "--none"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selected=0" in v and "selection=unticked" in v
    assert "written=true" in v and "dataset=beach-test" in v
    r = runner.invoke(app, [*base, "--none", "--json"])
    doc = _json(r)
    assert doc["fields"]["written"] is False and doc["result"]["chosen"] == []
    assert doc["result"]["selection"]["resolved"] == [] and doc["result"]["event"] == "selected"
    r = runner.invoke(app, [*base, "--record", "S1 @ 11", "--json"])
    doc, v = _json(r), _verdict(r.output)
    assert r.exit_code == 0 and doc["status"] == "OK", r.output
    assert doc["result"]["chosen"] == ["S1@11"] and doc["result"]["selection"]["resolved"] == ["S1"]
    assert "selected=1" in v and "selection=ok" in v and "written=true" in v
    size = paths.configs_submissions_log.stat().st_size
    for args in (["--record", "S1", "--none"], []):
        r = runner.invoke(app, [*base, *args])
        v = _verdict(r.output)
        assert r.exit_code == 1 and "status=FAIL" in v, r.output
        assert "invalid: give exactly one of --record and --none" in v and "dataset=beach-test" in v
    r = runner.invoke(app, [*base, "--record", "S1@12"])
    assert r.exit_code == 1 and "not_found:" in _verdict(r.output), r.output
    assert paths.configs_submissions_log.stat().st_size == size


def test_select_cli_prints_the_note_for_an_owned_foreign_ref(roots):
    at = stamp()
    near = stamp(parse_stamp(at) + timedelta(minutes=1))
    _best_board(
        roots,
        staged_row("S1"),
        uploaded_row("S1", at),
        foreign_row("k9", near),
        scored_row("S1", at=near, ref="k9"),
        final_slots=1,
    )
    base = ["submit", "select", "--dataset", "beach-test"]
    r = runner.invoke(app, [*base, "--record", "foreign:k9"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "note: foreign:k9 is S1's upload; it is read as S1" in r.output
    assert "selection=ok" in v and "selected=1" in v and "note:" not in v
    r = runner.invoke(app, [*base, "--record", "foreign:k9", "--json"])  # the note is a human line
    doc = _json(r)
    assert doc["result"]["chosen"] == ["foreign:k9"] and "note:" not in r.output
    assert doc["result"]["selection"]["resolved"] == ["S1"] and doc["fields"]["written"] is False


def _scored_row(sid: str, public: float) -> LedgerRow:
    return LedgerRow(event="scored", ts=stamp(), submission_id=sid, public=public, source="manual")


def test_status_cli_prints_selected_and_selection_and_warns(roots):
    """spec 2026-10-30 §3.5: status always prints selected= and selection=; a missing selection
    WARNs, a recorded one that fits does not. R1: it never prints cli_warnings=."""
    _, paths = _best_board(
        roots,
        staged_row("S1"),
        uploaded_row("S1", stamp()),
        _scored_row("S1", 0.5),
        final_slots=1,
        quota=Quota(per_day=5),
        deadline=stamp(utc_now() + timedelta(hours=30)),
        selection_warn_hours=100,
    )
    base = ["submit", "status", "--dataset", "beach-test"]
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=WARN" in v and "selected=none" in v and "selection=missing" in v
    assert "selection: missing (deadline " in r.output and "cli_warnings" not in v  # R1
    r = runner.invoke(app, [*base, "--json"])
    doc = _json(r)
    assert set(doc["result"]["selection"]) == {
        "chosen",
        "recorded_at",
        "words",
        "expected",
        "final",
        "due_at",
        "resolved",
    }
    assert doc["result"]["selection"]["words"] == "missing"
    SubmissionLedger(paths.configs_submissions_log).append(selected_row(["S1"]))
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selected=1" in v and "selection=ok" in v
    assert "selection:" not in r.output


def test_status_cli_after_none_prints_selected_0_and_unticked(roots):
    """spec 2026-11-01 §3.5: an empty selection counts as 0 entries, says ``unticked`` and does
    not WARN by itself; ``--json`` carries ``resolved: []``."""
    _best_board(
        roots,
        staged_row("S1"),
        uploaded_row("S1", stamp()),
        _scored_row("S1", 0.5),
        selected_row([]),
        final_slots=1,
        quota=Quota(per_day=5),
    )
    base = ["submit", "status", "--dataset", "beach-test"]
    r = runner.invoke(app, base)
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selected=0" in v and "selection=unticked" in v
    r = runner.invoke(app, [*base, "--json"])
    doc = _json(r)
    assert doc["result"]["selection"]["resolved"] == []


def test_status_cli_on_a_last_board_never_warns_about_the_selection(roots):
    _best_board(
        roots,
        staged_row("S1"),
        uploaded_row("S1", stamp()),
        _scored_row("S1", 0.5),
        board_rule="last",
        quota=Quota(per_day=5),
        deadline=stamp(utc_now() + timedelta(hours=30)),
        selection_warn_hours=100,
    )
    r = runner.invoke(app, ["submit", "status", "--dataset", "beach-test"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selected=none" in v and "selection=none" in v


def test_final_and_report_cli_render_the_selection(roots, monkeypatch):
    from mlverify import cli_submit
    from mlverify.submit.final import FinalResult, next_step_hint
    from mlverify.submit.report import ReportRow

    profile, _ = _best_board(roots)
    result = FinalResult(
        final_row(["S1"], 1),
        ["S1"],
        [],
        None,
        [],
        True,
        selection="differs",
        recorded=["S2"],
        next_step=next_step_hint(profile, ["S1"]),
    )
    rows = [
        ReportRow(
            "S1", STAMP, "candidate", 0.8, None, None, None, None, errored=True, selected=True
        )
    ]
    # the fakes have no ledger behind them for the VERDICT's ledger= to read
    monkeypatch.setattr(cli_submit, "final", lambda *a, **k: result)
    monkeypatch.setattr(cli_submit, "report", lambda *a, **k: rows)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    r_final = runner.invoke(app, ["submit", "final", "--dataset", "beach-test"])
    v_final = _verdict(r_final.output)
    assert r_final.exit_code == 0, r_final.output
    assert "status=WARN" in v_final and "selection=differs" in v_final
    assert (
        "selection: final chose S1; recorded S2 (not selected: S1; selected, not final: S2)"
        in r_final.output
    )
    assert (
        "next: select S1 on the platform, then: mlverify submit select --dataset beach-test "
        "--record S1" in r_final.output
    )
    r_report = runner.invoke(app, ["submit", "report", "--dataset", "beach-test"])
    assert r_report.exit_code == 0, r_report.output
    assert next(x for x in r_report.output.splitlines() if " S1 " in x).endswith(
        " errored selected"
    )
    r_report = runner.invoke(app, ["submit", "report", "--dataset", "beach-test", "--json"])
    assert _json(r_report)["result"]["rows"][0]["selected"] is True


def test_final_cli_says_nothing_ticked(roots, monkeypatch):
    from mlverify import cli_submit
    from mlverify.submit.final import FinalResult, next_step_hint

    profile, _ = _best_board(roots)
    result = FinalResult(
        final_row(["S1"], 1),
        ["S1"],
        [],
        None,
        [],
        True,
        selection="differs",
        recorded=[],
        resolved=[],
        recorded_at=STAMP,
        next_step=next_step_hint(profile, ["S1"]),
    )
    monkeypatch.setattr(cli_submit, "final", lambda *a, **k: result)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=WARN" in v and "selection=differs" in v
    assert (
        f"selection: final chose S1; nothing ticked (recorded {STAMP}): "
        "the platform picks by its own rule"
    ) in r.output
    assert "recorded -" not in r.output  # not the two-sided sentence


def test_final_cli_diffs_the_resolved_labels_and_prints_the_recorded_entries(roots, monkeypatch):
    from mlverify import cli_submit
    from mlverify.submit.final import FinalResult

    _best_board(roots)
    result = FinalResult(
        final_row(["S1", "S3"], 2),
        ["S1", "S3"],
        [],
        None,
        [],
        True,
        selection="differs",
        recorded=["S1@7", "S2"],
        resolved=["S1", "S2"],
        recorded_at=STAMP,
    )
    monkeypatch.setattr(cli_submit, "final", lambda *a, **k: result)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test"])
    assert r.exit_code == 0, r.output
    assert (
        "selection: final chose S1,S3; recorded S1@7,S2 "
        "(not selected: S3; selected, not final: S2)" in r.output
    )


def test_final_cli_without_a_differing_selection_has_no_selection_field(roots, monkeypatch):
    from mlverify import cli_submit
    from mlverify.submit.final import FinalResult, next_step_hint

    profile, _ = _best_board(roots)
    result = FinalResult(
        final_row(["S1"], 1), ["S1"], [], None, [], True, next_step=next_step_hint(profile, ["S1"])
    )
    monkeypatch.setattr(cli_submit, "final", lambda *a, **k: result)
    monkeypatch.setattr(cli_submit, "ledger_mode", lambda *a, **k: "configs")
    r = runner.invoke(app, ["submit", "final", "--dataset", "beach-test"])
    v = _verdict(r.output)
    assert r.exit_code == 0, r.output
    assert "status=OK" in v and "selection=" not in v and "selection:" not in r.output
    assert "next: select S1 on the platform" in r.output


def test_stage_refuses_a_failed_candidate_as_baseline_cli(pair):
    _ready(pair, bad_claim=True)
    r = _stage("S2", "bad", "bad.test", "--kind", "baseline", "--reason", "anchor")
    v = _verdict(r.output)
    assert r.exit_code == 1 and "status=FAIL" in v and "failed_candidate:" in v
