"""Pydantic models of the measurement layer. Field names describe data shape, never a contest."""

from __future__ import annotations

import math
from typing import Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from mlverify.core.errors import RegistryError, ValidationFailed
from mlverify.data.access.schema import AccessRef, Grade
from mlverify.data.evidence_ref import EvidenceRef
from mlverify.data.tasks import get_task

PAYLOAD_FIELDS = ("boxes", "masks", "scores", "targets")

# What kind of change a pre-registered claim is about, in one place (3-6): the model's own type,
# the tuple `mlverify eval preregister` validates `--class` against, and the one class the judge
# holds to the sigma_p condition (spec 6.2 steps 4-5) all read from here.
ComponentClass = Literal["model", "tuning"]
COMPONENT_CLASSES: tuple[str, ...] = get_args(ComponentClass)
TUNING_CLASS = "tuning"


def payload_field(task: str) -> str:
    """Which ``Prediction`` field a task's predictions live in.

    Derived from the task registry (``TaskSpec.pred_payload``) so adding a task type stays a
    one-place change instead of a second closed-world mapping here.
    """
    try:
        return get_task(task).pred_payload
    except RegistryError as e:
        raise ValidationFailed(str(e)) from e


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _finite(values: list[float], what: str) -> None:
    bad = [v for v in values if not math.isfinite(v)]
    if bad:
        raise ValueError(f"{what} must be finite, got {bad[:3]}")


class PredBox(_Strict):
    x: float
    y: float
    w: float
    h: float
    category_id: int
    score: float = Field(ge=0.0, le=1.0)
    view: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _finite_geometry(self) -> PredBox:
        _finite([self.x, self.y, self.w, self.h], "box geometry")
        return self


class PredMask(_Strict):
    category_id: int
    score: float = Field(ge=0.0, le=1.0)
    view: int = Field(default=0, ge=0)
    rle: str | None = None
    polygon: list[list[float]] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _exactly_one(self) -> PredMask:
        if (self.rle is None) == (self.polygon is None):
            raise ValueError("PredMask needs exactly one of rle / polygon")
        return self

    @model_validator(mode="after")
    def _finite_polygon(self) -> PredMask:
        if self.polygon is not None:
            _finite([v for ring in self.polygon for v in ring], "mask polygon")
        return self


class Prediction(_Strict):
    sample_id: str = Field(min_length=1)
    boxes: list[PredBox] | None = None
    masks: list[PredMask] | None = None
    scores: dict[str, float] | None = None
    targets: dict[str, float] | None = None

    @field_validator("scores", "targets")
    @classmethod
    def _finite_values(cls, v: dict[str, float] | None) -> dict[str, float] | None:
        if v is not None:
            _finite(list(v.values()), "prediction values")
        return v

    @model_validator(mode="after")
    def _one_payload(self) -> Prediction:
        present = [f for f in PAYLOAD_FIELDS if getattr(self, f) is not None]
        if len(present) != 1:
            raise ValueError(f"Prediction needs exactly one payload field, got {present}")
        return self

    def payload_field(self) -> str:
        return next(f for f in PAYLOAD_FIELDS if getattr(self, f) is not None)


class RunSource(_Strict):
    framework: str = ""
    config_hash: str | None = None
    weights_hash: str | None = None
    # The export directory the run was CREATED from. Per-subset provenance lives on each
    # PredictionFile: `mlverify data export` writes one export per subset, so a run covering two
    # eval subsets legitimately has two manifests and no single run-level answer.
    export_manifest_sha: str | None = None
    notes: str = ""


class PredictionFile(_Strict):
    """One subset's canonical prediction file, as recorded on a ``RunCard``.

    ``samples`` is the number of prediction rows actually written; ``empty`` is the number of
    subset samples that have no row (det/seg may omit a sample to mean "no predictions").
    """

    path: str
    sha256: str
    samples: int
    empty: int
    format_in: str
    # The converter implementation that produced them (`Converter.version`), so a run card says
    # which reading of the framework's output these predictions came from -- a converter whose
    # parsing changes bumps its version, exactly as a metric does (3-7). Optional so run cards
    # written before this field stay loadable, and None on rows no converter wrote (fuse).
    format_version: str | None = None
    ingested_at: str
    # sha256 of the export directory's manifest.json these predictions were converted against
    # (yolo_txt and coco_results need one); None when no --export-manifest was given. Optional
    # so run cards written before this field stay loadable.
    export_manifest_sha: str | None = None


