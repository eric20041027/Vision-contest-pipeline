"""Evaluate an exact immutable calibration policy on disjoint live PostgreSQL seeds.

This module deliberately has no dependency on calibration or numerical fitting.
The public row validator is also used by the calibration entrypoint.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mlverify.artifact import store
from mlverify.core.atomic import write_once_text
from mlverify.core.errors import MLverifyError, ValidationFailed
from mlverify.core.hashing import sha256_file, sha256_text
from mlverify.provenance.graph import build_graph
from mlverify.provenance.index import graph_hash
from mlverify.provenance.policy_bands import edges_decade
from mlverify.provenance.strategy import (
    CALIBRATION_SEEDS,
    HELDOUT_SEEDS,
    HELDOUT_V2_SEEDS,
    POLICY_VERSION,
    POLICY_VERSION_V2,
    CalibrationEvidence,
    MaintenanceFeatures,
    ProvenancePolicy,
    _object_without_duplicate_keys,
    _policy_sha256,
    calibration_text,
    load_policy_artifact,
    policy_from_payload,
    select_strategy,
    write_policy_artifact,
)

if __package__:
    from . import adaptive_benchmark as benchmark
    from .workloads import Scenario, build_scenario, scenario_matrix
else:
    import adaptive_benchmark as benchmark
    from workloads import Scenario, build_scenario, scenario_matrix

FIXED_METHODS = ("postgres_full", "postgres_incremental")
EVALUATION_METHODS = (*FIXED_METHODS, "postgres_adaptive")
HELDOUT_V2_METHODS = (*EVALUATION_METHODS, "postgres_adaptive_v1")
_ADAPTIVE_METHODS = ("postgres_adaptive", "postgres_adaptive_v1")
_REQUESTED = {
    "postgres_full": "full",
    "postgres_incremental": "incremental",
    "postgres_adaptive": "auto",
    "postgres_adaptive_v1": "auto",
}
_STORAGE = "PostgreSQL pg_database_size plus mlverify_provenance total relation and index bytes"


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValidationFailed("invalid_arguments") from None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Environment(_Strict):
    system: Literal["Windows", "Linux", "Darwin"]
    # OS release and build, as emitted by runtime_environment(); free text because every
    # platform formats them differently (Windows "11" / "10.0.26200", Linux kernel strings).
    system_release: str = Field(min_length=1)
    system_version: str = Field(min_length=1)
    machine: Literal["AMD64", "x86_64", "arm64", "aarch64", "ARM64"]
    python_version: str = Field(pattern=r"^3\.12\.\d+$")
    python_implementation: Literal["CPython"]
    cpu_count: int = Field(gt=0)
    cpu_model: str = Field(min_length=1)
    physical_cpu_cores: int = Field(gt=0)
    logical_cpu_count: int = Field(gt=0)
    ram_bytes: int = Field(gt=0)
    disk_path: str = Field(min_length=1)
    disk_total_bytes: int = Field(gt=0)
    disk_free_bytes: int = Field(ge=0)
    sqlite_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    mlverify_commit: str = Field(pattern=r"^(?:[0-9a-f]{40}|unavailable)$")
    postgresql_major: Literal[17]
    postgresql_version: int = Field(ge=170000, lt=180000)
    postgresql_server_version: str = Field(min_length=1)
    deployment_kind: Literal["native_portable", "container"]
    image_digest: None
    image_digest_source: Literal["not_applicable", "unavailable"]
    operator_declared_image_digest: str | None = Field(
        default=None, pattern=r"^sha256:[0-9a-f]{64}$"
    )
    operator_declared_image_digest_source: Literal["operator_declared_unverified"] | None
    environment_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    backend_schema_version: Literal[1]

    @model_validator(mode="after")
    def _deployment_provenance(self):
        declared = self.operator_declared_image_digest is not None
        if self.deployment_kind == "native_portable":
            if (
                self.image_digest_source != "not_applicable"
                or declared
                or self.operator_declared_image_digest_source is not None
            ):
                raise ValueError("invalid native deployment evidence")
        elif self.image_digest_source != "unavailable" or declared != (
            self.operator_declared_image_digest_source is not None
        ):
            raise ValueError("invalid container deployment evidence")
        return self


class _Sample(_Strict):
    maintenance_ms: float = Field(gt=0)
    status_ms: float = Field(ge=0)
    impact_ms: float = Field(ge=0)
    explain_ms: float = Field(ge=0)
    graph_parity: Literal[True]
    graph_hash_parity: Literal[True]
    status_parity: Literal[True]
    head_parity: Literal[True]
    graph_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    database_bytes: int = Field(ge=0)
    provenance_total_relation_bytes: int = Field(ge=0)
    index_bytes: int = Field(ge=0)
    storage_measurement: Literal[_STORAGE]
    requested_strategy: Literal["full", "incremental", "auto"]
    selected_strategy: Literal["FULL", "INCREMENTAL", "NO_OP"]
    strategy_reason: Literal[
        "requested_full",
        "requested_incremental",
        "verified_zero_semantic_changes",
        "calibrated_incremental_lower_confident_cost",
        "calibrated_full_lower_or_uncertain_cost",
        "fallback_policy_absent_full",
    ]
    policy_version: Literal["safe-fallback-v1", "postgres-adaptive-v1", "postgres-adaptive-v2"]
    estimated_incremental_ms: float | None = Field(ge=0)
    estimated_full_ms: float | None = Field(ge=0)
    dirty_entities: int = Field(ge=0)


class BenchmarkRow(_Sample):
    """Complete allowlist for Task 10 PostgreSQL rows, including nested samples."""

    # Aggregate rows have percentiles in place of the four individual timings.
    maintenance_ms: float = Field(default=1.0, exclude=True)
    status_ms: float = Field(default=0.0, exclude=True)
    impact_ms: float = Field(default=0.0, exclude=True)
    explain_ms: float = Field(default=0.0, exclude=True)
    schema_version: Literal[1]
    method: Literal[
        "postgres_full", "postgres_incremental", "postgres_adaptive", "postgres_adaptive_v1"
    ]
    policy_id: str | None = None
    policy_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    scenario_id: str = Field(pattern=r"^scaled-\d+-\d+-[0-9a-f]{16}$")
    scenario_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    track: Literal["scaled"]
    seed: int
    topology: Literal["chain", "branched"]
    entities: int = Field(ge=32)
    change_ratio: float = Field(ge=0, le=1)
    realized_change_ratio: float = Field(ge=0, le=1)
    sample_entities: int = Field(gt=0)
    changed_samples: int = Field(ge=0)
    total_entities: int = Field(gt=0)
    total_edges: int = Field(ge=0)
    total_changes: int = Field(ge=0)
    historical_changes: int = Field(ge=0)
    head_count: int = Field(ge=0)
    environment: _Environment
    status: Literal["ok"]
    failure: None
    samples: list[_Sample] = Field(min_length=1)
    repetitions: int = Field(gt=0)
    parity_rate: Literal[1.0]
    explain_analyze: list[dict] = Field(min_length=1)
    explain_analyze_sanitized: list[dict] = Field(min_length=1)
    explain_scope: Literal["first executed DML row for each SQL statement shape"]
    instrumentation: Literal[
        "separate fresh state; first DML row per SQL shape; rollback; excluded from timings"
    ]
    query_measurement: Literal["public status API; impact/explain include graph load as in CLI"]
    warmup: Literal["baseline rebuilt before each sample; no timed warmup; OS caches may be warm"]
    maintenance_p50_ms: float = Field(gt=0)
    maintenance_p95_ms: float = Field(gt=0)
    status_p50_ms: float = Field(ge=0)
    status_p95_ms: float = Field(ge=0)
    impact_p50_ms: float = Field(ge=0)
    impact_p95_ms: float = Field(ge=0)
    explain_p50_ms: float = Field(ge=0)
    explain_p95_ms: float = Field(ge=0)
    dirty_ratio: float = Field(ge=0, le=1)
    throughput_samples_per_second: float = Field(ge=0)

    def features(self):
        return MaintenanceFeatures.model_validate(
            {key: getattr(self, key) for key in MaintenanceFeatures.model_fields}
        )


@dataclass(frozen=True)
class RowFamily:
    """A workload family's row model, the scenario a row names, and the row fields its
    generator pins without building any fixture."""

    row: type[BenchmarkRow]
    scenario: Callable[[BenchmarkRow], Scenario]
    fields: Callable[[Scenario], dict[str, int]]


def _scaled_fields(scenario):
    sample_entities, changed_samples = scenario_counts(scenario)
    return {"sample_entities": sample_entities, "changed_samples": changed_samples}


SCALED = RowFamily(
    BenchmarkRow,
    lambda row: Scenario(row.entities, row.change_ratio, row.topology, row.seed),
    _scaled_fields,
)


def validate_rows(rows, *, seeds, methods):
    """Reject incomplete/mixed/failed inputs before any fit, publication or aggregate."""
    try:
        expected = expected_scenarios(seeds)
    except ValueError:
        raise ValidationFailed("invalid_benchmark_rows") from None
    return validate_family_rows(rows, expected, methods=methods, family=SCALED)


def validate_family_rows(rows, expected, *, methods, family):
    """``validate_rows`` for any family: exactly ``expected`` (scenario hash -> scenario)
    x ``methods``, every row complete, consistent and from one environment."""
    try:
        validated = [family.row.model_validate(row) for row in rows]
        if not validated or {r.seed for r in validated} != {s.seed for s in expected.values()}:
            raise ValueError
        groups = {}
        environments = set()
        ids = set()
        workloads = set()
        for row in validated:
            scenario = family.scenario(row)
            if (row.scenario_id, row.scenario_hash) != (
                scenario.scenario_id,
                scenario.scenario_hash,
            ):
                raise ValueError
            if row.method not in methods:
                raise ValueError
            group = groups.setdefault(row.scenario_hash, {})
            if row.method in group:
                raise ValueError
            group[row.method] = row
            row.features()
            if (
                row.repetitions != len(row.samples)
                or row.repetitions != scenario.repetitions
                or any(getattr(row, key) != value for key, value in family.fields(scenario).items())
                or (row.selected_strategy == "NO_OP") != (row.changed_samples == 0)
                or (row.changed_samples == 0 and row.dirty_entities != 0)
                or row.dirty_ratio != row.dirty_entities / row.total_entities
                or row.realized_change_ratio != row.changed_samples / row.sample_entities
                or row.total_changes != row.historical_changes + row.changed_samples
                or benchmark.sanitize_explain(row.explain_analyze) != row.explain_analyze_sanitized
                or not _safe_raw_explain(row.explain_analyze)
                or not any(plan for plan in row.explain_analyze)
            ):
                raise ValueError
            for operation in benchmark.OPERATIONS:
                values = sorted(getattr(s, operation + "_ms") for s in row.samples)
                if (
                    getattr(row, operation + "_p50_ms") != statistics.median(values)
                    or getattr(row, operation + "_p95_ms")
                    != values[round(0.95 * (len(values) - 1))]
                ):
                    raise ValueError
            for sample in row.samples:
                for key in (*benchmark.DECISION_FIELDS, "graph_hash", "dirty_entities"):
                    if getattr(sample, key) != getattr(row, key):
                        raise ValueError
            expected_requested = _REQUESTED[row.method]
            if row.requested_strategy != expected_requested:
                raise ValueError
            if row.method in _ADAPTIVE_METHODS:
                if row.policy_id is None or row.policy_sha256 is None:
                    raise ValueError
            elif row.policy_id is not None or row.policy_sha256 is not None:
                raise ValueError
            if row.method in FIXED_METHODS:
                decision = select_strategy(expected_requested, row.features(), None)
                if (row.selected_strategy, row.strategy_reason) != (
                    decision.selected_strategy.value,
                    decision.reason,
                ):
                    raise ValueError
            environments.add(
                (
                    row.environment.environment_fingerprint,
                    row.environment.postgresql_major,
                    row.environment.backend_schema_version,
                    row.schema_version,
                )
            )
        for group in groups.values():
            if set(group) != set(methods):
                raise ValueError
            first = next(iter(group.values()))
            if first.scenario_id in ids or first.workload_hash in workloads:
                raise ValueError
            ids.add(first.scenario_id)
            workloads.add(first.workload_hash)
            for row in group.values():
                if (
                    row.features() != first.features()
                    or row.workload_hash != first.workload_hash
                    or row.graph_hash != first.graph_hash
                    or row.repetitions != first.repetitions
                ):
                    raise ValueError
        if len(environments) != 1 or set(groups) != set(expected):
            raise ValueError
        return {key: groups[key] for key in sorted(groups)}
    except (TypeError, ValueError, KeyError, AttributeError):
        raise ValidationFailed("invalid_benchmark_rows") from None


def _safe_raw_explain(value) -> bool:
    """Raw plan evidence may retain PostgreSQL fields but never sensitive content."""
    try:
        benchmark.validate_raw_explain(value)
        return True
    except ValueError:
        return False


def expected_scenarios(seeds):
    """Pinned normative manifest, independent of benchmark runner defaults."""
    if tuple(seeds) not in (CALIBRATION_SEEDS, HELDOUT_SEEDS, HELDOUT_V2_SEEDS):
        raise ValueError("invalid scenario partition")
    scenarios = scenario_matrix(
        seeds=seeds,
        entities=(1000, 10000, 100000),
        ratios=(0, 0.001, 0.01, 0.05, 0.10, 0.25, 0.50, 0.90, 1.0),
        topologies=("chain", "branched"),
    )
    return {row.scenario_hash: row for row in sorted(scenarios, key=lambda s: s.scenario_hash)}


def scenario_counts(scenario):
    """Pinned v1 generator arithmetic; no canonical files or large fixtures are built."""
    sample_entities = (scenario.entities - 20) // 3
    return sample_entities, round(sample_entities * scenario.change_ratio)


def validate_calibration_manifest(evidence):
    """Bind normative coverage to every eligible fit identity and workload association."""
    expected = expected_scenarios(CALIBRATION_SEEDS)
    eligible = {key: scenario for key, scenario in expected.items() if scenario_counts(scenario)[1]}
    if (
        evidence.scenario_hashes != tuple(expected)
        or evidence.scenario_ids != tuple(s.scenario_id for s in expected.values())
        or evidence.scenario_repetitions != tuple(s.repetitions for s in expected.values())
        or evidence.scenario_workload_hashes is None
        or evidence.observations is None
        or tuple(row.scenario_hash for row in evidence.observations) != tuple(eligible)
    ):
        raise ValueError("invalid normative calibration manifest")
    workloads = dict(zip(evidence.scenario_hashes, evidence.scenario_workload_hashes, strict=True))
    for row in evidence.observations:
        scenario = eligible[row.scenario_hash]
        if (
            row.scenario_id != scenario.scenario_id
            or row.seed != scenario.seed
            or row.changed_samples != scenario_counts(scenario)[1]
            or row.workload_hash != workloads[row.scenario_hash]
        ):
            raise ValueError("invalid normative calibration observation")


def paired_observations(rows):
    groups = validate_rows(rows, seeds=CALIBRATION_SEEDS, methods=FIXED_METHODS)
    result = []
    for group in groups.values():
        full, incremental = (group[name] for name in FIXED_METHODS)
        if full.changed_samples == 0 or (
            full.selected_strategy != "FULL" or incremental.selected_strategy != "INCREMENTAL"
        ):
            continue
        result.append(
            {
                **full.features().model_dump(),
                "scenario_id": full.scenario_id,
                "scenario_hash": full.scenario_hash,
                "workload_hash": full.workload_hash,
                "seed": full.seed,
                "incremental_p50_ms": incremental.maintenance_p50_ms,
                "full_p50_ms": full.maintenance_p50_ms,
                "environment_fingerprint": full.environment.environment_fingerprint,
                "backend_schema_version": full.environment.backend_schema_version,
                "postgresql_major": full.environment.postgresql_major,
                "benchmark_schema_version": full.schema_version,
            }
        )
    return result


# The wrapper documents a policy can come in (spec 2026-10-09 §4.4): v1 inside the
# calibration it was fitted from, v2 published from that calibration plus the band comparison.
_POLICY_DOCUMENTS = {
    "postgres-provenance-calibration-v1": (
        frozenset({"kind", "policy", "calibration", "empirical_crossover"}),
        POLICY_VERSION,
    ),
    "postgres-provenance-policy-v2": (
        frozenset({"kind", "policy", "calibration", "empirical_crossover", "band_comparison"}),
        POLICY_VERSION_V2,
    ),
}


def _check_band_comparison(directory: Path, record, policy) -> None:
    """The v2 document names the comparison that chose its band; it must still say so."""
    if set(record) != {"path", "sha256", "winner"} or Path(record["path"]).name != record["path"]:
        raise ValueError
    path = directory / record["path"]
    comparison = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_object_without_duplicate_keys
    )
    if (
        sha256_file(path) != record["sha256"]
        or comparison.get("kind") != "postgres-provenance-band-comparison-v1"
        or comparison.get("winner") != record["winner"]
        or record["winner"] != policy.band.kind
        or comparison.get("calibration_sha256") != policy.calibration_sha256
    ):
        raise ValueError


def load_calibration(path: Path):
    """Read embedded policy, then verify it against the immutable on-disk artifact."""
    try:
        path = Path(path)
        document = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_object_without_duplicate_keys
        )
        keys, version = _POLICY_DOCUMENTS[document["kind"]]
        if set(document) != keys:
            raise ValueError
        policy = policy_from_payload(document["policy"])
        if policy.policy_version != version:
            raise ValueError
        evidence = CalibrationEvidence.model_validate(document["calibration"])
        validate_calibration_manifest(evidence)
        first = evidence.observations[0]
        verified = load_policy_artifact(
            path.parent / (path.stem + "-artifacts"),
            policy.id,
            environment_fingerprint=first.environment_fingerprint,
            postgresql_major=first.postgresql_major,
            backend_schema_version=first.backend_schema_version,
            benchmark_schema_version=first.benchmark_schema_version,
        )
        if (
            verified != policy
            or document["policy"] != verified.model_dump(mode="json")
            or sha256_text(calibration_text(evidence)) != policy.calibration_sha256
            or len(evidence.observations) != policy.training_row_count
            or document["empirical_crossover"] != empirical_crossover(evidence)
        ):
            raise ValueError
        if "band_comparison" in document:
            _check_band_comparison(path.parent, document["band_comparison"], verified)
        return verified, evidence
    except (OSError, TypeError, ValueError, KeyError, MLverifyError):
        raise ValidationFailed("invalid_calibration_artifact") from None


def policy_file_sha256(policy_from: Path, policy: ProvenancePolicy) -> str:
    """Return the verified immutable policy payload hash, not the wrapper hash."""
    try:
        policy_from = Path(policy_from)
        manifest = store.load_manifest(
            policy_from.parent / (policy_from.stem + "-artifacts"),
            "provenance_policy",
            policy.id,
        )
        digest = next(entry.sha256 for entry in manifest.files if entry.name == "policy.json")
        if digest != _policy_sha256(policy):
            raise ValueError
        return digest
    except (OSError, ValueError, MLverifyError, StopIteration):
        raise ValidationFailed("invalid_calibration_artifact") from None


def empirical_crossover(evidence: CalibrationEvidence) -> dict[str, object]:
    """Report observed p50 preference changes within fixed multivariate slices.

    This intentionally does not collapse a multivariate model into a global scalar
    threshold. It reports only measured ratios and does not interpolate.
    """
    scenarios = expected_scenarios(CALIBRATION_SEEDS)
    grouped: dict[tuple[str, int, int], list[dict[str, object]]] = {}
    for observation in evidence.observations or ():
        scenario = scenarios[observation.scenario_hash]
        grouped.setdefault((scenario.topology, scenario.entities, scenario.seed), []).append(
            {
                "change_ratio": float(scenario.change_ratio),
                "realized_change_ratio": observation.changed_samples / scenario_counts(scenario)[0],
                "incremental_p50_ms": observation.incremental_p50_ms,
                "full_p50_ms": observation.full_p50_ms,
                "preferred_method": (
                    "postgres_full"
                    if observation.full_p50_ms <= observation.incremental_p50_ms
                    else "postgres_incremental"
                ),
            }
        )
    slices = []
    for (topology, entities, seed), rows in sorted(grouped.items()):
        rows.sort(key=lambda row: row["change_ratio"])
        full_position = next(
            (index for index, row in enumerate(rows) if row["preferred_method"] == "postgres_full"),
            None,
        )
        if full_position is None:
            crossover = {
                "status": "not_observed",
                "last_incremental_preferred_ratio": (rows[-1]["change_ratio"] if rows else None),
                "first_full_preferred_ratio": None,
            }
        else:
            crossover = {
                "status": "observed",
                "last_incremental_preferred_ratio": (
                    rows[full_position - 1]["change_ratio"] if full_position else None
                ),
                "first_full_preferred_ratio": rows[full_position]["change_ratio"],
            }
        slices.append(
            {
                "topology": topology,
                "entities": entities,
                "seed": seed,
                "observations": rows,
                "crossover": crossover,
            }
        )
    return {
        "schema_version": 1,
        "kind": "empirical-feature-slice-crossovers",
        "algorithm": (
            "within each fixed topology/entities/seed slice, sort measured nonzero "
            "change ratios and report the first postgres_full p50 <= postgres_incremental "
            "p50 observation; no interpolation; retain all observations"
        ),
        "global_threshold": None,
        "fixed_feature_dimensions": ["topology", "entities", "seed"],
        "varied_feature": "change_ratio",
        "slices": slices,
    }


def prepare_workload(workload, policy, evidence, comparisons=()):
    """Install the policies before the baseline; rebuild the candidate oracle outside measured
    runs. A comparison policy (spec 2026-10-09 §6.3) must share the primary's calibration, so
    one pinned calibration copy serves both."""
    evidence_path = workload.data / "policy-inputs" / "calibration.json"
    write_once_text(evidence_path, calibration_text(evidence))
    write_policy_artifact(workload.data, policy, evidence_path)
    for comparison in comparisons:
        if comparison.calibration_sha256 != policy.calibration_sha256:
            raise ValidationFailed("invalid_policy_workload_oracle")
        write_policy_artifact(workload.data, comparison, evidence_path)
    baseline = build_graph(workload.data, workload.configs)
    with tempfile.TemporaryDirectory(prefix="mlverify-policy-oracle-") as temporary:
        data, configs = workload.clone(Path(temporary))
        workload.publish(data)
        expected = build_graph(data, configs)
    if (
        baseline.gaps
        or expected.gaps
        or any(e.broken_reason for graph in (baseline, expected) for e in graph.entities.values())
    ):
        raise ValidationFailed("invalid_policy_workload_oracle")
    return replace(
        workload,
        expected=expected,
        workload_hash=sha256_text(
            workload.scenario.scenario_hash + graph_hash(baseline) + graph_hash(expected)
        ),
    )


def collect_rows(
    root,
    scenarios,
    *,
    methods,
    pg_runtime,
    policy=None,
    evidence=None,
    policy_from=None,
    comparison=None,
    comparison_from=None,
    isolated=False,
):
    if isolated:
        policy_sha256 = policy_file_sha256(policy_from, policy) if policy is not None else None
        kwargs = {
            "methods": methods,
            "pg_runtime": pg_runtime,
            "policy_from": policy_from,
            "policy_sha256": policy_sha256,
        }
        if comparison is not None:
            kwargs["comparison_from"] = comparison_from
            kwargs["comparison_sha256"] = policy_file_sha256(comparison_from, comparison)
        return benchmark.run_matrix_isolated(root, scenarios, **kwargs)
    rows = []
    policy_digest = _policy_sha256(policy) if policy else None
    comparison_digest = _policy_sha256(comparison) if comparison else None
    for scenario in scenarios:
        with tempfile.TemporaryDirectory(prefix="scenario-", dir=root) as temporary:
            workload = build_scenario(Path(temporary) / "fixture", scenario)
            if policy is not None:
                workload = (
                    prepare_workload(workload, policy, evidence)
                    if comparison is None
                    else prepare_workload(workload, policy, evidence, (comparison,))
                )
            for method in methods:
                method_policy, method_sha256 = benchmark.policy_for(
                    method, policy, policy_digest, comparison, comparison_digest
                )
                rows.append(
                    benchmark.run_method(
                        workload,
                        method,
                        pg_runtime=pg_runtime,
                        policy_id=method_policy,
                        policy_sha256=method_sha256,
                    ).to_dict()
                )
    return rows


class EvaluationResult(_Strict):
    policy_id: str
    policy_sha256: str
    parity_rate: float
    overlap_count: int
    scenario_count: int
    median_ratio: float
    p95_ratio: float
    median_gate_pass: bool
    p95_gate_pass: bool
    performance_pass: bool
    every_scenario_pass: bool
    aggregate_maintenance_ms: dict[str, dict[str, float]]
    scenarios: list[dict]
    empirical_crossover: dict[str, object]


def _leakage(evidence, heldout_rows) -> int:
    """Distinct calibration scenarios a held-out row names by id, scenario hash or workload."""
    identities = {
        "scenario_id": dict(zip(evidence.scenario_ids, evidence.scenario_hashes, strict=True)),
        "scenario_hash": {value: value for value in evidence.scenario_hashes},
        "workload_hash": dict(
            zip(evidence.scenario_workload_hashes, evidence.scenario_hashes, strict=True)
        ),
    }
    overlaps = set()
    for row in heldout_rows:
        if isinstance(row, dict):
            for field, lookup in identities.items():
                value = row.get(field)
                if isinstance(value, str) and value in lookup:
                    overlaps.add(lookup[value])
    return len(overlaps)


def _check_adaptive_row(adaptive, policy, policy_sha256) -> None:
    """The row ran under this policy and its decision is the one the policy makes."""
    env = adaptive.environment
    if (
        env.environment_fingerprint != policy.environment_fingerprint
        or env.postgresql_major != policy.postgresql_major
        or env.backend_schema_version != policy.backend_schema_version
        or adaptive.schema_version != policy.benchmark_schema_version
    ):
        raise ValidationFailed("incompatible_policy")
    decision = select_strategy("auto", adaptive.features(), policy)
    if (
        adaptive.policy_id != policy.id
        or adaptive.policy_sha256 != policy_sha256
        or adaptive.selected_strategy != decision.selected_strategy.value
        or adaptive.strategy_reason != decision.reason
        or adaptive.policy_version != policy.policy_version
        or adaptive.estimated_incremental_ms != decision.estimated_incremental_ms
        or adaptive.estimated_full_ms != decision.estimated_full_ms
    ):
        raise ValidationFailed("policy_decision_mismatch")


def _aggregates(pooled) -> dict[str, dict[str, float]]:
    return {
        method: {
            "p50": statistics.median(values),
            "p95": sorted(values)[round(0.95 * (len(values) - 1))],
        }
        for method, values in pooled.items()
    }


def _gate_ratios(aggregates, method) -> tuple[float, float]:
    median_ratio = aggregates[method]["p50"] / min(aggregates[m]["p50"] for m in FIXED_METHODS)
    p95_ratio = aggregates[method]["p95"] / min(aggregates[m]["p95"] for m in FIXED_METHODS)
    if not all(math.isfinite(value) for value in (median_ratio, p95_ratio)):
        raise ValidationFailed("invalid_evaluation_aggregate")
    return median_ratio, p95_ratio


def evaluate_policy(policy_from, heldout_rows) -> EvaluationResult:
    policy, evidence = load_calibration(policy_from)
    policy_from = Path(policy_from)
    policy_sha256 = policy_file_sha256(policy_from, policy)
    # Use complete verified coverage, including NO_OP scenarios excluded from fit.
    # Count distinct calibration scenarios, not repeated methods or identity aliases.
    overlaps = _leakage(evidence, heldout_rows)
    if overlaps:
        raise ValidationFailed("workload_leakage", fields={"overlap_count": overlaps})
    groups = validate_rows(heldout_rows, seeds=HELDOUT_SEEDS, methods=EVALUATION_METHODS)
    ratios50, ratios95, reports = [], [], []
    pooled = {method: [] for method in EVALUATION_METHODS}
    for scenario_hash, group in groups.items():
        adaptive = group["postgres_adaptive"]
        _check_adaptive_row(adaptive, policy, policy_sha256)
        fixed = [group[method] for method in FIXED_METHODS]
        ratio50 = adaptive.maintenance_p50_ms / min(r.maintenance_p50_ms for r in fixed)
        ratio95 = adaptive.maintenance_p95_ms / min(r.maintenance_p95_ms for r in fixed)
        ratios50.append(ratio50)
        ratios95.append(ratio95)
        for method, row in group.items():
            pooled[method].extend(sample.maintenance_ms for sample in row.samples)
        reports.append(
            {
                "scenario_hash": scenario_hash,
                "median_ratio": ratio50,
                "p95_ratio": ratio95,
                "selected_strategy": adaptive.selected_strategy,
            }
        )
    # Normative gates use each method's pooled held-out latency distribution.
    # Retain per-scenario regressions as a separate conservative diagnostic.
    aggregates = _aggregates(pooled)
    median_ratio, p95_ratio = _gate_ratios(aggregates, "postgres_adaptive")
    return EvaluationResult(
        policy_id=policy.id,
        policy_sha256=policy_sha256,
        parity_rate=1.0,
        overlap_count=0,
        scenario_count=len(groups),
        median_ratio=median_ratio,
        p95_ratio=p95_ratio,
        median_gate_pass=median_ratio <= 1.05,
        p95_gate_pass=p95_ratio <= 1.10,
        performance_pass=median_ratio <= 1.05 and p95_ratio <= 1.10,
        every_scenario_pass=all(ratio <= 1.05 for ratio in ratios50)
        and all(ratio <= 1.10 for ratio in ratios95),
        aggregate_maintenance_ms=aggregates,
        scenarios=reports,
        empirical_crossover=empirical_crossover(evidence),
    )


DIAGNOSTIC_RATIO = 1.05  # spec 2026-10-09 §7.3: a scenario is "slow" above this p50 ratio


class PolicyEvaluation(_Strict):
    method: str
    policy_id: str
    policy_sha256: str
    policy_version: str
    median_ratio: float
    p95_ratio: float
    median_gate_pass: bool
    p95_gate_pass: bool
    performance_pass: bool
    non_no_op_scenarios: int
    scenarios_over: int
    worst_ratio: float | None
    by_decade: dict[str, dict[str, object]]
    scenarios: list[dict]


class HeldoutV2Result(_Strict):
    seeds: list[int]
    parity_rate: float
    overlap_count: int
    scenario_count: int
    v2: PolicyEvaluation
    v1: PolicyEvaluation
    h1: bool
    h1a: bool
    aggregate_maintenance_ms: dict[str, dict[str, float]]
    empirical_crossover: dict[str, object]


def _policy_evaluation(method, policy, policy_sha256, aggregates, reports) -> PolicyEvaluation:
    median_ratio, p95_ratio = _gate_ratios(aggregates, method)
    active = [report for report in reports if report["selected_strategy"] != "NO_OP"]
    by_decade: dict[str, dict[str, object]] = {}
    for report in reports:
        cell = by_decade.setdefault(
            str(report["decade"]),
            {"scenarios": 0, "over": 0, "worst_ratio": None, "selected": {}},
        )
        selected = cell["selected"]
        selected[report["selected_strategy"]] = selected.get(report["selected_strategy"], 0) + 1
        if report["selected_strategy"] == "NO_OP":
            continue
        cell["scenarios"] += 1
        cell["over"] += int(report["median_ratio"] > DIAGNOSTIC_RATIO)
        worst = cell["worst_ratio"]
        cell["worst_ratio"] = (
            report["median_ratio"] if worst is None else max(worst, report["median_ratio"])
        )
    return PolicyEvaluation(
        method=method,
        policy_id=policy.id,
        policy_sha256=policy_sha256,
        policy_version=policy.policy_version,
        median_ratio=median_ratio,
        p95_ratio=p95_ratio,
        median_gate_pass=median_ratio <= 1.05,
        p95_gate_pass=p95_ratio <= 1.10,
        performance_pass=median_ratio <= 1.05 and p95_ratio <= 1.10,
        non_no_op_scenarios=len(active),
        scenarios_over=sum(report["median_ratio"] > DIAGNOSTIC_RATIO for report in active),
        worst_ratio=max((report["median_ratio"] for report in active), default=None),
        by_decade=dict(sorted(by_decade.items(), key=lambda item: int(item[0]))),
        scenarios=reports,
    )


def _require_policy_pair(policy, evidence, comparison, comparison_evidence) -> None:
    """Held-out v2 sets policy v2 beside the frozen v1 fitted from the same calibration."""
    if (
        policy.policy_version != POLICY_VERSION_V2
        or comparison.policy_version != POLICY_VERSION
        or calibration_text(evidence) != calibration_text(comparison_evidence)
    ):
        raise ValidationFailed("invalid_policy_pair")


def evaluate_policies(policy_from, comparison_from, heldout_rows) -> HeldoutV2Result:
    """Held-out v2 (spec 2026-10-09 §6.3, §7): policy v2 and the frozen v1 on the same unseen
    rows. The gate is v2's; v1's numbers stand beside it; H1 and H1a compare the two."""
    policy, evidence = load_calibration(policy_from)
    comparison, comparison_evidence = load_calibration(comparison_from)
    _require_policy_pair(policy, evidence, comparison, comparison_evidence)
    overlaps = _leakage(evidence, heldout_rows)
    if overlaps:
        raise ValidationFailed("workload_leakage", fields={"overlap_count": overlaps})
    groups = validate_rows(heldout_rows, seeds=HELDOUT_V2_SEEDS, methods=HELDOUT_V2_METHODS)
    policies = {"postgres_adaptive": policy, "postgres_adaptive_v1": comparison}
    shas = {
        "postgres_adaptive": policy_file_sha256(Path(policy_from), policy),
        "postgres_adaptive_v1": policy_file_sha256(Path(comparison_from), comparison),
    }
    pooled = {method: [] for method in HELDOUT_V2_METHODS}
    reports = {method: [] for method in _ADAPTIVE_METHODS}
    for scenario_hash, group in groups.items():
        best = min(group[method].maintenance_p50_ms for method in FIXED_METHODS)
        for method in _ADAPTIVE_METHODS:
            row = group[method]
            _check_adaptive_row(row, policies[method], shas[method])
            reports[method].append(
                {
                    "scenario_hash": scenario_hash,
                    "decade": edges_decade(row.total_edges),
                    "median_ratio": row.maintenance_p50_ms / best,
                    "selected_strategy": row.selected_strategy,
                }
            )
        for method, row in group.items():
            pooled[method].extend(sample.maintenance_ms for sample in row.samples)
    aggregates = _aggregates(pooled)
    v2, v1 = (
        _policy_evaluation(method, policies[method], shas[method], aggregates, reports[method])
        for method in _ADAPTIVE_METHODS
    )

    def over(evaluation: PolicyEvaluation, decade: str) -> int:
        return int(evaluation.by_decade.get(decade, {}).get("over", 0))

    return HeldoutV2Result(
        seeds=list(HELDOUT_V2_SEEDS),
        parity_rate=1.0,
        overlap_count=0,
        scenario_count=len(groups),
        v2=v2,
        v1=v1,
        h1=v2.scenarios_over < v1.scenarios_over,
        h1a=over(v2, "3") < over(v1, "3"),
        aggregate_maintenance_ms=aggregates,
        empirical_crossover=empirical_crossover(evidence),
    )


def _heldout_v1(args) -> int:
    policy, evidence = load_calibration(args.policy_from)
    if policy.policy_version != POLICY_VERSION:
        raise ValidationFailed("invalid_policy_pair")
    pg_runtime = benchmark.postgres_preflight()
    benchmark.require_policy_environment(pg_runtime, policy)
    work_dir = args.work_dir or args.output.with_name(args.output.stem + "-work")
    rows = collect_rows(
        work_dir,
        scenario_matrix(seeds=HELDOUT_SEEDS),
        methods=EVALUATION_METHODS,
        pg_runtime=pg_runtime,
        policy=policy,
        evidence=evidence,
        policy_from=args.policy_from,
        isolated=True,
    )
    result = evaluate_policy(args.policy_from, rows)
    document = {
        "kind": "postgres-provenance-heldout-v1",
        "evaluation": result.model_dump(),
        "results": rows,
    }
    benchmark.validate_publication_explain(document)
    write_once_text(args.output, json.dumps(document, indent=2) + "\n")
    status = "OK" if result.performance_pass else "FAIL"
    print(f"VERDICT cmd=provenance.evaluate status={status}", file=sys.stderr)
    return 0 if result.performance_pass else 1


def _heldout_v2(args) -> int:
    policy, evidence = load_calibration(args.policy_from)
    comparison, comparison_evidence = load_calibration(args.comparison_policy_from)
    _require_policy_pair(policy, evidence, comparison, comparison_evidence)
    pg_runtime = benchmark.postgres_preflight()
    benchmark.require_policy_environment(pg_runtime, policy, comparison)
    work_dir = args.work_dir or args.output.with_name(args.output.stem + "-work")
    rows = collect_rows(
        work_dir,
        scenario_matrix(seeds=HELDOUT_V2_SEEDS),
        methods=HELDOUT_V2_METHODS,
        pg_runtime=pg_runtime,
        policy=policy,
        evidence=evidence,
        policy_from=args.policy_from,
        comparison=comparison,
        comparison_from=args.comparison_policy_from,
        isolated=True,
    )
    result = evaluate_policies(args.policy_from, args.comparison_policy_from, rows)
    document = {
        "kind": "postgres-provenance-heldout-v2",
        "evaluation": result.model_dump(),
        "results": rows,
    }
    benchmark.validate_publication_explain(document)
    write_once_text(args.output, json.dumps(document, indent=2) + "\n")
    status = "OK" if result.v2.performance_pass else "FAIL"
    print(
        f"VERDICT cmd=provenance.evaluate status={status} "
        f"h1={str(result.h1).lower()} h1a={str(result.h1a).lower()}",
        file=sys.stderr,
    )
    return 0 if result.v2.performance_pass else 1


def main(argv=None) -> int:
    parser = SafeArgumentParser(description=__doc__)
    parser.add_argument("--policy-from", type=Path, required=True)
    parser.add_argument("--comparison-policy-from", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path)
    try:
        args = parser.parse_args(argv)
        if args.output.exists():
            raise ValidationFailed("heldout_output_exists")
        if args.comparison_policy_from is None:
            return _heldout_v1(args)
        return _heldout_v2(args)
    except Exception as error:
        print(
            "Held-out evaluation failed (live service or verified evidence required): "
            + benchmark.error_summary(error),
            file=sys.stderr,
        )
        print("VERDICT cmd=provenance.evaluate status=FAIL", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
