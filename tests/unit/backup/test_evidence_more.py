import shutil

import pytest
from typer.testing import CliRunner

from backup_fixtures import make_fusion
from mlverify.backup.evidence import Collector, build_manifest
from mlverify.backup.ledger import BackupLedger
from mlverify.backup.manifest import load_manifest
from mlverify.cli import app
from mlverify.core.errors import ValidationFailed
from mlverify.core.legacy import COMMAND_LOG_GLOBS
from mlverify.core.paths import DatasetPaths, logs_dir
from submit_fixtures import EVAL, TEST


def _paths(world, name):
    return DatasetPaths.resolve(name, data_root=world.roots.data, configs_root=world.roots.configs)


def _roles(entries):
    out = {}
    for e in entries:
        out.setdefault(e.role, []).append(e.path)
    return out


def test_walk_judgement(world):
    col = Collector(world.roots.data, world.roots.configs)
    col.walk_judgement(_paths(world, EVAL), "p-good", "judgement:p-good")
    roles = _roles(col.files_of())
    assert roles["prereg"] == [f"datasets/{EVAL}/prereg/p-good.yaml"]
    assert roles["prereg_log"] == [f"datasets/{EVAL}/prereg.log.jsonl"]
    assert sorted(roles["run_card"]) == ["runs/bad/run.yaml", "runs/good/run.yaml"]
    with pytest.raises(ValidationFailed, match="not_found"):
        col.walk_judgement(_paths(world, EVAL), "p-none", "judgement:p-none")


def test_walk_submission(world):
    col = Collector(world.roots.data, world.roots.configs)
    col.walk_submission(_paths(world, TEST), "S1", "submission:S1")
    roles = _roles(col.files_of())
    assert roles["submit_profile"] == [f"datasets/{TEST}/submit.yaml"]
    assert roles["submissions_log"] == [f"datasets/{TEST}/submissions.jsonl"]
    assert roles["stage"] == [f"submit/{TEST}/S1/stage.json"]
    assert roles["artifact"] == [f"submit/{TEST}/S1/submission.csv"]
    assert sorted(roles["run_card"]) == [
        "runs/bad/run.yaml",
        "runs/good.test/run.yaml",
        "runs/good/run.yaml",
    ]
    assert roles["prereg"] == [f"datasets/{EVAL}/prereg/p-good.yaml"]
    assert sorted(roles["dataset_card"]) == [
        f"datasets/{TEST}/dataset.yaml",
        f"datasets/{EVAL}/dataset.yaml",
    ]
    assert f"datasets/{TEST}/splits/all-v1.json" in roles["plan"]
    assert "logs" not in roles
    with pytest.raises(ValidationFailed, match="not_found"):
        col.walk_submission(_paths(world, TEST), "S9", "submission:S9")


def test_walk_all_on_eval_and_test_datasets(world):
    make_fusion(world)
    (logs_dir(world.roots.data)).mkdir(parents=True, exist_ok=True)
    (logs_dir(world.roots.data) / "mlverify-2026-09-06.jsonl").write_text(
        '{"ts": "2026-09-06T00:00:00.000Z"}\n', encoding="utf-8"
    )
    col = Collector(world.roots.data, world.roots.configs)
    col.walk_all(_paths(world, EVAL))
    roles = _roles(col.files_of())
    assert sorted(roles["run_card"]) == [
        "runs/bad/run.yaml",
        "runs/fx/run.yaml",
        "runs/good/run.yaml",
    ]
    assert sorted(roles["prereg"]) == [
        f"datasets/{EVAL}/prereg/p-bad.yaml",
        f"datasets/{EVAL}/prereg/p-good.yaml",
    ]
    assert roles["samples"] == [f"datasets/{EVAL}/samples.jsonl"]
    assert roles["logs"] == ["logs/mlverify-2026-09-06.jsonl"]
    assert all(e.for_ == ["all"] for e in col.files_of())
    col2 = Collector(world.roots.data, world.roots.configs)
    col2.walk_all(_paths(world, TEST))
    roles2 = _roles(col2.files_of())
    assert roles2["stage"] == [f"submit/{TEST}/S1/stage.json"]
    assert (
        "runs/good.test/run.yaml" in roles2["run_card"]
        and "runs/good/run.yaml" in roles2["run_card"]
    )


def test_walk_all_steps_over_a_dangling_reference(world):
    shutil.rmtree(world.roots.data / "runs" / "bad")  # both judgements name it
    col = Collector(world.roots.data, world.roots.configs)
    col.walk_all(_paths(world, EVAL))
    assert _roles(col.files_of())["run_card"] == ["runs/good/run.yaml"]
    assert sorted(s.split(": ", 1)[0] for s in col.skipped) == [
        "judgement:p-bad",
        "judgement:p-good",
    ]
    assert all("not_found" in s for s in col.skipped)
    res = build_manifest(
        EVAL, "all", manifest_id="a1", data_root=world.roots.data, configs_root=world.roots.configs
    )
    assert len(res.skipped) == 2 and res.missing == []
    r = CliRunner().invoke(app, ["backup", "manifest", "--dataset", EVAL, "--conclusion", "all"])
    v = next(line for line in r.output.splitlines() if line.startswith("VERDICT "))
    assert r.exit_code == 0 and "status=WARN" in v and "skipped=2" in v


def test_build_manifest_writes_file_and_ledger_row(world):
    res = build_manifest(
        "beach-test", "submission:S1", data_root=world.roots.data, configs_root=world.roots.configs
    )
    assert res.manifest.manifest_id.startswith("submission-S1-") and res.path.is_file()
    assert res.missing == [] and res.unlisted == []
    loaded = load_manifest(_paths(world, TEST), res.manifest.manifest_id)
    assert loaded == res.manifest and loaded.conclusion == "submission:S1"
    row = BackupLedger(_paths(world, TEST).backup_log).rows[-1]
    assert row.event == "manifest" and row.files == len(loaded.files) and row.remote_copies == 1
    assert row.bytes_by_tier["1"] > 0 and row.bytes_by_tier["3"] > 0
    with pytest.raises(ValidationFailed, match="exists"):
        build_manifest(
            "beach-test",
            "submission:S1",
            manifest_id=res.manifest.manifest_id,
            data_root=world.roots.data,
            configs_root=world.roots.configs,
        )
    with pytest.raises(ValidationFailed, match="belongs to dataset"):
        build_manifest(
            "beach-test", "run:good", data_root=world.roots.data, configs_root=world.roots.configs
        )
    with pytest.raises(ValidationFailed, match="not_found"):
        build_manifest("nope", "all", data_root=world.roots.data, configs_root=world.roots.configs)


def test_backup_collects_command_logs_under_both_names(world):
    logs = logs_dir(world.roots.data)
    logs.mkdir(parents=True, exist_ok=True)
    # one day's log under each name the table lists (the old and the new spelling)
    names = [pattern.replace("*", "2026-11-20") for pattern in COMMAND_LOG_GLOBS]
    assert len(set(names)) == 2
    for name in names:
        (logs / name).write_bytes(b'{"ts": "2026-11-20T00:00:00.000Z"}\n')
    col = Collector(world.roots.data, world.roots.configs)

    col.walk_all(_paths(world, EVAL))

    assert _roles(col.files_of())["logs"] == sorted(f"logs/{name}" for name in names)
