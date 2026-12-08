from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mlverify.core.config import dump_yaml_model
from mlverify.core.errors import ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths
from mlverify.data.dataset import Dataset
from mlverify.data.schema import DatasetCard, Sample, SourceInfo, View
from mlverify.provenance import strategy
from mlverify.provenance.diff import DatasetDiffSpec, create_dataset_diff
from mlverify.provenance.graph import build_graph, entity_id
from performance.provenance import adaptive_benchmark as bench
from performance.provenance import calibrate_adaptive as calibration
from performance.provenance import production_benchmark, real_validation, workloads
from performance.provenance.workloads import Scenario, build_scenario, scenario_matrix

from .test_adaptive_evaluation import benchmark_rows, publish_v1_and_v2


def test_scenario_matrix_is_complete_deterministic_and_disjoint():
    calibration = scenario_matrix(seeds=(20260913, 20260914))
    heldout = scenario_matrix(seeds=(20261001, 20261002))
    assert len(calibration) == 108
    assert {s.entities for s in calibration} == {1_000, 10_000, 100_000}
    assert {s.change_ratio for s in calibration} == {
        0,
        0.001,
        0.01,
        0.05,
        0.10,
        0.25,
        0.50,
        0.90,
        1.0,
    }
    assert {s.topology for s in calibration} == {"chain", "branched"}
    assert calibration == scenario_matrix(seeds=(20260913, 20260914))
    assert not {s.scenario_hash for s in calibration} & {s.scenario_hash for s in heldout}
    assert len({s.scenario_id for s in calibration}) == len(calibration)
    assert all(s.repetitions == (7 if s.entities <= 10_000 else 3) for s in calibration)


@pytest.mark.parametrize("target", [False, True])
def test_streamed_synthetic_dataset_is_byte_identical_to_materialized_writer(tmp_path, target):
    count = 11
    changed = {0, 4, 10}
    revision = 2
    seed = 20260913
    created_at = "2026-09-14T00:00:00Z"
    name = "synthetic-target" if target else "synthetic-source"
    streamed_paths = DatasetPaths.resolve(
        name,
        data_root=tmp_path / "streamed-data",
        configs_root=tmp_path / "streamed-configs",
    )
    materialized_paths = DatasetPaths.resolve(
        name,
        data_root=tmp_path / "materialized-data",
        configs_root=tmp_path / "materialized-configs",
    )
    card = DatasetCard(
        name=name,
        task="cls",
        image_root=f"raw/{name}",
        source=SourceInfo(
            importer="synthetic",
            importer_version="1",
            raw_path="opaque",
            raw_hash="0" * 64,
            license="synthetic",
            url="",
            downloaded_at=created_at,
        ),
        created_at=created_at,
        sample_count=count,
        samples_hash="0" * 64,
    )
    samples = [
        Sample(
            sample_id=f"delta-{index:08d}",
            views=[View(path=f"opaque/{index}.png")],
            label_source="none",
            group=f"changed-{index}" if target and index in changed else f"g-{index % 8}",
            meta={"display": revision, "seed": seed},
        )
        for index in range(count)
    ]
    reference = Dataset.from_parts(card, samples)
    reference.save(materialized_paths)

    streamed = workloads._write_synthetic_dataset(
        streamed_paths,
        card,
        count=count,
        revision=revision,
        seed=seed,
        changed=changed if target else frozenset(),
    )

    assert streamed == reference.card
    assert (
        streamed_paths.samples_jsonl.read_bytes() == materialized_paths.samples_jsonl.read_bytes()
    )
    assert streamed_paths.card_yaml.read_bytes() == materialized_paths.card_yaml.read_bytes()
    assert (
        Dataset.load(
            name,
            data_root=streamed_paths.data_root,
            configs_root=streamed_paths.configs_root,
        ).samples
        == reference.samples
    )


def test_streamed_history_diff_is_byte_identical_to_production_artifact(tmp_path, monkeypatch):
    created_at = "2026-09-14T00:00:00Z"
    monkeypatch.setattr("mlverify.artifact.writer.stamp", lambda: created_at)

    def build_pair(root):
        data, configs = root / "data", root / "configs"
        for name, revision in (("synthetic-a", 0), ("synthetic-b", 1)):
            card = DatasetCard(
                name=name,
                task="cls",
                image_root=f"raw/{name}",
                source=SourceInfo(
                    importer="synthetic",
                    importer_version="1",
                    raw_path="opaque",
                    raw_hash="0" * 64,
                    license="synthetic",
                    url="",
                    downloaded_at=created_at,
                ),
                created_at=created_at,
                sample_count=7,
                samples_hash="0" * 64,
            )
            workloads._write_synthetic_dataset(
                DatasetPaths.resolve(name, data_root=data, configs_root=configs),
                card,
                count=7,
                revision=revision,
                seed=20260913,
                changed=frozenset(),
            )
        return data, configs

    production_data, production_configs = build_pair(tmp_path / "production")
    streamed_data, streamed_configs = build_pair(tmp_path / "streamed")
    production = create_dataset_diff(
        DatasetDiffSpec(
            from_dataset="synthetic-a",
            to_dataset="synthetic-b",
            artifact_id="history-0",
            data_root=production_data,
            configs_root=production_configs,
        )
    )

    def reject_theoretical_rebuild(*args, **kwargs):
        raise AssertionError("history diff must read the files it is evidencing")

    monkeypatch.setattr(workloads, "_synthetic_sample", reject_theoretical_rebuild)
    streamed = workloads._write_synthetic_history_diff(
        streamed_data,
        streamed_configs,
        "synthetic-a",
        "synthetic-b",
        "history-0",
        count=7,
    )

    production_files = {
        path.relative_to(production.artifact_dir).as_posix(): path.read_bytes()
        for path in production.artifact_dir.rglob("*")
        if path.is_file()
    }
    streamed_files = {
        path.relative_to(streamed).as_posix(): path.read_bytes()
        for path in streamed.rglob("*")
        if path.is_file()
    }
    assert streamed_files == production_files


def test_streamed_history_diff_rejects_reordered_rows_before_claiming_artifact(tmp_path):
    data, configs = tmp_path / "data", tmp_path / "configs"
    cards = {}
    for name, revision in (("synthetic-a", 0), ("synthetic-b", 1)):
        card = DatasetCard(
            name=name,
            task="cls",
            image_root=f"raw/{name}",
            source=SourceInfo(
                importer="synthetic",
                importer_version="1",
                raw_path="opaque",
                raw_hash="0" * 64,
                license="synthetic",
                url="",
                downloaded_at="2026-09-14T00:00:00Z",
            ),
            created_at="2026-09-14T00:00:00Z",
            sample_count=3,
            samples_hash="0" * 64,
        )
        paths = DatasetPaths.resolve(name, data_root=data, configs_root=configs)
        cards[name] = workloads._write_synthetic_dataset(
            paths,
            card,
            count=3,
            revision=revision,
            seed=20260913,
            changed=frozenset(),
        )
    before_paths = DatasetPaths.resolve("synthetic-a", data_root=data, configs_root=configs)
    rows = before_paths.samples_jsonl.read_bytes().splitlines(keepends=True)
    before_paths.samples_jsonl.write_bytes(b"".join([rows[1], rows[0], rows[2]]))
    dump_yaml_model(
        cards["synthetic-a"].model_copy(
            update={"samples_hash": sha256_file(before_paths.samples_jsonl)}
        ),
        before_paths.card_yaml,
    )

    with pytest.raises(ValidationFailed, match="must align"):
        workloads._write_synthetic_history_diff(
            data,
            configs,
            "synthetic-a",
            "synthetic-b",
            "history-bad",
            count=3,
        )
    assert not (data / "artifacts" / "dataset_diff" / "history-bad").exists()


@pytest.mark.parametrize("ident", ["../escape", "nested/history", r"nested\history"])
def test_streamed_history_diff_rejects_unsafe_id_before_filesystem_writes(tmp_path, ident):
    data = tmp_path / "data"
    data.mkdir()
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))

    with pytest.raises(ValidationFailed, match="invalid name"):
        workloads._write_synthetic_history_diff(
            data,
            tmp_path / "configs",
            "synthetic-a",
            "synthetic-b",
            ident,
            count=3,
        )

    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")) == before
    assert not (tmp_path / "escape").exists()
    assert not (data / "artifacts").exists()


def test_matrix_releases_each_scenario_fixture_before_building_the_next(tmp_path, monkeypatch):
    from types import SimpleNamespace

    scenarios = [Scenario(40, ratio, "chain", 20260913) for ratio in (0, 0.5)]
    fixture_roots = []
    calls = []
    runtime = object()

    def build(root, scenario):
        assert all(not previous.exists() for previous in fixture_roots)
        root.mkdir(parents=True)
        (root / "fixture.json").write_text("{}\n", encoding="utf-8", newline="\n")
        fixture_roots.append(root)
        return SimpleNamespace(root=root, scenario=scenario)

    def run(workload, method, *, repetitions, pg_runtime, policy_id=None, policy_sha256=None):
        assert (workload.root / "fixture.json").is_file()
        assert repetitions == 2 and pg_runtime is runtime
        row = {"scenario_id": workload.scenario.scenario_id, "method": method}
        calls.append(row)
        return SimpleNamespace(to_dict=lambda: row)

    monkeypatch.setattr(bench, "build_scenario", build)
    monkeypatch.setattr(bench, "run_method", run)
    monkeypatch.setattr(bench, "prepare_policy_workload", lambda workload, *args: workload)
    rows = bench.run_matrix(
        tmp_path,
        scenarios,
        repetitions=2,
        pg_runtime=runtime,
        policy=SimpleNamespace(id="unit-policy"),
        evidence=object(),
        policy_sha256="a" * 64,
    )

    assert (
        rows
        == calls
        == [
            {"scenario_id": scenario.scenario_id, "method": method}
            for scenario in scenarios
            for method in bench.METHODS
        ]
    )
    assert len(fixture_roots) == 2
    assert all(not root.exists() for root in fixture_roots)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("topology", ["chain", "branched"])
