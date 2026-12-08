"""Pydantic models of the submission layer (spec 4): the platform profile, a staged candidate's
snapshot, and the rows of the submissions ledger."""

from __future__ import annotations

import math
import re
from typing import Any, Literal, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from mlverify.code.schema import CodeGrade
from mlverify.core.legacy import VERSION_FIELD_ALIASES
from mlverify.core.time import parse_stamp
from mlverify.data.access.schema import Grade

PlatformName = Literal["manual", "kaggle"]
SubmissionKind = Literal["file", "kernel"]
BoardRule = Literal["last", "best"]
FinalRule = Literal["best_sealed"]
CandidateKind = Literal["candidate", "baseline", "probe"]
Admission = Literal["PASS", "waived"]
PairingMode = Literal["single", "fusion", "kernel"]
LedgerMode = Literal["configs", "shared"]  # where submissions.jsonl lives (spec 2026-09-28 §3.1)
Event = Literal[
    "staged",
    "uploaded",
    "scored",
    "errored",
    "foreign",
    "final",
    "selected",
    "lock",
    "unlock",
    "note",
]
EVENTS = get_args(Event)
# Hours before the deadline at which a missing selection starts to warn (spec 2026-10-30 §3.3).
DEFAULT_SELECTION_WARN_HOURS: float = 48.0
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_REQUIRED: dict[str, tuple[str, ...]] = {
    "staged": ("submission_id", "kind", "eval_run", "gate", "profile_sha256"),
    "uploaded": ("submission_id", "at", "source", "confirmed", "profile_sha256"),
    "scored": ("submission_id", "source"),
    # a platform entry finished without a score (spec 2026-10-09 §3.2)
    "errored": ("submission_id", "source", "at", "platform_ref", "platform_status"),
    "foreign": ("platform_ref", "file_name", "at"),
    "final": (
        "rule",
        "slots",
        "chosen",
        "table",
        "metric",
        "params",
        "holdout_unseals",
        "profile_sha256",
    ),
    # the labels ticked on the platform: an id, or ``foreign:<ref>`` (spec 2026-10-30 §3.1)
    "selected": ("chosen", "source"),
    "lock": ("reason",),
    "unlock": ("reason",),
    "note": ("text",),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def check_tz(name: str) -> str:
    """A zoneinfo name, or ValueError (pydantic turns it into a validation error)."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"unknown time zone {name!r}") from e
    return name


def _finite(name: str, v: float | None) -> None:
    if v is not None and not math.isfinite(v):
        raise ValueError(f"{name} must be finite, got {v!r}")


class Quota(_Strict):
    """Uploads allowed per platform day: the day starts at ``day_start`` wall time in ``day_tz``."""

    per_day: int = Field(ge=1)
    day_tz: str = "UTC"
    day_start: str = "00:00"

    @field_validator("day_tz")
    @classmethod
    def _tz(cls, v: str) -> str:
        return check_tz(v)

    @field_validator("day_start")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not _HHMM.match(v):
            raise ValueError(f"day_start must be HH:MM, got {v!r}")
        return v


class PlatformProfile(_Strict):
    """``configs/datasets/<test>/submit.yaml`` (spec 4.1). No credential field exists, and
    ``extra="forbid"`` refuses one that is added by hand."""

    dataset: str
    eval_dataset: str
    plan_id: str
    sealed_subset: str
    test_plan: str = "all-v1"
    test_subset: str = "test"
    platform: PlatformName
    competition: str | None = None
    submission_kind: SubmissionKind = "file"
    board_rule: BoardRule
    final_rule: FinalRule = "best_sealed"
    final_slots: int = Field(default=1, ge=1)
    quota: Quota | None = None
    display_tz: str | None = None
    deadline: str | None = None
    metric: str
    metric_params: dict[str, str] = Field(default_factory=dict)
    writer: str | None = None
    writer_opts: dict[str, str] = Field(default_factory=dict)
    kaggle_command: list[str] = Field(default_factory=lambda: ["kaggle"])
    require_provenance: Grade = "declared"
    require_code: CodeGrade = "declared"
    ledger: LedgerMode = "configs"
    selection_warn_hours: float | None = DEFAULT_SELECTION_WARN_HOURS
    created_at: str

    @field_validator("display_tz")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else check_tz(v)

    @field_validator("deadline")
    @classmethod
    def _stamp(cls, v: str | None) -> str | None:
        if v is not None:
            parse_stamp(v)
        return v

    @field_validator("selection_warn_hours")
    @classmethod
    def _warn_hours(cls, v: float | None) -> float | None:
        if v is not None and not (math.isfinite(v) and v >= 0):
            raise ValueError(f"selection_warn_hours must be a finite number >= 0, got {v!r}")
        return v

    @model_validator(mode="after")
    def _requirements(self) -> PlatformProfile:
        if self.platform == "kaggle" and not self.competition:
            raise ValueError("platform=kaggle needs competition")
        if self.submission_kind == "file" and not self.writer:
            raise ValueError("submission_kind=file needs writer")
        if not self.kaggle_command:
            raise ValueError("kaggle_command must not be empty")
        return self

    def effective_display_tz(self) -> str:
        """The zone ``record --at`` is read in: display_tz, else the quota day's zone, else UTC."""
        if self.display_tz:
            return self.display_tz
        if self.quota is not None:
            return self.quota.day_tz
        return "UTC"

    @model_serializer(mode="wrap")
    def _omit_what_older_mlverify_cannot_read(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        """``ledger: configs``, the default ``selection_warn_hours`` and ``require_code:
        declared`` are never written, so ``mlverify submit init`` still writes what 0.11 (0.15 for
        the hours, 0.17 for the code) reads. An older mlverify refuses any of the keys
        (``extra_forbidden``), which is what should stop it once a profile says ``shared``, a
        changed warning window or a code requirement (spec 2026-09-28 §7, spec 2026-10-30 §3.3,
        spec 2026-10-31 §4.7)."""
        data: dict[str, Any] = handler(self)
        if self.ledger == "configs":
            data.pop("ledger", None)
        if self.selection_warn_hours == DEFAULT_SELECTION_WARN_HOURS:
            data.pop("selection_warn_hours", None)
        if self.require_code == "declared":
            data.pop("require_code", None)
        return data


class PairMember(_Strict):
    eval: str
    test: str
    mode: PairingMode


class Pairing(_Strict):
    """How the eval and test sides were shown to be the same model (spec 7)."""

    mode: PairingMode
    members: list[PairMember] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)


class WeightRef(_Strict):
    run: str
    sha256: str


class Artifact(_Strict):
    """What was (or will be) uploaded: a file with hashes, or a kernel reference."""

    kind: SubmissionKind
    path: str | None = None
    bytes: int | None = None
    sha256: str | None = None
    md5: str | None = None
    writer: str | None = None
    writer_version: str | None = None
    writer_opts: dict[str, str] = Field(default_factory=dict)
    rows: int | None = None
    samples: int | None = None
    missing: int | None = None
    kernel: str | None = None
    version: int | None = None
    output: str | None = None
    weights: list[WeightRef] = Field(default_factory=list)
    # a kernel's notebook code: the ``code_snapshot`` id ``--code`` named (spec 2026-10-31 §4.7)
    code_snapshot: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> Artifact:
        if self.kind == "file":
            if self.code_snapshot is not None:
                raise ValueError("a file artifact takes no code_snapshot (it is for kernels)")
            needed = {
                "path": self.path,
                "bytes": self.bytes,
                "sha256": self.sha256,
                "md5": self.md5,
                "writer": self.writer,
                "writer_version": self.writer_version,
                "rows": self.rows,
                "samples": self.samples,
                "missing": self.missing,
            }
            missing = [k for k, v in needed.items() if v is None]
            if missing:
                raise ValueError(f"file artifact needs {missing}")
        else:
            if self.kernel is None or self.version is None or self.output is None:
                raise ValueError("kernel artifact needs kernel, version and output")
            if not self.weights:
                raise ValueError("kernel artifact needs at least one weights reference")
        return self

    @model_serializer(mode="wrap")
    def _omit_an_absent_snapshot(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """No ``code_snapshot`` key unless a kernel named one: every other ``stage.json`` keeps
        the bytes 0.17 wrote (spec 2026-10-31 §8)."""
        data: dict[str, Any] = handler(self)
        if self.code_snapshot is None:
            data.pop("code_snapshot", None)
        return data


class Gate(_Strict):
    admission: Admission
    judgements: list[str] = Field(default_factory=list)
    reason: str = ""


class Staged(_Strict):
    """``submit/<test>/<submission_id>/stage.json`` (spec 4.2): written once, never edited."""

    submission_id: str
    dataset: str
    kind: CandidateKind
    eval_run: str
    test_run: str | None
    pairing: Pairing
    artifact: Artifact
    gate: Gate
    profile_sha256: str
    staged_at: str
    mlverify_version: str = Field(validation_alias=VERSION_FIELD_ALIASES)
    provenance: Grade | None = None
    # the lowest code grade of the runs the submission rests on, as ``stage`` read it (spec
    # 2026-10-31 §4.7); absent in a ``stage.json`` written before 0.18 and then not written back
    code: CodeGrade | None = None

    @model_serializer(mode="wrap")
    def _omit_an_absent_code(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.code is None:
            data.pop("code", None)
        return data


class FinalEntry(_Strict):
    submission_id: str
    eligible: bool
    why: str
    sealed_value: float | None = None
    sealed_reading_id: str | None = None
    public: float | None = None
    staged_at: str
    provenance: Grade | None = None

    @model_validator(mode="after")
    def _finite_values(self) -> FinalEntry:
        _finite("sealed_value", self.sealed_value)
        _finite("public", self.public)
        return self


class LedgerRow(_Strict):
    """One line of ``submissions.jsonl`` (spec 4.3). Every event shares the model; which fields
    it must carry is decided per event so a row can never be silently half-written."""

    event: Event
    ts: str
    submission_id: str | None = None
    kind: CandidateKind | None = None
    eval_run: str | None = None
    test_run: str | None = None
    sha256: str | None = None
    md5: str | None = None
    gate: Gate | None = None
    profile_sha256: str | None = None
    at: str | None = None
    source: str | None = None
    platform_ref: str | None = None
    message: str | None = None
    confirmed: bool | None = None
    public: float | None = None
    private: float | None = None
    platform_status: str | None = None
    file_name: str | None = None
    submitted_by: str | None = None
    rule: str | None = None
    slots: int | None = None
    chosen: list[str] | None = None
    table: list[FinalEntry] | None = None
    metric: str | None = None
    params: dict[str, str] | None = None
    holdout_unseals: int | None = None
    reason: str | None = None
    text: str | None = None

    @field_validator("ts", "at")
    @classmethod
    def _is_stamp(cls, v: str | None) -> str | None:
        if v is not None:
            parse_stamp(v)
        return v

    @model_validator(mode="after")
    def _shape(self) -> LedgerRow:
        missing = [f for f in _REQUIRED[self.event] if getattr(self, f) is None]
        if missing:
            raise ValueError(f"{self.event} needs {missing}")
        if self.event == "selected" and self.chosen is not None:
            if len(set(self.chosen)) != len(self.chosen):  # [] is a choice: nothing ticked
                raise ValueError("selected has duplicate entries")
        if self.event == "scored" and self.public is None and self.private is None:
            raise ValueError("scored needs a public or private score")
        if self.event == "errored" and (self.public is not None or self.private is not None):
            raise ValueError("errored needs no score")
        _finite("public", self.public)
        _finite("private", self.private)
        return self