class RunCard(_Strict):
    run_id: str
    dataset: str
    samples_hash: str
    plan_id: str
    trained_on: list[str]
    source: RunSource
    created_at: str
    predictions: dict[str, PredictionFile] = Field(default_factory=dict)
    access: list[AccessRef] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def _omit_empty_evidence(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A card that attached nothing is written exactly as before 0.11.0, so an older mlverify
        still reads it (spec 2026-09-26 §3.3)."""
        data: dict[str, Any] = handler(self)
        if not self.evidence:
            data.pop("evidence", None)
        return data


class MetricResult(_Strict):
    value: float
    per_class: dict[str, float | None] | None = None
    n: int


class GuardrailInfo(_Strict):
    anchor_reading_id: str
    ok: bool


class Reading(_Strict):
    reading_id: str
    ts: str
    run_id: str
    dataset: str
    samples_hash: str
    plan_id: str
    subset: str
    metric: str
    metric_version: str
    params: dict[str, str]
    value: float
    per_class: dict[str, float | None] | None
    n_samples: int
    prediction_sha: str
    guardrail: GuardrailInfo | None = None
    provenance: Grade | None = None


class Anchor(_Strict):
    run_id: str
    reading_id: str
    value: float
    tolerance: float = Field(ge=0)
    set_at: str

    @field_validator("tolerance")
    @classmethod
    def _finite_tolerance(cls, v: float) -> float:
        # Field(ge=0) already rejects negative values and nan (nan >= 0 is False), but not +inf
        # -- an infinite tolerance would make every guardrail comparison vacuously pass (I1).
        _finite([v], "tolerance")
        return v


class PreRegistration(_Strict):
    prereg_id: str
    claim: str
    component: str
    component_class: ComponentClass
    baseline_run: str
    candidate_run: str
    metric: str
    params: dict[str, str] = Field(default_factory=dict)
    subsets: list[str]
    # 3-10: each bound is the point below which the bar stops being a bar. `t_min` may be 0 (any
    # positive delta counts) but not negative (that would count a subset the bootstrap says is
    # going the wrong way); `min_bases` must ask for at least one positive base; `sigma_ratio`
    # must be strictly positive, since 0 makes `mean_delta >= ratio * sigma_p` true for every
    # candidate. Milder than nan below, and reviewable in a yaml -- which is exactly why it has
    # been seen in one.
    t_min: float = Field(default=2.0, ge=0)
    min_bases: int = Field(default=2, ge=1)
    sigma_method: str = "splithalf"
    sigma_ratio: float = Field(default=1.0, gt=0)
    created_at: str

    @field_validator("t_min", "sigma_ratio")
    @classmethod
    def _finite_threshold(cls, v: float) -> float:
        # The bounds above already reject nan (every comparison with it is False) and -inf; this
        # catches +inf, a bar nothing can clear rather than one anything can. Mirrors
        # Anchor.tolerance.
        _finite([v], "pre-registration threshold")
        return v


class SubsetJudgement(_Strict):
    baseline: float
    candidate: float
    delta: float
    se: float
    t: float
    n: int


class SigmaRef(_Strict):
    method: str
    value: float
    estimate_id: str


class Judgement(_Strict):
    prereg_id: str
    ts: str
    baseline_run: str
    candidate_run: str
    metric: str
    # The metric implementation the readings underneath were taken with (spec 7: a changed
    # implementation bumps the version). Recorded here, as it is on a Reading, so a judgement
    # is reproducible from the ledgers alone instead of through its reading_ids.
    metric_version: str
    params: dict[str, str]
    # Which way is up for this metric, so a reader of judgements.jsonl can interpret `delta`
    # (always signed so that positive means better) without consulting the metric registry.
    higher_is_better: bool
    per_subset: dict[str, SubsetJudgement]
    bases_positive: int
    sigma_p: SigmaRef | None
    verdict: Literal["PASS", "FAIL", "INVALID"]
    reasons: list[str]
    reading_ids: list[str]
    bootstrap: dict[str, int]
    provenance: Grade | None = None
    # The claim text this row was decided under (C-3): the sha256 of the claim's first
    # prereg.log.jsonl row, and the thresholds and plan it was held to. A judgement belongs to
    # the configs root whose claim of the same id has that sha (`prereg.bound_judgements`);
    # a row written before 1.0 has none and is read as it always was. `plan_id` is None when
    # the claim had no reading to pair.
    prereg_sha256: str | None = None
    t_min: float | None = None
    min_bases: int | None = None
    plan_id: str | None = None


class SigmaEstimate(_Strict):
    estimate_id: str
    ts: str
    plan_id: str
    metric: str
    params: dict[str, str]
    method: str
    value: float
    inputs: dict[str, Any]
    note: str = ""