def test_workload_is_canonical_exact_size_and_seeded(tmp_path, topology):
    spec = Scenario(entities=40, change_ratio=0.5, topology=topology, seed=20260913)
    first = build_scenario(tmp_path / "first", spec)
    second = build_scenario(tmp_path / "second", spec)
    other = build_scenario(tmp_path / "other", replace(spec, seed=20260914))
    before = build_graph(first.data, first.configs)
    assert len(before.entities) == spec.entities
    assert not before.gaps
    assert not any(e.broken_reason for e in before.entities.values())
    assert first.workload_hash == second.workload_hash
    assert first.workload_hash != other.workload_hash
    assert first.changed_samples == round(first.sample_entities * spec.change_ratio)
    assert first.sample_entities == len(
        {
            e.attributes["sample_id"]
            for e in before.entities.values()
            if e.entity_type == "sample" and e.dataset_version_id == first.source_id
        }
    )
    assert first.expected.normalized() == second.expected.normalized()
    assert len(first.expected.changes) > len(before.changes)


def test_six_exact_methods():
    assert bench.METHODS == (
        "canonical_full",
        "sqlite_full",
        "sqlite_incremental",
        "postgres_full",
        "postgres_incremental",
        "postgres_adaptive",
    )


def test_exact_graph_comparison_is_fieldwise_and_detects_late_mismatch(tmp_path):
    first = build_scenario(tmp_path / "first", Scenario(40, 0.5, "chain", 20260913))
    second = build_scenario(tmp_path / "second", Scenario(40, 0.5, "chain", 20260913))
    assert bench.graphs_equal_exact(first.expected, second.expected)
    last = sorted(second.expected.entities)[-1]
    second.expected.entities[last] = second.expected.entities[last].model_copy(
        update={"broken_reason": "late-mismatch"}
    )
    assert not bench.graphs_equal_exact(first.expected, second.expected)


def test_checkpoint_is_write_once_manifest_last_and_fail_closed(tmp_path):
    contract = {
        "schema_version": 1,
        "matrix": [{"scenario_hash": "a" * 64}],
        "methods": ["postgres_full"],
        "policy_sha256": "b" * 64,
        "environment_fingerprint": "c" * 64,
        "mlverify_commit": "d" * 40,
    }
    store = bench.CheckpointStore(tmp_path / "work", contract)
    store.initialize()
    key = bench.SpoolKey("a" * 64, "postgres_full", "sample", 0)
    payload = {"status": "ok", "samples": [{"maintenance_ms": 1.0}]}
    store.write(key, payload)
    record = store.record_path(key)
    assert sorted(path.name for path in record.iterdir()) == ["manifest.json", "payload.json"]
    assert record.stat().st_mtime_ns >= (record / "manifest.json").stat().st_mtime_ns
    assert store.read(key) == payload
    with pytest.raises(ValueError, match="write-once"):
        store.write(key, payload)
    with pytest.raises(ValueError, match="checkpoint contract mismatch"):
        bench.CheckpointStore(
            tmp_path / "work", {**contract, "mlverify_commit": "e" * 40}
        ).initialize()


@pytest.mark.parametrize(
    "field,value",
    [
        ("mlverify_commit", "e" * 40),
        ("environment_fingerprint", "e" * 64),
        ("policy_sha256", "e" * 64),
        ("matrix", [{"scenario_hash": "f" * 64}]),
    ],
)
def test_checkpoint_resume_rejects_identity_drift(tmp_path, field, value):
    contract = {
        "schema_version": 1,
        "matrix": [{"scenario_hash": "a" * 64}],
        "methods": ["postgres_full"],
        "policy_sha256": "b" * 64,
        "environment_fingerprint": "c" * 64,
        "mlverify_commit": "d" * 40,
    }
    bench.CheckpointStore(tmp_path, contract).initialize()
    with pytest.raises(ValueError, match="checkpoint contract mismatch"):
        bench.CheckpointStore(tmp_path, {**contract, field: value}).initialize()


def test_relevant_source_snapshot_tracks_paths_and_dirty_content_but_not_docs(tmp_path):
    relevant = (
        tmp_path / "src/mlverify/provenance/backend.py",
        tmp_path / "src/mlverify/data/dataset.py",
        tmp_path / "src/mlverify/core/config.py",
        tmp_path / "src/mlverify/measure/schema.py",
        tmp_path / "src/mlverify/artifact/store.py",
        tmp_path / "tests/performance/provenance/adaptive_benchmark.py",
        tmp_path / "pyproject.toml",
        tmp_path / "uv.lock",
    )
    for index, path in enumerate(relevant):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"value = {index}\n", encoding="utf-8", newline="\n")

    first = bench._source_tree_snapshot(tmp_path)
    assert [row["path"] for row in first["files"]] == sorted(
        path.relative_to(tmp_path).as_posix() for path in relevant
    )

    docs = tmp_path / "docs/benchmarks/evidence.json"
    docs.parent.mkdir(parents=True)
    docs.write_text("unrelated\n", encoding="utf-8", newline="\n")
    assert bench._source_tree_snapshot(tmp_path) == first

    for path in relevant:
        original = path.read_text(encoding="utf-8")
        path.write_text(original + "dirty\n", encoding="utf-8", newline="\n")
        assert bench._source_tree_snapshot(tmp_path)["sha256"] != first["sha256"]
        path.write_text(original, encoding="utf-8", newline="\n")


def _runtime_identity(*, cpu="Unit CPU", ram=16 * 1024**3):
    return {
        "system": "Windows",
        "system_release": "11",
        "system_version": "10.0.26200",
        "machine": "AMD64",
        "python_version": "3.12.14",
        "python_implementation": "CPython",
        "cpu_count": 8,
        "cpu_model": cpu,
        "physical_cpu_cores": 4,
        "logical_cpu_count": 8,
        "ram_bytes": ram,
        "disk_path": "C:\\",
        "disk_total_bytes": 1_000_000,
        "disk_free_bytes": 123_456,
        "sqlite_version": "3.50.4",
        "mlverify_commit": "d" * 40,
    }


def _postgres_identity(*, version=170011, fingerprint="c" * 64):
    return {
        "postgresql_major": 17,
        "postgresql_version": version,
        "postgresql_server_version": "17.11" if version == 170011 else "17.10",
        "deployment_kind": "native_portable",
        "image_digest": None,
        "image_digest_source": "not_applicable",
        "operator_declared_image_digest": None,
        "operator_declared_image_digest_source": None,
        "environment_fingerprint": fingerprint,
        "backend_schema_version": 1,
    }


def test_checkpoint_contract_pins_exact_runtime_postgres_and_source_identity(tmp_path, monkeypatch):
    runtime = _runtime_identity()
    source = {"schema_version": 1, "files": [], "sha256": "e" * 64}
    monkeypatch.setattr(bench, "runtime_environment", lambda *_args: dict(runtime))
    monkeypatch.setattr(bench, "_source_tree_snapshot", lambda: source)

    contract = bench._checkpoint_contract(
        tmp_path, [], bench.METHODS, 1, "a" * 64, _postgres_identity()
    )
    identity = contract["execution_identity"]
    assert identity["runtime"]["cpu_model"] == "Unit CPU"
    assert identity["runtime"]["ram_bytes"] == 16 * 1024**3
    assert "disk_free_bytes" not in identity["runtime"]
    assert identity["postgresql"]["postgresql_server_version"] == "17.11"
    assert identity["source_tree"] == source
    assert contract["execution_identity_sha256"] == bench.sha256_text(bench._json_text(identity))

    postgres_drift = bench._checkpoint_contract(
        tmp_path, [], bench.METHODS, 1, "a" * 64, _postgres_identity(version=170010)
    )
    assert postgres_drift["execution_identity_sha256"] != contract["execution_identity_sha256"]
    store_root = tmp_path / "checkpoint"
    bench.CheckpointStore(store_root, contract).initialize()
    with pytest.raises(ValueError, match="checkpoint contract mismatch"):
        bench.CheckpointStore(store_root, postgres_drift).initialize()

    monkeypatch.setattr(
        bench,
        "runtime_environment",
        lambda *_args: _runtime_identity(cpu="Other CPU", ram=32 * 1024**3),
    )
    hardware_drift = bench._checkpoint_contract(
        tmp_path, [], bench.METHODS, 1, "a" * 64, _postgres_identity()
    )
    assert hardware_drift["execution_identity_sha256"] != contract["execution_identity_sha256"]
    with pytest.raises(ValueError, match="checkpoint contract mismatch"):
        bench.CheckpointStore(store_root, hardware_drift).initialize()


