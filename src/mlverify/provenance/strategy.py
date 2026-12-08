"""Deterministic adaptive maintenance selection and immutable policy artifacts."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from mlverify.artifact import store
from mlverify.artifact.schema import ArtifactSpec, InputRef, SpecRecord
from mlverify.artifact.writer import ArtifactWriter
from mlverify.core.errors import IntegrityError, MLverifyError, ValidationFailed
from mlverify.core.hashing import sha256_file, sha256_text
from mlverify.core.paths import artifact_dir, resolve_stored_path
from mlverify.provenance.backend import BackendName, RequestedStrategy, SelectedStrategy
from mlverify.provenance.policy_bands import BAND_KINDS, Band, band_allows_incremental, fit_band
from mlverify.provenance.postgres_schema import POSTGRES_SCHEMA_VERSION

POLICY_KIND = "provenance_policy"
POLICY_VERSION = "postgres-adaptive-v1"
POLICY_VERSION_V2 = "postgres-adaptive-v2"
SUPPORTED_POLICY_VERSIONS = (POLICY_VERSION, POLICY_VERSION_V2)
BENCHMARK_SCHEMA_VERSION = 1
POLICY_FILE = "policy.json"
CALIBRATION_FILE = "calibration.json"

INCREMENTAL_FEATURE_ORDER = (
    "changed_samples",
    "dirty_entities",
    "dirty_ratio",
    "total_edges",
    "head_count",
)
FULL_FEATURE_ORDER = (
    "total_entities",
    "total_edges",
    "historical_changes",
    "head_count",
)
_FEATURE_NAMES = frozenset((*INCREMENTAL_FEATURE_ORDER, *FULL_FEATURE_ORDER))
_SCENARIO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_LOWER_SHA256 = re.compile(r"^[0-9a-f]{64}$")
CALIBRATION_SEEDS = (20260913, 20260914)
HELDOUT_SEEDS = (20261001, 20261002)
# Policy v2's held-out seeds (spec 2026-10-09 §6.3): never measured before; the v1 held-out
# seeds above shaped v2's design and can no longer stand for unseen data.
HELDOUT_V2_SEEDS = (20261101, 20261102)


def _derived_policy_id(calibration_sha256: str) -> str:
    derived_id = f"postgres-adaptive-v1-{calibration_sha256[:12]}"
    return derived_id


def _derived_policy_v2_id(calibration_sha256: str) -> str:
    return f"postgres-adaptive-v2-{calibration_sha256[:12]}"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MaintenanceFeatures(_Strict):
    """Verified candidate sizes before maintenance, including planned reading repair.

    Historical changes count persisted events before this diff. Zero new events can
    still have a nonzero dirty closure when topology connects existing histories.
    """

    changed_samples: int = Field(ge=0)
    dirty_entities: int = Field(ge=0)
    total_entities: int = Field(ge=0)
    dirty_ratio: float = Field(ge=0.0, le=1.0)
    total_edges: int = Field(ge=0)
    historical_changes: int = Field(ge=0)
    head_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _valid_counts(self) -> MaintenanceFeatures:
        if self.dirty_entities > self.total_entities:
            raise ValueError("dirty_entities must not exceed total_entities")
        return self


class CalibrationObservation(MaintenanceFeatures):
    """Allowlisted paired PostgreSQL measurements; no arbitrary runtime metadata."""

    scenario_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    changed_samples: int = Field(gt=0)
    scenario_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    seed: Literal[20260913, 20260914]
    incremental_p50_ms: float = Field(gt=0)
    full_p50_ms: float = Field(gt=0)
    environment_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    backend_schema_version: Literal[1]
    postgresql_major: Literal[17]
    benchmark_schema_version: Literal[1]

    @model_validator(mode="after")
    def _ratio_matches(self) -> CalibrationObservation:
        expected = self.dirty_entities / self.total_entities if self.total_entities else 0
        if self.dirty_ratio != expected:
            raise ValueError("dirty ratio disagrees with counts")
        return self


class CalibrationEvidence(_Strict):
    """The complete permitted immutable evidence from a calibration run."""

    scenario_ids: tuple[str, ...] = Field(min_length=1)
    scenario_hashes: tuple[str, ...] = Field(min_length=1)
    observations: tuple[CalibrationObservation, ...] | None = None
    scenario_repetitions: tuple[int, ...] | None = None
    scenario_workload_hashes: tuple[str, ...] | None = None

    @field_validator("scenario_ids")
    @classmethod
    def _valid_scenario_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not _SCENARIO_ID.fullmatch(item) for item in value):
            raise ValueError("scenario_ids contain an invalid identifier")
        if len(set(value)) != len(value):
            raise ValueError("scenario_ids must be unique")
        return value

    @field_validator("scenario_hashes")
    @classmethod
    def _valid_scenario_hashes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not _LOWER_SHA256.fullmatch(item) for item in value):
            raise ValueError("scenario_hashes must be lowercase sha256 values")
        if len(set(value)) != len(value):
            raise ValueError("scenario_hashes must be unique")
        return value

    @field_validator("scenario_workload_hashes")
    @classmethod
    def _valid_workload_hashes(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is not None and (
            any(not _LOWER_SHA256.fullmatch(item) for item in value)
            or len(set(value)) != len(value)
        ):
            raise ValueError("invalid scenario workload hashes")
        return value

    @model_validator(mode="after")
    def _corresponding_entries(self) -> CalibrationEvidence:
        if len(self.scenario_ids) != len(self.scenario_hashes):
            raise ValueError("scenario_ids and scenario_hashes must have equal length")
        if self.scenario_workload_hashes is not None and (
            len(self.scenario_workload_hashes) != len(self.scenario_ids)
        ):
            raise ValueError("scenario workload hashes must cover every scenario")
        if self.scenario_repetitions is not None and (
            len(self.scenario_repetitions) != len(self.scenario_ids)
            or any(count not in (3, 7) for count in self.scenario_repetitions)
        ):
            raise ValueError("invalid scenario repetitions")
        if self.observations is not None:
            rows = self.observations
            identities = dict(zip(self.scenario_hashes, self.scenario_ids, strict=True))
            hashes = tuple(row.scenario_hash for row in rows)
            if (
                len(rows) < len(INCREMENTAL_FEATURE_ORDER) + 1
                or any(identities.get(row.scenario_hash) != row.scenario_id for row in rows)
                or hashes != tuple(sorted(set(hashes)))
                or self.scenario_hashes != tuple(sorted(self.scenario_hashes))
                or {row.seed for row in rows} != set(CALIBRATION_SEEDS)
                or len({row.workload_hash for row in rows}) != len(rows)
                or len({row.environment_fingerprint for row in rows}) != 1
            ):
                raise ValueError("invalid calibration observations")
        return self


def calibration_evidence(calibration_rows) -> CalibrationEvidence:
    """Normalize test or live paired rows before hashing, without fitting anything."""
    try:
        if isinstance(calibration_rows, CalibrationEvidence):
            return CalibrationEvidence.model_validate(calibration_rows.model_dump())
        rows = tuple(
            sorted(
                (
                    CalibrationObservation.model_validate(
                        row.model_dump() if isinstance(row, CalibrationObservation) else row
                    )
                    for row in calibration_rows
                ),
                key=lambda row: row.scenario_hash,
            )
        )
        return CalibrationEvidence(
            scenario_ids=tuple(row.scenario_id for row in rows),
            scenario_hashes=tuple(row.scenario_hash for row in rows),
            observations=rows,
        )
    except (TypeError, ValueError):
        raise ValidationFailed("invalid_calibration_rows") from None


def calibration_text(evidence: CalibrationEvidence) -> str:
    return (
        json.dumps(
            evidence.model_dump(mode="json", exclude_none=True),
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    )


class CostModel(_Strict):
    feature_order: tuple[str, ...]
    coefficients: dict[str, float]
    intercept_ms: float = 0.0

    @field_validator("feature_order")
    @classmethod
    def _valid_feature_order(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(set(value)) != len(value):
            raise ValueError("feature_order must be non-empty and unique")
        unknown = sorted(set(value) - _FEATURE_NAMES)
        if unknown:
            raise ValueError(f"unsupported cost features: {unknown}")
        return value

    @field_validator("coefficients")
    @classmethod
    def _clamp_coefficients(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not math.isfinite(coefficient) for coefficient in value.values()):
            raise ValueError("cost coefficients must be finite")
        return {name: max(0.0, float(coefficient)) for name, coefficient in value.items()}

    @field_validator("intercept_ms")
    @classmethod
    def _clamp_intercept(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("cost intercept must be finite")
        return max(0.0, float(value))

    @model_validator(mode="after")
    def _coefficient_shape(self) -> CostModel:
        if set(self.coefficients) != set(self.feature_order):
            raise ValueError("coefficients must exactly match feature_order")
        object.__setattr__(
            self,
            "coefficients",
            {name: self.coefficients[name] for name in self.feature_order},
        )
        return self

    def predict(self, features: MaintenanceFeatures) -> float:
        linear = self.intercept_ms + sum(
            self.coefficients[name] * float(getattr(features, name)) for name in self.feature_order
        )
        return max(0.0, linear)


class AdaptivePolicy(_Strict):
    policy_version: str = POLICY_VERSION
    backend: BackendName = BackendName.POSTGRESQL
    backend_schema_version: int = Field(ge=1)
    postgresql_major: int = Field(ge=1)
    benchmark_schema_version: int = Field(ge=1)
    environment_fingerprint: str = Field(min_length=1)
    calibration_sha256: str
    incremental_model: CostModel
    full_model: CostModel
    incremental_rmse_ms: float = Field(ge=0.0)
    full_rmse_ms: float = Field(ge=0.0)
    training_row_count: int = Field(ge=1)

    @field_validator("calibration_sha256")
    @classmethod
    def _valid_sha256(cls, value: str) -> str:
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("calibration_sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _fixed_feature_orders(self) -> AdaptivePolicy:
        if self.incremental_model.feature_order != INCREMENTAL_FEATURE_ORDER:
            raise ValueError("incremental model feature_order is incompatible")
        if self.full_model.feature_order != FULL_FEATURE_ORDER:
            raise ValueError("full model feature_order is incompatible")
        return self

    @property
    def id(self) -> str:
        return _derived_policy_id(self.calibration_sha256)


class AdaptivePolicyV2(_Strict):
    """Policy v2 (spec 2026-10-09 §4): v1's two cost models with a band derived from the
    calibration residuals -- relative to each estimate, or per order of magnitude of the
    graph -- chosen by the pre-registered comparison of §5."""

    policy_version: Literal["postgres-adaptive-v2"] = POLICY_VERSION_V2
    backend: BackendName = BackendName.POSTGRESQL
    backend_schema_version: int = Field(ge=1)
    postgresql_major: int = Field(ge=1)
    benchmark_schema_version: int = Field(ge=1)
    environment_fingerprint: str = Field(min_length=1)
    calibration_sha256: str
    incremental_model: CostModel
    full_model: CostModel
    band: Band
    training_row_count: int = Field(ge=1)

    @field_validator("calibration_sha256")
    @classmethod
    def _valid_sha256(cls, value: str) -> str:
        if not _LOWER_SHA256.fullmatch(value):
            raise ValueError("calibration_sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _fixed_feature_orders(self) -> AdaptivePolicyV2:
        if self.incremental_model.feature_order != INCREMENTAL_FEATURE_ORDER:
            raise ValueError("incremental model feature_order is incompatible")
        if self.full_model.feature_order != FULL_FEATURE_ORDER:
            raise ValueError("full model feature_order is incompatible")
        return self

    @property
    def id(self) -> str:
        return _derived_policy_v2_id(self.calibration_sha256)


ProvenancePolicy = AdaptivePolicy | AdaptivePolicyV2


def policy_from_payload(payload: object) -> ProvenancePolicy:
    """Validate a ``policy.json`` payload with the model its ``policy_version`` names (spec
    2026-10-09 §4.4). Any other version validates as v1 and then fails the version check of
    whoever loads it, exactly as before v2 existed."""
    if isinstance(payload, Mapping) and payload.get("policy_version") == POLICY_VERSION_V2:
        return AdaptivePolicyV2.model_validate(payload)
    return AdaptivePolicy.model_validate(payload)


class StrategyDecision(_Strict):
    requested_strategy: RequestedStrategy
    selected_strategy: SelectedStrategy
    changed_samples: int = Field(ge=0)
    dirty_entities: int = Field(ge=0)
    total_entities: int = Field(ge=0)
    dirty_ratio: float = Field(ge=0.0, le=1.0)
    total_edges: int = Field(ge=0)
    historical_changes: int = Field(ge=0)
    head_count: int = Field(ge=0)
    estimated_incremental_ms: float | None = Field(default=None, ge=0.0)
    estimated_full_ms: float | None = Field(default=None, ge=0.0)
    policy_version: str
    reason: str


@dataclass(frozen=True)
class FittedCostModel:
    model: CostModel
    rmse_ms: float
    predicted: tuple[float, ...]
    actual: tuple[float, ...]


def fit_cost_models(
    rows: Sequence[CalibrationObservation],
) -> tuple[FittedCostModel, FittedCostModel]:
    """The incremental and the full cost model, fitted as v1 fits them (nonnegative linear
    regression in frozen feature order). Nothing is validated here: callers pass a whole
    verified calibration or one fold of a cross-validation (spec 2026-10-09 §5.3).

    The numerical dependency is imported only when fitting. Held-out runners use artifact
    loading and selection, and never invoke this API.
    """
    from sklearn.linear_model import LinearRegression

    if not rows:
        raise ValueError("no calibration observations")

    def fit(order, target):
        matrix = [[float(getattr(row, feature)) for feature in order] for row in rows]
        values = [getattr(row, target) for row in rows]
        fitted = LinearRegression(positive=True).fit(matrix, values)
        model = CostModel(
            feature_order=order,
            coefficients=dict(zip(order, fitted.coef_, strict=True)),
            intercept_ms=float(fitted.intercept_),
        )
        predicted = tuple(model.predict(row) for row in rows)
        rmse = math.sqrt(
            sum((p - value) ** 2 for p, value in zip(predicted, values, strict=True)) / len(rows)
        )
        return FittedCostModel(model, rmse, predicted, tuple(values))

    return (
        fit(INCREMENTAL_FEATURE_ORDER, "incremental_p50_ms"),
        fit(FULL_FEATURE_ORDER, "full_p50_ms"),
    )


def fit_policy(calibration_rows) -> AdaptivePolicy:
    """Fit nonnegative models on calibration observations only, in frozen order."""
    evidence = calibration_evidence(calibration_rows)
    rows = evidence.observations
    assert rows
    incremental, full = fit_cost_models(rows)
    first = rows[0]
    return AdaptivePolicy(
        backend_schema_version=first.backend_schema_version,
        postgresql_major=first.postgresql_major,
        benchmark_schema_version=first.benchmark_schema_version,
        environment_fingerprint=first.environment_fingerprint,
        calibration_sha256=sha256_text(calibration_text(evidence)),
        incremental_model=incremental.model,
        full_model=full.model,
        incremental_rmse_ms=incremental.rmse_ms,
        full_rmse_ms=full.rmse_ms,
        training_row_count=len(rows),
    )


def fit_policy_v2(calibration_rows, *, band: str) -> AdaptivePolicyV2:
    """Policy v2 from the same calibration as v1: the same cost models, plus the band the
    pre-registered comparison chose (spec 2026-10-09 §4.3, §13)."""
    if band not in BAND_KINDS:
        raise ValidationFailed(f"unsupported_band: {band}")
    evidence = calibration_evidence(calibration_rows)
    rows = evidence.observations
    assert rows
    incremental, full = fit_cost_models(rows)
    try:
        fitted = fit_band(
            band,
            total_edges=[row.total_edges for row in rows],
            incremental_predicted=incremental.predicted,
            incremental_actual=incremental.actual,
            full_predicted=full.predicted,
            full_actual=full.actual,
        )
    except ValueError:
        raise ValidationFailed("invalid_calibration_rows") from None
    first = rows[0]
    return AdaptivePolicyV2(
        backend_schema_version=first.backend_schema_version,
        postgresql_major=first.postgresql_major,
        benchmark_schema_version=first.benchmark_schema_version,
        environment_fingerprint=first.environment_fingerprint,
        calibration_sha256=sha256_text(calibration_text(evidence)),
        incremental_model=incremental.model,
        full_model=full.model,
        band=fitted,
        training_row_count=len(rows),
    )


def _requested(value: RequestedStrategy | str) -> RequestedStrategy:
    if isinstance(value, RequestedStrategy):
        return value
    try:
        return RequestedStrategy(value)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed(f"unsupported_strategy: {value}") from exc


def select_strategy(
    requested: RequestedStrategy | str,
    features: MaintenanceFeatures,
    policy: ProvenancePolicy | None,
) -> StrategyDecision:
    """Select one maintenance path using only verified features and a frozen policy."""
    requested_strategy = _requested(requested)
    incremental_ms = policy.incremental_model.predict(features) if policy is not None else None
    full_ms = policy.full_model.predict(features) if policy is not None else None
    policy_version = policy.policy_version if policy is not None else "safe-fallback-v1"

    if features.changed_samples == 0 and features.dirty_entities == 0:
        selected = SelectedStrategy.NO_OP
        reason = "verified_zero_semantic_changes"
    elif requested_strategy is RequestedStrategy.INCREMENTAL:
        selected = SelectedStrategy.INCREMENTAL
        reason = "requested_incremental"
    elif requested_strategy is RequestedStrategy.FULL:
        selected = SelectedStrategy.FULL
        reason = "requested_full"
    elif policy is None:
        selected = SelectedStrategy.FULL
        reason = "fallback_policy_absent_full"
    else:
        assert incremental_ms is not None and full_ms is not None
        if isinstance(policy, AdaptivePolicyV2):
            incremental_is_confidently_lower = band_allows_incremental(
                policy.band, incremental_ms, full_ms, features.total_edges
            )
        else:
            incremental_is_confidently_lower = (
                incremental_ms + policy.incremental_rmse_ms < full_ms - policy.full_rmse_ms
            )
        selected = (
            SelectedStrategy.INCREMENTAL
            if incremental_is_confidently_lower
            else SelectedStrategy.FULL
        )
        reason = (
            "calibrated_incremental_lower_confident_cost"
            if incremental_is_confidently_lower
            else "calibrated_full_lower_or_uncertain_cost"
        )

    return StrategyDecision(
        requested_strategy=requested_strategy,
        selected_strategy=selected,
        **features.model_dump(),
        estimated_incremental_ms=incremental_ms,
        estimated_full_ms=full_ms,
        policy_version=policy_version,
        reason=reason,
    )


def _policy_spec(policy: ProvenancePolicy, calibration_path: Path) -> ArtifactSpec:
    return ArtifactSpec(
        kind=POLICY_KIND,
        id=policy.id,
        params={
            "policy_version": policy.policy_version,
            "backend": policy.backend.value,
            "backend_schema_version": str(policy.backend_schema_version),
            "postgresql_major": str(policy.postgresql_major),
            "benchmark_schema_version": str(policy.benchmark_schema_version),
            "environment_fingerprint": policy.environment_fingerprint,
            "calibration_sha256": policy.calibration_sha256,
            "policy_sha256": _policy_sha256(policy),
        },
        inputs=[
            InputRef(
                name="calibration_result",
                path=str(calibration_path),
                sha256=policy.calibration_sha256,
            )
        ],
    )


def _policy_sha256(policy: ProvenancePolicy) -> str:
    text = json.dumps(policy.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n"
    return sha256_text(text)


def _object_without_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _read_calibration(path: Path, *, committed: bool = False) -> CalibrationEvidence:
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
        return CalibrationEvidence.model_validate(payload)
    except (OSError, ValueError):
        if committed:
            raise IntegrityError("mismatch: provenance policy calibration evidence") from None
        raise ValidationFailed("bad calibration evidence") from None


def _check_calibration_policy(evidence: CalibrationEvidence, policy: ProvenancePolicy) -> None:
    if evidence.observations is None:
        return  # Task 6's original two-field manifest remains supported.
    first = evidence.observations[0]
    if (
        policy.training_row_count != len(evidence.observations)
        or policy.environment_fingerprint != first.environment_fingerprint
        or policy.postgresql_major != first.postgresql_major
        or policy.backend_schema_version != first.backend_schema_version
        or policy.benchmark_schema_version != first.benchmark_schema_version
    ):
        raise ValidationFailed("incompatible_policy: calibration metadata")


def write_policy_artifact(data_root: Path, policy: ProvenancePolicy, calibration_path: Path) -> str:
    """Publish or idempotently reuse a policy derived from one pinned calibration JSON."""
    model = AdaptivePolicyV2 if isinstance(policy, AdaptivePolicyV2) else AdaptivePolicy
    try:
        policy = model.model_validate(policy.model_dump(mode="json"))
    except (TypeError, ValueError):
        raise ValidationFailed("bad provenance policy payload") from None
    expected_version = POLICY_VERSION_V2 if model is AdaptivePolicyV2 else POLICY_VERSION
    if (
        policy.policy_version != expected_version
        or policy.backend is not BackendName.POSTGRESQL
        or policy.backend_schema_version != POSTGRES_SCHEMA_VERSION
        or policy.benchmark_schema_version != BENCHMARK_SCHEMA_VERSION
    ):
        raise _compatibility_error("publication metadata")
    calibration_path = Path(calibration_path)
    _check_calibration_policy(_read_calibration(calibration_path), policy)
    actual_sha256 = sha256_file(calibration_path)
    if actual_sha256 != policy.calibration_sha256:
        raise IntegrityError("mismatch: provenance policy calibration hash")
    if artifact_dir(Path(data_root), POLICY_KIND, policy.id).exists():
        loaded = load_policy_artifact(
            data_root,
            policy.id,
            backend=policy.backend,
            backend_schema_version=policy.backend_schema_version,
            postgresql_major=policy.postgresql_major,
            benchmark_schema_version=policy.benchmark_schema_version,
            environment_fingerprint=policy.environment_fingerprint,
        )
        if loaded != policy:
            raise IntegrityError("mismatch: provenance policy payload conflicts with existing id")
        return policy.id
    spec = _policy_spec(policy, calibration_path)
    with ArtifactWriter.create(spec, data_root=Path(data_root)) as writer:
        writer.write_json(POLICY_FILE, policy.model_dump(mode="json"))
        writer.add_file(CALIBRATION_FILE, calibration_path)
        writer.commit()
    return policy.id


def _compatibility_error(field: str) -> ValidationFailed:
    return ValidationFailed(f"incompatible_policy: provenance policy {field}")


def load_policy_artifact(
    data_root: Path,
    policy_id: str,
    *,
    backend: BackendName | str = BackendName.POSTGRESQL,
    backend_schema_version: int = POSTGRES_SCHEMA_VERSION,
    postgresql_major: int | None = None,
    benchmark_schema_version: int = BENCHMARK_SCHEMA_VERSION,
    environment_fingerprint: str | None = None,
) -> ProvenancePolicy:
    """Verify a committed policy, its source pin, and caller-supplied compatibility context."""
    data_root = Path(data_root)
    try:
        directory = artifact_dir(data_root, POLICY_KIND, policy_id)
    except (ValueError, MLverifyError):
        raise ValidationFailed("invalid: provenance policy id") from None
    if not directory.is_dir():
        raise ValidationFailed("not_found: provenance policy")
    try:
        result = store.verify(data_root, POLICY_KIND, policy_id)
        manifest = store.load_manifest(data_root, POLICY_KIND, policy_id)
    except (OSError, ValueError, MLverifyError):
        raise IntegrityError("mismatch: provenance policy manifest") from None
    if result.failed:
        raise IntegrityError("mismatch: provenance policy manifest")
    if {entry.name for entry in manifest.files} != {POLICY_FILE, CALIBRATION_FILE}:
        raise IntegrityError("mismatch: provenance policy manifest")
    try:
        record = SpecRecord.model_validate_json(
            (directory / store.SPEC).read_text(encoding="utf-8")
        )
    except (OSError, ValidationError, ValueError):
        raise IntegrityError("mismatch: provenance policy spec") from None
    try:
        payload = json.loads((directory / POLICY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise IntegrityError("mismatch: provenance policy payload") from None
    # Spec 2026-10-09 §4.4: a version this code does not know is an incompatibility, whatever
    # shape the rest of the payload has -- so say so before any model validates it. A payload
    # that names no version at all stays what it was before v2: v1 validation decides.
    if (
        isinstance(payload, Mapping)
        and "policy_version" in payload
        and payload["policy_version"] not in SUPPORTED_POLICY_VERSIONS
    ):
        raise _compatibility_error("policy version")
    try:
        policy = policy_from_payload(payload)
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise IntegrityError("mismatch: provenance policy payload") from None
    if record.spec != manifest.spec:
        raise IntegrityError("mismatch: provenance policy manifest")
    if policy.id != policy_id or manifest.spec.id != policy_id:
        raise IntegrityError("mismatch: provenance policy identity")
    if len(manifest.spec.inputs) != 1:
        raise IntegrityError("mismatch: provenance policy calibration pin")
    calibration_ref = manifest.spec.inputs[0]
    if (
        calibration_ref.name != "calibration_result"
        or calibration_ref.path is None
        or calibration_ref.sha256 != policy.calibration_sha256
    ):
        raise IntegrityError("mismatch: provenance policy calibration pin")
    expected_params = _policy_spec(
        policy, resolve_stored_path(calibration_ref.path, data_root)
    ).params
    if manifest.spec.params != expected_params:
        raise IntegrityError("mismatch: provenance policy manifest")
    if sha256_file(directory / POLICY_FILE) != manifest.spec.params["policy_sha256"]:
        raise IntegrityError("mismatch: provenance policy payload")
    copied_calibration = directory / CALIBRATION_FILE
    _check_calibration_policy(_read_calibration(copied_calibration, committed=True), policy)
    if sha256_file(copied_calibration) != policy.calibration_sha256:
        raise IntegrityError("mismatch: provenance policy calibration copy")
    source = resolve_stored_path(calibration_ref.path, data_root)
    if not source.is_file() or sha256_file(source) != policy.calibration_sha256:
        raise IntegrityError("mismatch: provenance policy calibration input")

    try:
        expected_backend = backend if isinstance(backend, BackendName) else BackendName(backend)
    except (TypeError, ValueError):
        raise _compatibility_error("backend") from None
    checks = {
        "policy version": policy.policy_version in SUPPORTED_POLICY_VERSIONS,
        "backend": policy.backend is expected_backend,
        "backend schema version": policy.backend_schema_version == backend_schema_version,
        "benchmark schema version": policy.benchmark_schema_version == benchmark_schema_version,
        "PostgreSQL major": postgresql_major is None or policy.postgresql_major == postgresql_major,
        "environment fingerprint": environment_fingerprint is None
        or policy.environment_fingerprint == environment_fingerprint,
    }
    for field, compatible in checks.items():
        if not compatible:
            raise _compatibility_error(field)
    return policy


__all__ = [
    "BENCHMARK_SCHEMA_VERSION",
    "CALIBRATION_SEEDS",
    "FULL_FEATURE_ORDER",
    "INCREMENTAL_FEATURE_ORDER",
    "HELDOUT_SEEDS",
    "HELDOUT_V2_SEEDS",
    "POLICY_KIND",
    "POLICY_VERSION",
    "POLICY_VERSION_V2",
    "SUPPORTED_POLICY_VERSIONS",
    "AdaptivePolicy",
    "AdaptivePolicyV2",
    "CalibrationEvidence",
    "CalibrationObservation",
    "CostModel",
    "FittedCostModel",
    "MaintenanceFeatures",
    "ProvenancePolicy",
    "RequestedStrategy",
    "SelectedStrategy",
    "StrategyDecision",
    "calibration_evidence",
    "calibration_text",
    "fit_cost_models",
    "fit_policy",
    "fit_policy_v2",
    "load_policy_artifact",
    "policy_from_payload",
    "select_strategy",
    "write_policy_artifact",
]