def test_checkpoint_record_rejects_environment_drift_on_write_and_read(tmp_path):
    runtime = bench._stable_runtime_identity(_runtime_identity())
    postgres = _postgres_identity()
    identity = {
        "schema_version": 1,
        "runtime": runtime,
        "postgresql": postgres,
        "source_tree": {"schema_version": 1, "files": [], "sha256": "e" * 64},
    }
    contract = {
        "schema_version": 1,
        "execution_identity": identity,
        "execution_identity_sha256": bench.sha256_text(bench._json_text(identity)),
    }
    store = bench.CheckpointStore(tmp_path, contract)
    store.initialize()
    good_environment = {**_runtime_identity(), **postgres}
    good = bench.SpoolKey("a" * 64, "postgres_full", "sample", 0)
    store.write(good, {"status": "ok", "environment": good_environment})
    assert store.read(good)["environment"] == good_environment

    drifted = bench.SpoolKey("a" * 64, "postgres_full", "sample", 1)
    with pytest.raises(ValueError, match="checkpoint record environment mismatch"):
        store.write(
            drifted,
            {
                "status": "ok",
                "environment": {**good_environment, "postgresql_server_version": "17.10"},
            },
        )

    payload_path = store.record_path(good) / "payload.json"
    envelope = json.loads(payload_path.read_text(encoding="utf-8"))
    envelope["payload"]["environment"]["environment_fingerprint"] = "f" * 64
    payload_path.write_text(bench._json_text(envelope), encoding="utf-8", newline="\n")
    manifest_path = store.record_path(good) / "manifest.json"
    manifest_path.write_text(
        bench._json_text({"schema_version": 1, "payload_sha256": bench.sha256_file(payload_path)}),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError, match="checkpoint record environment mismatch"):
        store.read(good)


def test_checkpoint_rejects_secret_payload_before_claim(tmp_path):
    store = bench.CheckpointStore(tmp_path, {"schema_version": 1})
    store.initialize()
    key = bench.SpoolKey("a" * 64, "postgres_full", "sample", 0)
    with pytest.raises(ValueError, match="unsafe checkpoint evidence"):
        store.write(key, {"connection_uri": "postgresql://private"})
    assert not store.record_path(key).exists()


def test_hidden_child_entrypoint_does_not_require_formal_output(tmp_path, monkeypatch):
    observed = {}

    def child(work_dir, scenario_hash, policy_from):
        observed.update(
            work_dir=work_dir,
            scenario_hash=scenario_hash,
            policy_from=policy_from,
        )
        return 0

    monkeypatch.setattr(bench, "_child_run_scenario", child)
    assert (
        bench.main(
            [
                "--_child-work-dir",
                str(tmp_path),
                "--_child-scenario-hash",
                "a" * 64,
            ]
        )
        == 0
    )
    assert observed == {
        "work_dir": tmp_path,
        "scenario_hash": "a" * 64,
        "policy_from": None,
    }


def test_formal_main_uses_persistent_isolated_checkpoint_runner(tmp_path, monkeypatch):
    output = tmp_path / "result.json"
    work_dir = tmp_path / "checkpoint"
    policy_path = tmp_path / "policy.json"
    policy = SimpleNamespace(id="unit-policy")
    observed = {}
    checked = []
    monkeypatch.setattr(bench, "postgres_preflight", lambda: "pg-runtime")
    monkeypatch.setattr(
        bench, "require_policy_environment", lambda runtime, *policies: checked.append(policies)
    )
    monkeypatch.setattr(bench, "load_frozen_policy", lambda path: (policy, "evidence", "a" * 64))
    monkeypatch.setattr(bench, "empirical_crossover", lambda evidence: {})
    monkeypatch.setattr(
        bench,
        "run_matrix",
        lambda *args, **kwargs: pytest.fail("legacy in-process runner used"),
    )

    def isolated(root, scenarios, **kwargs):
        assert checked == [(policy,)]  # the environment is checked first
        observed.update(root=root, scenarios=list(scenarios), kwargs=kwargs)
        return [{"method": "postgres_full", "status": "ok", "environment": {}}]

    monkeypatch.setattr(bench, "run_matrix_isolated", isolated)
    assert (
        bench.main(
            [
                "--entities",
                "40",
                "--ratios",
                "0.5",
                "--seeds",
                "20260913",
                "--repetitions",
                "1",
                "--policy-from",
                str(policy_path),
                "--work-dir",
                str(work_dir),
                "--output",
                str(output),
            ]
        )
        == 0
    )
    assert observed["root"] == work_dir
    assert observed["kwargs"]["policy_from"] == policy_path
    assert observed["kwargs"]["policy_sha256"] == "a" * 64
    assert output.exists()


def test_postgres_materialized_heads_query_uses_active_generation():
    queries = []

    class Connection:
        def execute(self, query):
            queries.append(query)
            return [("head",)]

    @contextmanager
    def connect():
        yield Connection()

    state = SimpleNamespace(backend=SimpleNamespace(index=None), connect=connect)
    assert bench._materialized_status_heads(state, "postgres_full", []) == {"head"}
    assert "mlverify_provenance.active_generation" in queries[0]


def test_explain_connection_delegates_named_cursor_reads():
    calls = []

    class Cursor:
        def execute(self, query, params=()):
            calls.append((query, params))
            return self

        def fetchmany(self, size):
            return [(size,)]

    class Connection:
        @contextmanager
        def cursor(self, *args, **kwargs):
            calls.append((args, kwargs))
            yield Cursor()

    observed = bench._ExplainConnection(Connection())
    with observed.cursor(name="parity") as cursor:
        assert cursor.execute("SELECT 1").fetchmany(4) == [(4,)]
    assert calls[0] == ((), {"name": "parity"})


def test_production_runner_reuses_generator_and_preserves_legacy_result_fields(tmp_path):
    from performance.provenance import workloads

    assert production_benchmark._change is workloads._change
    result = production_benchmark.run_scale(tmp_path, 10)
    assert set(result) == {
        "events",
        "delta_events",
        "repetitions",
        "generation_ms",
        "database_bytes",
        "canonical_metadata_bytes",
        "index_to_canonical_ratio",
        "fixture_counts",
        "full_load_fingerprint_p50_ms",
        "full_load_fingerprint_p95_ms",
        "production_ingest_p50_ms",
        "production_ingest_p95_ms",
        "status_query_p95_ms",
        "incremental_plus_query_p95_ms",
        "speedup",
        "parity_rate",
        "status_counts",
    }


def test_real_scenarios_copy_metadata_and_leave_source_bytes_unchanged(tmp_path, monkeypatch):
    source = build_scenario(tmp_path / "source", Scenario(40, 0.5, "chain", 20260913))
    names = ("synthetic-a", "synthetic-b", "synthetic-source", "synthetic-target")
    monkeypatch.setattr(real_validation, "DATASETS", names)
    monkeypatch.setattr(
        real_validation, "TRANSITIONS", tuple(zip(names[:-1], names[1:], strict=True))
    )
    before = {
        p.relative_to(source.data): p.read_bytes() for p in source.data.rglob("*") if p.is_file()
    }
    fixture = real_validation.build_real_scenario(tmp_path / "real", source.data, source.configs, 2)
    assert fixture.scenario.track == "real"
    assert fixture.changed_samples == source.changed_samples
    assert fixture.sample_entities == source.sample_entities
    assert (
        bench.run_method(fixture, "sqlite_incremental", repetitions=1).to_dict()["parity_rate"] == 1
    )
    after = {
        p.relative_to(source.data): p.read_bytes() for p in source.data.rglob("*") if p.is_file()
    }
    assert before == after
    assert not (fixture.data / "raw").exists()


def test_real_scenarios_copy_the_receipts_and_evidence_their_runs_reference(tmp_path, monkeypatch):
    """A run trained through the accessor lists receipts, and one given evidence or labels lists
    those artifacts; a metadata copy without them makes every such run broken, and the scenario
    refuses its canonical fixture (the RSNA root after 2026-09-20)."""
    from mlverify.data.access.access import DatasetAccess
    from mlverify.data.evidence import RunScope, attach_evidence
    from mlverify.measure.provenance import attach_receipts
    from mlverify.measure.runs import load_run, save_run

    source = build_scenario(tmp_path / "source", Scenario(40, 0.5, "chain", 20260913))
    names = ("synthetic-a", "synthetic-b", "synthetic-source", "synthetic-target")
    monkeypatch.setattr(real_validation, "DATASETS", names)
    monkeypatch.setattr(
        real_validation, "TRANSITIONS", tuple(zip(names[:-1], names[1:], strict=True))
    )
    card = load_run(source.data, "r-000000")
    with DatasetAccess.open(
        card.dataset,
        card.plan_id,
        subsets={"train"},
        purpose="train",
        run_id=card.run_id,
        data_root=source.data,
        configs_root=source.configs,
    ) as access:
        list(access.iter("train"))
    card = attach_receipts(card, [access.receipt_id], data_root=source.data)
    teacher = tmp_path / "teacher.jsonl"
    teacher.write_text("t", encoding="utf-8")
    scope = RunScope(card.run_id, card.dataset, card.samples_hash, card.plan_id, ("train",))
    evidence = attach_evidence(
        source.data, scope, "teacher", teacher, role="teacher", attempt=None, binding="manual"
    )
    save_run(source.data, card.model_copy(update={"evidence": [evidence]}))
    run = entity_id("run", card.run_id)
    assert build_graph(source.data, source.configs).entities[run].broken_reason is None

    fixture = real_validation.build_real_scenario(tmp_path / "real", source.data, source.configs, 2)

    artifacts = fixture.data / "artifacts"
    assert (artifacts / "access_receipt" / access.receipt_id / "manifest.json").is_file()
    assert (artifacts / "evidence" / evidence.artifact_id / "manifest.json").is_file()
    assert build_graph(fixture.data, fixture.configs).entities[run].broken_reason is None


def test_real_validation_retains_legacy_fields_when_six_methods_not_requested(
    tmp_path, monkeypatch
):
    source = build_scenario(tmp_path / "source", Scenario(40, 0.5, "chain", 20260913))
    names = ("synthetic-a", "synthetic-b", "synthetic-source", "synthetic-target")
    monkeypatch.setattr(real_validation, "DATASETS", names)
    monkeypatch.setattr(
        real_validation, "TRANSITIONS", tuple(zip(names[:-1], names[1:], strict=True))
    )
    result = real_validation.validate(source.data, source.configs)
    assert set(result) == {
        "created_at",
        "mode",
        "source_data_root",
        "source_configs_root",
        "diff_summaries",
        "selected_runs",
        "selected_run_count",
        "graph",
        "graph_parity",
        "status_parity",
        "status_differences",
        "verify_index",
    }
    assert result["graph_parity"] and result["status_parity"]


@pytest.mark.parametrize("ratio", [0, 0.5, 1.0])
@pytest.mark.parametrize("method", ["canonical_full", "sqlite_full", "sqlite_incremental"])
def test_offline_methods_have_exact_parity_metrics_and_fresh_repetitions(tmp_path, ratio, method):
    fixture = build_scenario(tmp_path / "fixture", Scenario(40, ratio, "branched", 20260913))
    roots = []
    original = bench.fresh_backend

    @contextmanager
    def recording(method, data, **kwargs):
        roots.append(data)
        with original(method, data, **kwargs) as backend:
            yield backend

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bench, "fresh_backend", recording)
        result = bench.run_method(fixture, method, repetitions=2)
    doc = result.to_dict()
    assert doc["status"] == "ok", doc
    assert all(
        doc[key] is True
        for key in (
            "graph_parity",
            "graph_hash_parity",
            "status_parity",
            "head_parity",
        )
    )
    assert doc["parity_rate"] == 1.0
    assert len(roots) == len(set(roots)) == 2
    assert len(doc["samples"]) == 2
    for operation in ("maintenance", "status", "impact", "explain"):
        assert doc[f"{operation}_p50_ms"] >= 0
        assert doc[f"{operation}_p95_ms"] >= doc[f"{operation}_p50_ms"]
    for key in (
        "throughput_samples_per_second",
        "database_bytes",
        "storage_measurement",
        "changed_samples",
        "dirty_entities",
        "dirty_ratio",
        "total_entities",
        "total_edges",
        "historical_changes",
        "head_count",
        "environment",
        "requested_strategy",
        "selected_strategy",
        "strategy_reason",
        "policy_version",
        "estimated_incremental_ms",
        "estimated_full_ms",
        "workload_hash",
    ):
        assert key in doc
    assert doc["changed_samples"] == fixture.changed_samples
    assert doc["total_entities"] == len(fixture.expected.entities)
    assert not (fixture.data / "artifacts/dataset_diff/adaptive-delta").exists()


def test_unconfigured_smoke_fails_before_creating_output(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MLVERIFY_TEST_PG_SERVICE", raising=False)
    output = tmp_path / "result.json"
    assert (
        bench.main(
            [
                "--entities",
                "1000",
                "--ratios",
                "0",
                "0.01",
                "--repetitions",
                "2",
                "--output",
                str(output),
            ]
        )
        == 1
    )
    assert not output.exists()
    captured = capsys.readouterr()
    assert "PostgreSQL benchmark service is not configured" in captured.err
    assert "Traceback" not in captured.err


def test_six_method_matrix_fails_closed_without_frozen_policy(tmp_path):
    scenario = Scenario(40, 0.5, "chain", 20260913)
    with pytest.raises(ValueError, match="frozen policy"):
        bench.run_matrix(tmp_path, [scenario], repetitions=1, pg_runtime=object())


def test_adaptive_row_reports_exact_policy_identity_and_is_not_forced_full(tmp_path):
    from types import SimpleNamespace

    fixture = build_scenario(tmp_path / "fixture", Scenario(40, 0.5, "chain", 20260913))
    decision = SimpleNamespace(
        requested_strategy="auto",
        selected_strategy="INCREMENTAL",
        strategy_reason="calibrated_incremental_lower_confident_cost",
        policy_version="postgres-adaptive-v1",
        estimated_incremental_ms=1.0,
        estimated_full_ms=10.0,
        dirty_entities=2,
    )
    result = bench.ScenarioResult(
        "postgres_adaptive",
        fixture,
        {},
        samples=[
            {
                "maintenance_ms": 1.0,
                "status_ms": 1.0,
                "impact_ms": 1.0,
                "explain_ms": 1.0,
                "graph_parity": True,
                "graph_hash_parity": True,
                "status_parity": True,
                "head_parity": True,
                "graph_hash": "f" * 64,
                "database_bytes": 1,
                "provenance_total_relation_bytes": 1,
                "index_bytes": 1,
                "storage_measurement": "unit",
                **decision.__dict__,
            }
        ],
        policy_id="postgres-adaptive-v1-deadbeefcafe",
        policy_sha256="a" * 64,
    ).to_dict()
    assert result["policy_id"] == "postgres-adaptive-v1-deadbeefcafe"
    assert result["policy_sha256"] == "a" * 64
    assert result["selected_strategy"] == "INCREMENTAL"


def test_adaptive_maintenance_delegates_auto_to_the_frozen_policy():
    calls = []

    class Backend:
        def ingest_diff(self, *args, **kwargs):
            calls.append((args, kwargs))
            return "adaptive-result"

    state = bench.BackendState(backend=Backend())
    workload = SimpleNamespace(artifact_id="delta")
    assert (
        bench._maintain(
            state,
            "postgres_adaptive",
            workload,
            "data",
            "configs",
            "frozen-policy",
        )
        == "adaptive-result"
    )
    assert calls == [
        (
            ("delta", "data", "configs"),
            {"requested_strategy": "auto", "policy_id": "frozen-policy"},
        )
    ]


def test_formal_output_is_write_once(tmp_path, monkeypatch):
    output = tmp_path / "result.json"
    output.write_text("owner-data\n", encoding="utf-8")
    monkeypatch.setattr(bench, "postgres_preflight", lambda: object())
    monkeypatch.setattr(bench, "load_frozen_policy", lambda path: (object(), object(), "a" * 64))
    assert (
        bench.main(
            [
                "--entities",
                "1000",
                "--ratios",
                "0",
                "--policy-from",
                str(tmp_path / "policy.json"),
                "--output",
                str(output),
            ]
        )
        == 1
    )
    assert output.read_text(encoding="utf-8") == "owner-data\n"


@pytest.mark.parametrize("runner", [production_benchmark, real_validation])
def test_legacy_formal_outputs_are_write_once_before_work(tmp_path, monkeypatch, runner):
    output = tmp_path / "owned.json"
    output.write_text("owner-data\n", encoding="utf-8")
    arguments = [runner.__file__, "--output", str(output)]
    if runner is production_benchmark:
        arguments += ["--scales", "10"]
    else:
        arguments += [
            "--data-root",
            str(tmp_path),
            "--configs-root",
            str(tmp_path),
        ]
    monkeypatch.setattr("sys.argv", arguments)
    with pytest.raises(ValueError, match="write-once"):
        runner.main()
    assert output.read_text(encoding="utf-8") == "owner-data\n"


def test_real_six_method_validation_fails_closed_without_policy(tmp_path):
    with pytest.raises(ValueError, match="frozen policy"):
        real_validation.validate(tmp_path, tmp_path, six_method=True)


def test_runtime_and_postgres_storage_schema(monkeypatch, tmp_path):
    monkeypatch.setattr(bench, "_cpu_details", lambda: ("Unit CPU", 4, 8))
    monkeypatch.setattr(bench, "_ram_bytes", lambda: 16 * 1024**3)
    environment = bench.runtime_environment(tmp_path)
    assert environment["cpu_model"] == "Unit CPU"
    assert environment["physical_cpu_cores"] == 4
    assert environment["logical_cpu_count"] == 8
    assert environment["ram_bytes"] == 16 * 1024**3
    assert environment["disk_total_bytes"] >= environment["disk_free_bytes"] > 0

    class Connection:
        def execute(self, query):
            if "pg_database_size" in query:
                return SimpleResult(1000)
            if "pg_indexes_size" in query:
                return SimpleResult(300)
            return SimpleResult(700)

    class SimpleResult:
        def __init__(self, value):
            self.value = value

        def fetchone(self):
            return (self.value,)

    @contextmanager
    def connect():
        yield Connection()

    storage = bench._storage(SimpleNamespace(connect=connect), "postgres_full")
    assert storage == {
        "database_bytes": 1000,
        "provenance_total_relation_bytes": 700,
        "index_bytes": 300,
        "storage_measurement": (
            "PostgreSQL pg_database_size plus mlverify_provenance total relation and index bytes"
        ),
    }


def test_raw_explain_is_retained_with_explicit_dml_shape_scope(tmp_path):
    fixture = build_scenario(tmp_path / "fixture", Scenario(40, 0.5, "chain", 20260913))
    raw = [{"Plan": {"Node Type": "ModifyTable", "Relation Name": "entities"}}]
    row = bench.ScenarioResult("postgres_full", fixture, {}, plans=raw).to_dict()
    assert row["explain_analyze"] == raw
    assert "Relation Name" not in json.dumps(row["explain_analyze_sanitized"])
    assert row["explain_scope"] == "first executed DML row for each SQL statement shape"


def test_failed_instrumentation_excludes_samples_and_redacts_error(tmp_path, monkeypatch):
    fixture = build_scenario(tmp_path / "fixture", Scenario(40, 0.5, "chain", 20260913))

    @contextmanager
    def broken(*args, **kwargs):
        raise RuntimeError("password=TOPSECRET host=private service=private")
        yield

    monkeypatch.setattr(bench, "fresh_backend", broken)
    doc = bench.run_method(fixture, "postgres_incremental", repetitions=1).to_dict()
    assert doc["status"] == "failed"
    assert doc["samples"] == []
    assert doc["maintenance_p50_ms"] is None
    assert doc["parity_rate"] == 0
    assert "TOPSECRET" not in json.dumps(doc)
    assert "private" not in json.dumps(doc)


def test_extra_materialized_head_fails_parity_and_excludes_performance(tmp_path, monkeypatch):
    fixture = build_scenario(tmp_path / "fixture", Scenario(40, 0.5, "chain", 20260913))
    original = bench.fresh_backend

    @contextmanager
    def extra_head(method, data, **kwargs):
        with original(method, data, **kwargs) as state:
            rebuild = state.backend.rebuild

            def corrupted(*args, **kwargs):
                result = rebuild(*args, **kwargs)
                connection = state.backend.index._open()
                try:
                    connection.execute(
                        "INSERT INTO entity_status VALUES(?,?,?,?,?)",
                        ("extra-materialized-head", "unit", "CURRENT", "unit", None),
                    )
                    connection.commit()
                finally:
                    connection.close()
                return result

            state.backend.rebuild = corrupted
            yield state

    monkeypatch.setattr(bench, "fresh_backend", extra_head)
    result = bench.run_method(fixture, "sqlite_full", repetitions=1).to_dict()
    assert result["head_parity"] is False
    assert result["status"] == "failed"
    assert result["samples"] == []
    assert result["maintenance_p50_ms"] is None


def test_instrumentation_failure_after_valid_measurements_invalidates_result(tmp_path, monkeypatch):
    fixture = build_scenario(tmp_path / "fixture", Scenario(40, 0, "chain", 20260913))
    original = bench.fresh_backend
    clones = []

    @contextmanager
    def simulated(method, data, **kwargs):
        # Exercise orchestration only: this is deliberately an offline SQLite double,
        # never a PostgreSQL integration or performance result.
        clones.append(data)
        with original("sqlite_incremental", data) as state:
            if len(clones) == 2:
                raise RuntimeError("TOPSECRET instrumentation failure")
            ingest = state.backend.ingest_diff
            state.backend.ingest_diff = lambda *args, **kwargs: ingest(*args)
            yield state

    monkeypatch.setattr(bench, "fresh_backend", simulated)
    monkeypatch.setattr(
        bench,
        "_storage",
        lambda *args: {
            "database_bytes": 1,
            "provenance_total_relation_bytes": 1,
            "index_bytes": 1,
            "storage_measurement": "offline test double",
        },
    )
    result = bench.run_method(
        fixture,
        "postgres_adaptive",
        repetitions=1,
        policy_id="unit-policy",
        policy_sha256="a" * 64,
    ).to_dict()
    assert len(set(clones)) == 2
    assert result["failure"] == "benchmark_instrumentation_failed"
    assert result["samples"] == []
    assert result["maintenance_p50_ms"] is None
    assert result["parity_rate"] == 0
    assert "TOPSECRET" not in json.dumps(result)


@pytest.mark.parametrize("failed_action", [False, True])
def test_postgres_fresh_database_ownership_and_cleanup(monkeypatch, tmp_path, failed_action):
    from types import SimpleNamespace

    from mlverify.provenance import postgres

    events = []

    class SQL(str):
        def format(self, value):
            return str(self).format(value)

    class Connection:
        info = SimpleNamespace(server_version=170011)

        def close(self):
            pass

        def execute(self, query):
            events.append(query)
            if query == "SHOW server_version":
                return SimpleNamespace(fetchone=lambda: ("17.11",))

    driver = SimpleNamespace(
        sql=SimpleNamespace(SQL=SQL, Identifier=lambda value: value),
        connect=lambda **kwargs: Connection(),
    )
    monkeypatch.setattr(postgres, "_load_psycopg", lambda: driver)
    database_names = []
    for _ in range(2):
        try:
            with bench.fresh_backend(
                "postgres_full", tmp_path, pg_runtime=(driver, "private_service")
            ) as state:
                database_names.append(
                    next(
                        event.split()[-1]
                        for event in reversed(events)
                        if event.startswith("CREATE DATABASE")
                    )
                )
                assert "private_service" not in json.dumps(state.environment)
                assert state.environment["postgresql_major"] == 17
                if failed_action:
                    raise RuntimeError("operation interrupted")
        except RuntimeError:
            assert failed_action
    assert len(set(database_names)) == 2
    for name in database_names:
        assert events.count(f"CREATE DATABASE {name}") == 1
        assert events.count(f"DROP DATABASE {name} WITH (FORCE)") == 1


def test_legacy_entrypoints_save_failed_six_method_results_and_exit_nonzero(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "postgres_preflight", lambda: (None, None))
    monkeypatch.setattr(bench, "run_matrix", lambda *args, **kwargs: [{"status": "failed"}])
    monkeypatch.setattr(
        bench,
        "load_frozen_policy",
        lambda path: (SimpleNamespace(id="unit-policy"), object(), "a" * 64),
    )
    monkeypatch.setattr(bench, "empirical_crossover", lambda evidence: {"unit": True})
    monkeypatch.setattr(production_benchmark, "run_scale", lambda *args: {"legacy": True})
    production_output = tmp_path / "production.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "production_benchmark.py",
            "--scales",
            "1000",
            "--six-method",
            "--policy-from",
            str(tmp_path / "policy.json"),
            "--output",
            str(production_output),
        ],
    )
    assert production_benchmark.main() == 1
    doc = json.loads(production_output.read_text())
    assert doc["scales"] == [{"legacy": True}]
    assert doc["six_method_benchmark"] == [{"status": "failed"}]
    monkeypatch.setattr(real_validation, "validate", lambda *args, **kwargs: doc)
    real_output = tmp_path / "real.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "real_validation.py",
            "--data-root",
            str(tmp_path),
            "--configs-root",
            str(tmp_path),
            "--six-method",
            "--policy-from",
            str(tmp_path / "policy.json"),
            "--output",
            str(real_output),
        ],
    )
    assert real_validation.main() == 1
    assert json.loads(real_output.read_text()) == doc


def test_explain_output_keeps_measurements_but_drops_connection_and_expression_data():
    raw = [
        {
            "Plan": {
                "Node Type": "ModifyTable",
                "Actual Total Time": 2.5,
                "Filter": "password=TOPSECRET",
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "entities",
                        "Shared Hit Blocks": 3,
                        "Output": ["secret"],
                        "service": "private",
                    }
                ],
            },
            "Execution Time": 3.0,
            "Query Text": "secret",
            "conninfo": "private",
        }
    ]
    clean = bench.sanitize_explain(raw)
    assert clean[0]["Plan"]["Actual Total Time"] == 2.5
    assert clean[0]["Plan"]["Plans"][0]["Shared Hit Blocks"] == 3
    assert not any(word in json.dumps(clean) for word in ("TOPSECRET", "private", "secret"))


@pytest.mark.parametrize(
    "payload",
    [
        [{"Plan": {"Node Type": "Seq Scan", "Filter": "password=TOPSECRET"}}],
        [{"Plan": {"Node Type": "Seq Scan", "Alias": "postgresql://user@private/db"}}],
        [{"Plan": {"Node Type": "Seq Scan", "Output": ["api_token=PRIVATE"]}}],
        [{"Plan": {"Node Type": "Seq Scan", "Authorization": "Bearer deadbeef"}}],
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Filter": "host=db.internal user=bench dbname=mlverify",
                }
            }
        ],
        [{"Plan": {"Node Type": "Seq Scan", "Output": ["Bearer deadbeef"]}}],
        [{"Plan": {"Node Type": "Seq Scan", "Output": ["sk-privatecredential"]}}],
        [{"Plan": {"Node Type": "Seq Scan", "Secret Key": "deadbeef"}}],
    ],
)
def test_raw_explain_rejects_sensitive_keys_and_ordinary_string_values(payload):
    with pytest.raises(ValueError, match="unsafe EXPLAIN"):
        bench.validate_raw_explain(payload)


def test_raw_explain_allows_normal_postgres_sort_and_hash_key_fields():
    payload = [
        {
            "Plan": {
                "Node Type": "Sort",
                "Sort Key": ["entity_id"],
                "Plans": [{"Node Type": "Hash", "Hash Key": "edge_id"}],
            }
        }
    ]
    bench.validate_raw_explain(payload)


def test_explain_capture_rejects_sensitive_value_before_retaining_raw_plan():
    class Connection:
        @contextmanager
        def transaction(self, **kwargs):
            yield

        def execute(self, query, params=()):
            return SimpleNamespace(
                fetchone=lambda: (
                    [
                        {
                            "Plan": {
                                "Node Type": "Seq Scan",
                                "Filter": "password=TOPSECRET",
                            }
                        }
                    ],
                )
            )

    observed = bench._ExplainConnection(Connection())
    with pytest.raises(ValueError, match="unsafe EXPLAIN"):
        observed.probe("INSERT INTO mlverify_provenance.entities VALUES (%s)", (1,))
    assert observed.plans == []


@pytest.mark.parametrize(
    "runner_name", ["adaptive", "calibration", "production", "real", "heldout"]
)
def test_every_formal_runner_rejects_sensitive_explain_before_publication(
    tmp_path, monkeypatch, runner_name
):
    from performance.provenance import calibrate_adaptive, evaluate_adaptive

    output = tmp_path / f"{runner_name}.json"
    unsafe = {
        "status": "failed",
        "method": "postgres_full",
        "explain_analyze": [{"Plan": {"Node Type": "Seq Scan", "Filter": "password=TOPSECRET"}}],
    }
    if runner_name == "adaptive":
        monkeypatch.setattr(bench, "postgres_preflight", lambda: object())
        monkeypatch.setattr(bench, "require_policy_environment", lambda *args: None)
        monkeypatch.setattr(
            bench,
            "load_frozen_policy",
            lambda path: (SimpleNamespace(id="unit"), object(), "a" * 64),
        )
        monkeypatch.setattr(bench, "empirical_crossover", lambda evidence: {})
        monkeypatch.setattr(bench, "run_matrix_isolated", lambda *args, **kwargs: [unsafe])
        assert (
            bench.main(
                [
                    "--policy-from",
                    str(tmp_path / "policy.json"),
                    "--output",
                    str(output),
                ]
            )
            == 1
        )
    elif runner_name == "calibration":
        monkeypatch.setattr(calibrate_adaptive.benchmark, "postgres_preflight", lambda: object())
        monkeypatch.setattr(calibrate_adaptive, "collect_rows", lambda *args, **kwargs: [unsafe])
        assert calibrate_adaptive.main(["--output", str(output)]) == 1
    elif runner_name == "production":
        monkeypatch.setattr(production_benchmark, "run_scale", lambda *args: unsafe)
        monkeypatch.setattr(
            "sys.argv",
            ["production_benchmark.py", "--scales", "10", "--output", str(output)],
        )
        with pytest.raises(ValueError, match="unsafe EXPLAIN"):
            production_benchmark.main()
    elif runner_name == "real":
        monkeypatch.setattr(real_validation, "validate", lambda *args, **kwargs: unsafe)
        monkeypatch.setattr(
            "sys.argv",
            [
                "real_validation.py",
                "--data-root",
                str(tmp_path),
                "--configs-root",
                str(tmp_path),
                "--output",
                str(output),
            ],
        )
        with pytest.raises(ValueError, match="unsafe EXPLAIN"):
            real_validation.main()
    else:
        monkeypatch.setattr(
            evaluate_adaptive, "load_calibration", lambda path: (object(), object())
        )
        monkeypatch.setattr(evaluate_adaptive.benchmark, "postgres_preflight", lambda: object())
        monkeypatch.setattr(evaluate_adaptive, "collect_rows", lambda *args, **kwargs: [unsafe])
        monkeypatch.setattr(
            evaluate_adaptive,
            "evaluate_policy",
            lambda *args: SimpleNamespace(model_dump=lambda: {"ok": True}, performance_pass=True),
        )
        assert (
            evaluate_adaptive.main(
                [
                    "--policy-from",
                    str(tmp_path / "policy.json"),
                    "--output",
                    str(output),
                ]
            )
            == 1
        )
    assert not output.exists()


def test_native_and_operator_declared_image_evidence_are_not_conflated(monkeypatch):
    monkeypatch.delenv("MLVERIFY_TEST_PG_DEPLOYMENT_KIND", raising=False)
    monkeypatch.delenv("MLVERIFY_TEST_PG_IMAGE_DIGEST", raising=False)
    assert bench._deployment_evidence() == {
        "deployment_kind": "native_portable",
        "image_digest": None,
        "image_digest_source": "not_applicable",
        "operator_declared_image_digest": None,
        "operator_declared_image_digest_source": None,
    }
    monkeypatch.setenv("MLVERIFY_TEST_PG_DEPLOYMENT_KIND", "container")
    monkeypatch.setenv("MLVERIFY_TEST_PG_IMAGE_DIGEST", "sha256:" + "a" * 64)
    evidence = bench._deployment_evidence()
    assert evidence["image_digest"] is None
    assert evidence["image_digest_source"] == "unavailable"
    assert evidence["operator_declared_image_digest"] == "sha256:" + "a" * 64
    assert evidence["operator_declared_image_digest_source"] == "operator_declared_unverified"


def test_invalid_operator_declared_image_digest_fails_closed(monkeypatch):
    monkeypatch.setenv("MLVERIFY_TEST_PG_DEPLOYMENT_KIND", "container")
    monkeypatch.setenv("MLVERIFY_TEST_PG_IMAGE_DIGEST", "not-a-digest")
    with pytest.raises(ValueError, match="deployment evidence"):
        bench._deployment_evidence()


@pytest.mark.parametrize("fail", [False, True])
def test_mutating_explain_always_rolls_back(fail):
    class Connection:
        def __init__(self):
            self.value = 0
            self.events = []

        def execute(self, query, params=()):
            self.events.append(query)
            if query.startswith("EXPLAIN"):
                self.value += 1
                if fail:
                    raise RuntimeError("private database error")
            return self

        def fetchone(self):
            return ([{"Plan": {"Node Type": "ModifyTable"}}],)

        @contextmanager
        def transaction(self, **kwargs):
            previous = self.value
            try:
                yield
            finally:
                if kwargs.get("force_rollback"):
                    self.value = previous

        def rollback(self):
            self.events.append("ROLLBACK")
            self.value = 0

    connection = Connection()

    def action(observed):
        observed.execute("INSERT INTO mlverify_provenance.entities VALUES (%s)", (1,))

    if fail:
        with pytest.raises(RuntimeError):
            bench.capture_explain_rollback(connection, "postgres_incremental", action)
    else:
        assert bench.capture_explain_rollback(connection, "postgres_incremental", action)[0]["Plan"]
    assert connection.value == 0
    assert connection.events[0] == "BEGIN"
    assert connection.events[-1] == "ROLLBACK"


def test_normative_manifest_and_runner_ladder_cannot_drift_apart():
    """`expected_scenarios` pins its own ladder on purpose; drift must fail loudly, not silently.

    The duplication stops a runner-default edit from moving normative acceptance. This test is
    the other half of that contract: the two must still describe the same matrix.
    """
    from performance.provenance.evaluate_adaptive import expected_scenarios

    manifest = expected_scenarios((20260913, 20260914))
    assert {scenario.entities for scenario in manifest.values()} == set(workloads.SCALES)
    assert 1_000_000 not in workloads.SCALES
    # The production ladder keeps 1M; adaptive acceptance never reads it.
    assert 1_000_000 in workloads.PRODUCTION_SCALES
    assert len(manifest) == len(scenario_matrix(seeds=(20260913, 20260914)))


def test_the_v1_comparison_is_known_but_not_a_seventh_six_method_method():
    assert bench.METHODS == (
        "canonical_full",
        "sqlite_full",
        "sqlite_incremental",
        "postgres_full",
        "postgres_incremental",
        "postgres_adaptive",
    )
    assert bench.COMPARISON_METHOD == "postgres_adaptive_v1"
    assert bench.KNOWN_METHODS == (*bench.METHODS, "postgres_adaptive_v1")
    assert bench.ADAPTIVE_METHODS == ("postgres_adaptive", "postgres_adaptive_v1")


def test_the_v1_comparison_runs_auto_under_its_own_policy():
    calls = []
    state = SimpleNamespace(
        backend=SimpleNamespace(ingest_diff=lambda *args, **kwargs: calls.append((args, kwargs)))
    )
    workload = SimpleNamespace(artifact_id="delta")
    bench._maintain(state, "postgres_adaptive_v1", workload, "data", "configs", "frozen-v1")
    assert calls == [
        (("delta", "data", "configs"), {"requested_strategy": "auto", "policy_id": "frozen-v1"})
    ]


def test_policy_for_maps_each_adaptive_method_to_its_policy():
    v2 = SimpleNamespace(id="v2-id")
    v1 = SimpleNamespace(id="v1-id")
    assert bench.policy_for("postgres_adaptive", v2, "a" * 64, v1, "b" * 64) == ("v2-id", "a" * 64)
    assert bench.policy_for("postgres_adaptive_v1", v2, "a" * 64, v1, "b" * 64) == (
        "v1-id",
        "b" * 64,
    )
    assert bench.policy_for("postgres_full", v2, "a" * 64, v1, "b" * 64) == (None, None)
    assert bench.policy_for("postgres_adaptive_v1", v2, "a" * 64) == (None, None)


def test_run_method_requires_a_policy_for_the_v1_comparison(tmp_path):
    workload = SimpleNamespace(
        scenario=SimpleNamespace(repetitions=1), data=tmp_path, configs=tmp_path
    )
    with pytest.raises(ValueError, match="postgres_adaptive_v1 requires a frozen policy"):
        bench.run_method(workload, "postgres_adaptive_v1")


def test_the_comparison_policy_is_pinned_only_when_given(tmp_path):
    without = bench._checkpoint_contract(
        tmp_path, [], bench.METHODS, 1, "a" * 64, _postgres_identity()
    )
    assert "comparison_policy_sha256" not in without
    with_comparison = bench._checkpoint_contract(
        tmp_path,
        [],
        bench.KNOWN_METHODS,
        1,
        "a" * 64,
        _postgres_identity(),
        comparison_policy_sha256="b" * 64,
    )
    assert with_comparison["comparison_policy_sha256"] == "b" * 64


def test_the_child_command_carries_the_comparison_only_when_given(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr(
        bench.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command) or SimpleNamespace(returncode=0),
    )
    store = SimpleNamespace(root=tmp_path)
    bench._run_scenario_child(store, "h" * 64, policy_from=tmp_path / "v2.json")
    bench._run_scenario_child(
        store, "h" * 64, policy_from=tmp_path / "v2.json", comparison_from=tmp_path / "v1.json"
    )
    assert "--_child-comparison-policy-from" not in commands[0]
    assert commands[1][-2:] == [
        "--_child-comparison-policy-from",
        str((tmp_path / "v1.json").resolve()),
    ]


def test_hidden_child_entrypoint_forwards_the_comparison_policy_only_when_given(
    tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(bench, "_child_run_scenario", lambda *args: calls.append(args) or 0)
    base = ["--_child-work-dir", str(tmp_path), "--_child-scenario-hash", "a" * 64]
    assert bench.main(base) == 0
    assert bench.main([*base, "--_child-comparison-policy-from", str(tmp_path / "v1.json")]) == 0
    assert calls == [
        (tmp_path, "a" * 64, None),
        (tmp_path, "a" * 64, None, tmp_path / "v1.json"),
    ]


def _isolated_runner_probe(monkeypatch, tmp_path):
    """Stub everything run_matrix_isolated touches except its own comparison plumbing."""
    seen = {"contract": [], "children": []}

    class Store:
        root = tmp_path
        contract_sha256 = "s" * 64

        def __init__(self, work_dir, contract):
            pass

        def initialize(self):
            pass

        def read(self, key):
            return {"status": "ok"}

    monkeypatch.setattr(bench, "postgres_preflight", lambda: "pg")
    monkeypatch.setattr(bench, "_checkpoint_environment", lambda *args: {})
    monkeypatch.setattr(
        bench,
        "_checkpoint_contract",
        lambda *args, **kwargs: seen["contract"].append((args, kwargs)) or {},
    )
    monkeypatch.setattr(bench, "CheckpointStore", Store)
    monkeypatch.setattr(
        bench,
        "_run_scenario_child",
        lambda store, scenario_hash, **kwargs: (
            seen["children"].append(kwargs) or SimpleNamespace(returncode=0)
        ),
    )
    monkeypatch.setattr(bench, "_merge_repetition_rows", lambda rows, explain: rows[0])
    return seen, [SimpleNamespace(scenario_hash="c" * 64, repetitions=1)]


def test_run_matrix_isolated_pins_and_spawns_the_comparison_only_when_given(tmp_path, monkeypatch):
    seen, scenarios = _isolated_runner_probe(monkeypatch, tmp_path)
    bench.run_matrix_isolated(
        tmp_path, scenarios, methods=("postgres_full",), policy_from="v2.json", policy_sha256="a"
    )
    assert seen["contract"] == [((tmp_path, scenarios, ("postgres_full",), None, "a", {}), {})]
    assert seen["children"] == [{"policy_from": "v2.json"}]

    seen, scenarios = _isolated_runner_probe(monkeypatch, tmp_path)
    bench.run_matrix_isolated(
        tmp_path,
        scenarios,
        methods=bench.KNOWN_METHODS,
        policy_from="v2.json",
        policy_sha256="a",
        comparison_from="v1.json",
        comparison_sha256="b",
    )
    assert seen["contract"][0][1] == {"comparison_policy_sha256": "b"}
    assert seen["children"] == [{"policy_from": "v2.json", "comparison_from": "v1.json"}]


def _child_policy_probe(monkeypatch, tmp_path, contract):
    """A child whose checkpoint contract is ``contract`` and whose policy files are stubs; it
    stops with a sentinel as soon as the policy checks pass."""
    row = {"scenario_hash": "c" * 64}
    monkeypatch.setattr(
        bench,
        "_load_contract",
        lambda path: {"matrix": [row], "policy_sha256": "a" * 64, **contract},
    )
    monkeypatch.setattr(
        bench,
        "CheckpointStore",
        lambda work_dir, loaded: SimpleNamespace(initialize=lambda: None),
    )
    monkeypatch.setattr(bench, "_scenario_from_contract", lambda row: None)
    frozen = {"v2.json": ("v2", "evidence", "a" * 64), "v1.json": ("v1", "evidence", "b" * 64)}
    monkeypatch.setattr(bench, "load_frozen_policy", lambda path: frozen[Path(path).name])

    def stop():
        raise RuntimeError("policy checks passed")

    monkeypatch.setattr(bench, "postgres_preflight", stop)


def test_the_child_refuses_a_comparison_the_checkpoint_did_not_pin(tmp_path, monkeypatch):
    _child_policy_probe(monkeypatch, tmp_path, {})
    with pytest.raises(ValueError, match="checkpoint policy mismatch"):
        bench._child_run_scenario("w", "c" * 64, Path("v2.json"), Path("v1.json"))


def test_the_child_refuses_a_missing_comparison_the_checkpoint_pinned(tmp_path, monkeypatch):
    _child_policy_probe(monkeypatch, tmp_path, {"comparison_policy_sha256": "b" * 64})
    with pytest.raises(ValueError, match="checkpoint policy mismatch"):
        bench._child_run_scenario("w", "c" * 64, Path("v2.json"))
    with pytest.raises(ValueError, match="checkpoint policy mismatch"):
        bench._child_run_scenario("w", "c" * 64, Path("v2.json"), Path("v2.json"))


def test_the_child_accepts_the_pinned_comparison_and_a_comparison_free_contract(
    tmp_path, monkeypatch
):
    _child_policy_probe(monkeypatch, tmp_path, {"comparison_policy_sha256": "b" * 64})
    with pytest.raises(RuntimeError, match="policy checks passed"):
        bench._child_run_scenario("w", "c" * 64, Path("v2.json"), Path("v1.json"))
    _child_policy_probe(monkeypatch, tmp_path, {})
    with pytest.raises(RuntimeError, match="policy checks passed"):
        bench._child_run_scenario("w", "c" * 64, Path("v2.json"))


def test_real_six_method_rows_add_the_v1_comparison_only_when_given(tmp_path, monkeypatch):
    calls = []
    installs = []
    monkeypatch.setattr(real_validation, "TRANSITIONS", (("a", "b"),))
    monkeypatch.setattr(
        real_validation, "build_real_scenario", lambda root, data, configs, index: "workload"
    )
    monkeypatch.setattr(
        bench,
        "prepare_policy_workload",
        lambda workload, policy, evidence, *comparisons: installs.append(comparisons) or workload,
    )

    def run(workload, method, *, pg_runtime, policy_id=None, policy_sha256=None):
        calls.append((method, policy_id, policy_sha256))
        return SimpleNamespace(to_dict=lambda: {"method": method, "status": "ok"})

    monkeypatch.setattr(bench, "run_method", run)
    v2 = SimpleNamespace(id="v2-id")
    v1 = SimpleNamespace(id="v1-id")
    real_validation._six_method_rows(
        tmp_path, "data", "configs", runtime="pg", policy=v2, evidence="e", policy_sha256="a" * 64
    )
    assert [call[0] for call in calls] == list(bench.METHODS)
    assert installs == [()]
    calls.clear()
    installs.clear()
    real_validation._six_method_rows(
        tmp_path,
        "data",
        "configs",
        runtime="pg",
        policy=v2,
        evidence="e",
        policy_sha256="a" * 64,
        comparison=v1,
        comparison_sha256="b" * 64,
    )
    assert [call[0] for call in calls] == [*bench.METHODS, "postgres_adaptive_v1"]
    assert ("postgres_adaptive", "v2-id", "a" * 64) in calls
    assert ("postgres_adaptive_v1", "v1-id", "b" * 64) in calls
    assert ("postgres_full", None, None) in calls
    assert ("postgres_incremental", None, None) in calls
    assert installs == [(v1,)]


def test_real_validation_refuses_a_comparison_without_six_method(tmp_path):
    with pytest.raises(ValueError, match="six-method"):
        real_validation.validate(tmp_path, tmp_path, comparison_from=tmp_path / "v1.json")


def _real_pair_probe(monkeypatch):
    """Real policy documents behind ``validate``; preflight and the measurement are stubbed."""
    measured = []
    monkeypatch.setattr(bench, "postgres_preflight", lambda: "pg")
    monkeypatch.setattr(bench, "require_policy_environment", lambda *args: None)
    monkeypatch.setattr(
        real_validation, "_six_method_rows", lambda *args, **kwargs: measured.append(kwargs)
    )

    def stop(*args, **kwargs):
        raise RuntimeError("policy pair accepted")

    monkeypatch.setattr(real_validation, "_copy_snapshot", stop)
    return measured


def _other_v1(tmp_path):
    """A v1 calibration of other measurements (every workload hash differs by one bit)."""
    rows = benchmark_rows(strategy.CALIBRATION_SEEDS)
    for row in rows:
        row["workload_hash"] = f"{int(row['workload_hash'], 16) ^ 1:064x}"
    path = tmp_path / "other-calibration.json"
    calibration.publish_calibration(rows, path)
    return path


@pytest.mark.parametrize("case", ["swapped", "same-version", "other-calibration"])
def test_real_validation_refuses_a_wrong_policy_pair_before_measuring(tmp_path, monkeypatch, case):
    measured = _real_pair_probe(monkeypatch)
    v1_path, _, v2_path, _ = publish_v1_and_v2(tmp_path)
    primary, comparison = {
        "swapped": lambda: (v1_path, v2_path),
        "same-version": lambda: (v1_path, v1_path),
        "other-calibration": lambda: (v2_path, _other_v1(tmp_path)),
    }[case]()
    with pytest.raises(ValidationFailed, match="invalid_policy_pair"):
        real_validation.validate(
            tmp_path, tmp_path, six_method=True, policy_from=primary, comparison_from=comparison
        )
    assert measured == []


def test_real_validation_accepts_the_v2_policy_beside_its_own_v1(tmp_path, monkeypatch):
    _real_pair_probe(monkeypatch)
    v1_path, _, v2_path, _ = publish_v1_and_v2(tmp_path)
    with pytest.raises(RuntimeError, match="policy pair accepted"):
        real_validation.validate(
            tmp_path, tmp_path, six_method=True, policy_from=v2_path, comparison_from=v1_path
        )


LIVE_ENVIRONMENT = {
    "environment_fingerprint": "a" * 64,
    "postgresql_major": 17,
    "backend_schema_version": 1,
}


def _live_environment(monkeypatch, **override):
    """Stand in for the live server: what the checkpoint contract would record."""
    seen = []

    def checkpoint_environment(root, pg_runtime):
        seen.append((Path(root), pg_runtime))
        return {**LIVE_ENVIRONMENT, **override}

    monkeypatch.setattr(bench, "_checkpoint_environment", checkpoint_environment)
    return seen


def test_require_policy_environment_passes_for_matching_policies(monkeypatch, tmp_path):
    seen = _live_environment(monkeypatch)
    _, v1, _, v2 = publish_v1_and_v2(tmp_path)
    assert bench.require_policy_environment("pg", v2, v1) is None
    assert [runtime for _, runtime in seen] == ["pg"]


def test_require_policy_environment_without_policies_never_asks_the_server(monkeypatch):
    monkeypatch.setattr(
        bench, "_checkpoint_environment", lambda *args: pytest.fail("no policy, no preflight")
    )
    assert bench.require_policy_environment("pg") is None


@pytest.mark.parametrize(
    ("field", "label", "live"),
    [
        ("environment_fingerprint", "environment fingerprint", "c" * 64),
        ("postgresql_major", "PostgreSQL major", 18),
        ("backend_schema_version", "backend schema version", 2),
    ],
)
@pytest.mark.parametrize("position", ["first", "second"])
def test_require_policy_environment_names_the_mismatched_field_and_never_its_values(
    monkeypatch, field, label, live, position
):
    _live_environment(monkeypatch, **{field: live})
    policy = SimpleNamespace(**LIVE_ENVIRONMENT)
    other = SimpleNamespace(**{**LIVE_ENVIRONMENT, field: "unit-other-value"})
    policies = (other, policy) if position == "first" else (policy, other)
    with pytest.raises(ValidationFailed, match=f"^incompatible_policy: {label}$") as error:
        bench.require_policy_environment("pg", *policies)
    message = str(error.value)
    assert "a" * 64 not in message and "unit-other-value" not in message
    assert str(live) not in message


def test_require_policy_environment_reads_the_environment_once_in_a_scratch_directory(
    monkeypatch,
):
    seen = _live_environment(monkeypatch)
    policy = SimpleNamespace(**LIVE_ENVIRONMENT)
    bench.require_policy_environment("pg", policy, policy, policy)
    assert len(seen) == 1
    assert not seen[0][0].exists()  # a temporary directory, removed afterwards


def _environment_gate(monkeypatch):
    """Record the calls of an environment check that always refuses."""
    calls = []

    def refuse(pg_runtime, *policies):
        calls.append((pg_runtime, policies))
        raise ValidationFailed("incompatible_policy: environment fingerprint")

    monkeypatch.setattr(bench, "require_policy_environment", refuse)
    return calls


def test_formal_main_checks_the_policy_environment_before_any_scenario_is_measured(
    tmp_path, monkeypatch
):
    calls = _environment_gate(monkeypatch)
    policy = SimpleNamespace(id="unit-policy")
    monkeypatch.setattr(bench, "postgres_preflight", lambda: "pg-runtime")
    monkeypatch.setattr(bench, "load_frozen_policy", lambda path: (policy, "evidence", "a" * 64))
    monkeypatch.setattr(
        bench, "run_matrix_isolated", lambda *a, **k: pytest.fail("measured despite the gate")
    )
    output = tmp_path / "result.json"
    status = bench.main(["--policy-from", str(tmp_path / "policy.json"), "--output", str(output)])
    assert status == 1
    assert calls == [("pg-runtime", (policy,))]
    assert not output.exists()
    assert not (tmp_path / "result-work").exists()


def test_real_validation_checks_the_policy_environment_before_copying_anything(
    tmp_path, monkeypatch
):
    measured = _real_pair_probe(monkeypatch)
    calls = _environment_gate(monkeypatch)
    _, _, v2_path, v2 = publish_v1_and_v2(tmp_path)
    with pytest.raises(ValidationFailed, match="incompatible_policy: environment fingerprint"):
        real_validation.validate(tmp_path, tmp_path, six_method=True, policy_from=v2_path)
    assert calls == [("pg", (v2,))]
    assert measured == []


def test_real_validation_checks_both_policies_of_a_pair_before_copying_anything(
    tmp_path, monkeypatch
):
    measured = _real_pair_probe(monkeypatch)
    calls = _environment_gate(monkeypatch)
    v1_path, v1, v2_path, v2 = publish_v1_and_v2(tmp_path)
    with pytest.raises(ValidationFailed, match="incompatible_policy: environment fingerprint"):
        real_validation.validate(
            tmp_path, tmp_path, six_method=True, policy_from=v2_path, comparison_from=v1_path
        )
    assert calls == [("pg", (v2, v1))]
    assert measured == []


# --- followups 2026-10-09 ruling 10: a stalled WMI query must not become a silent wrong value -----


@pytest.fixture
def windows_cpu_query(monkeypatch):
    """Send ``_cpu_details`` down its Windows path; each PowerShell call takes the next outcome
    (a JSON payload or an exception to raise). The cache is cleared before and after."""
    calls = []
    outcomes = []

    def run(command, **kwargs):
        calls.append(command)
        outcome = outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(stdout=outcome, returncode=0)

    monkeypatch.setattr(bench.platform, "system", lambda: "Windows")
    monkeypatch.setattr(bench.subprocess, "run", run)
    bench._cpu_details.cache_clear()
    yield calls, outcomes
    bench._cpu_details.cache_clear()


def test_cpu_details_retries_a_stalled_windows_query(windows_cpu_query):
    calls, outcomes = windows_cpu_query
    timeout = bench.subprocess.TimeoutExpired(["powershell"], 10)
    outcomes.extend([timeout, '{"name": "Unit CPU   ", "physical": 8, "logical": 16}'])
    assert bench._cpu_details() == ("Unit CPU", 8, 16)
    assert bench._cpu_details() == ("Unit CPU", 8, 16)
    assert len(calls) == 2


def test_cpu_details_fails_instead_of_falling_back_when_windows_never_answers(windows_cpu_query):
    calls, outcomes = windows_cpu_query
    outcomes.extend([bench.subprocess.TimeoutExpired(["powershell"], 10)] * 3)
    with pytest.raises(RuntimeError, match="cpu identity unavailable"):
        bench._cpu_details()
    assert len(calls) == 3
    outcomes.append('{"name": "Unit CPU", "physical": 8, "logical": 16}')
    assert bench._cpu_details() == ("Unit CPU", 8, 16)


@pytest.mark.parametrize(
    ("error", "summary"),
    [
        (
            ValidationFailed("incompatible_policy: provenance policy policy version"),
            "ValidationFailed: incompatible_policy",
        ),
        (
            ValidationFailed("database_connection_failed"),
            "ValidationFailed: database_connection_failed",
        ),
        (
            ValueError("checkpoint record environment mismatch"),
            "ValueError: checkpoint record environment mismatch",
        ),
        (ValueError("C:/Users/someone/PRIVATE_MARKER.json is missing"), "ValueError"),
        (ValueError("PRIVATE_MARKER"), "ValueError"),
        (OSError(13, "Permission denied", "C:/secret"), "PermissionError"),
        (
            bench.ScenarioChildFailed("ValueError: checkpoint record environment mismatch"),
            "ScenarioChildFailed: ValueError: checkpoint record environment mismatch",
        ),
        (bench.ScenarioChildFailed(None), "ScenarioChildFailed"),
    ],
)
def test_error_summary_names_the_class_and_only_safe_reasons(error, summary):
    assert bench.error_summary(error) == summary


def test_benchmark_failure_names_its_class_and_reason(tmp_path, monkeypatch, capsys):
    def fail():
        raise ValueError("checkpoint record environment mismatch")

    monkeypatch.setattr(bench, "postgres_preflight", fail)
    assert bench.main(["--output", str(tmp_path / "out.json")]) == 1
    err = capsys.readouterr().err
    assert "ValueError: checkpoint record environment mismatch" in err
    assert "Traceback" not in err


def test_benchmark_failure_keeps_unsafe_text_out(tmp_path, monkeypatch, capsys):
    def fail():
        raise ValueError("C:/Users/someone/PRIVATE_MARKER")

    monkeypatch.setattr(bench, "postgres_preflight", fail)
    assert bench.main(["--output", str(tmp_path / "out.json")]) == 1
    err = capsys.readouterr().err
    assert "(ValueError)" in err
    assert "PRIVATE_MARKER" not in err


def test_a_failed_scenario_child_reports_why(tmp_path, monkeypatch):
    seen, scenarios = _isolated_runner_probe(monkeypatch, tmp_path)
    stderr = "Provenance benchmark failed (ValueError: checkpoint record environment mismatch)\n"
    monkeypatch.setattr(
        bench,
        "_run_scenario_child",
        lambda store, scenario_hash, **kwargs: SimpleNamespace(returncode=1, stderr=stderr),
    )
    with pytest.raises(bench.ScenarioChildFailed) as failed:
        bench.run_matrix_isolated(
            tmp_path,
            scenarios,
            methods=("postgres_full",),
            policy_from="v2.json",
            policy_sha256="a",
        )
    assert failed.value.detail == "ValueError: checkpoint record environment mismatch"


def test_a_failed_scenario_child_never_relays_unchecked_text(tmp_path, monkeypatch):
    seen, scenarios = _isolated_runner_probe(monkeypatch, tmp_path)
    monkeypatch.setattr(
        bench,
        "_run_scenario_child",
        lambda store, scenario_hash, **kwargs: SimpleNamespace(
            returncode=1, stderr="Traceback ...\nOSError: C:/Users/someone/PRIVATE_MARKER\n"
        ),
    )
    with pytest.raises(bench.ScenarioChildFailed) as failed:
        bench.run_matrix_isolated(
            tmp_path,
            scenarios,
            methods=("postgres_full",),
            policy_from="v2.json",
            policy_sha256="a",
        )
    assert failed.value.detail is None
