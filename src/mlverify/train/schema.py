"""Pydantic models of the training layer (spec 4): the run's training record and its snapshots."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from mlverify.code.schema import CodeSection, Distribution, EnvIdentity
from mlverify.core.legacy import VERSION_FIELD_ALIASES
from mlverify.data.access.schema import AccessRef
from mlverify.data.evidence_ref import EvidenceRef

AttemptStatus = Literal["running", "finished", "failed", "interrupted"]
CheckpointSource = Literal["glob", "session"]
UploadKind = Literal["rclone", "local"]
EVENTS = ("started", "env", "checkpoint", "uploaded", "finished", "note", "access", "evidence")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExportRef(_Strict):
    """One ``mlverify data export`` directory the run trained on: the evidence behind trained_on."""

    dir: str
    subset: str
    format: str
    manifest_sha256: str
    sample_count: int


class ConfigRef(_Strict):
    path: str
    sha256: str
    copied_to: str


class Attempt(_Strict):
    """One execution of the training command. ``exit_code`` is None while running.

    ``command`` / ``seed`` / ``venv`` are what THIS attempt ran with (spec 14): a ``--resume``
    may legitimately change any of them (the config is what must stay), and the record-level
    fields keep the first attempt's values. They are optional so a ``train.yaml`` written before
    they existed still loads; only such a record has them unset.
    """

    n: int
    started_at: str
    finished_at: str | None = None
    duration_s: float | None = None
    exit_code: int | None = None
    status: AttemptStatus = "running"
    console: str
    env: str | None = None
    command: list[str] | None = None
    seed: int | None = None
    venv: str | None = None


class CheckpointRecord(_Strict):
    """Identity of one checkpoint file: (path, sha256). The file itself is never moved."""

    path: str
    sha256: str
    bytes: int
    registered_at: str
    attempt: int
    final: bool = False
    source: CheckpointSource = "glob"


class UploadRecord(_Strict):
    dest: str
    kind: UploadKind
    name: str
    sha256: str
    verified: bool
    uploaded_at: str


class TrainRecord(_Strict):
    """``runs/<run_id>/train.yaml`` (spec 4.2): rewritten whole after every event."""

    run_id: str
    dataset: str
    plan_id: str
    trained_on: list[str]
    exports: list[ExportRef] = Field(default_factory=list)
    config: ConfigRef | None = None
    config_hash: str
    seed: int | None = None
    framework: str = ""
    venv: str | None = None
    cwd: str
    command: list[str]
    attempts: list[Attempt] = Field(default_factory=list)
    checkpoints: list[CheckpointRecord] = Field(default_factory=list)
    uploads: list[UploadRecord] = Field(default_factory=list)
    access: list[AccessRef] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    notes: str = ""

    @model_serializer(mode="wrap")
    def _omit_empty_evidence(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A record that attached nothing is written exactly as before 0.11.0, so an older mlverify
        still reads it (spec 2026-09-26 §3.3)."""
        data: dict[str, Any] = handler(self)
        if not self.evidence:
            data.pop("evidence", None)
        return data


class GitInfo(_Strict):
    commit: str
    dirty: bool  # any porcelain output, untracked files included (meaning unchanged)
    # VCP-041 (spec 2026-09-27 §3.1): what `dirty` is made of. The defaults keep an older
    # env.json valid; mlverify itself never reads env.json back.
    modified: int = 0
    untracked: int = 0
    modified_paths: list[str] = Field(default_factory=list)
    untracked_paths: list[str] = Field(default_factory=list)
    status_sha256: str | None = None
    diff_sha256: str | None = None
    patch_bytes: int | None = None
    patch: str | None = None


DiskRole = Literal["run", "cwd", "checkpoints"]


class DiskVolume(_Strict):
    """One volume ``mlverify train run`` measured: ``path`` is the first directory found on it
    (stored like a card path), ``roles`` the writes that land there. Both sizes are None when the
    probe could not read the volume (spec 2026-10-30 §5.1)."""

    path: str
    roles: list[DiskRole]
    free_bytes: int | None
    total_bytes: int | None


class DiskCheck(_Strict):
    """The free-space measurement a ``train run`` attempt made before its first write and the bar
    it was held to; the env snapshot keeps it so the record shows what the decision rested on."""

    min_free_gib: float
    checked_at: str
    volumes: list[DiskVolume]


class EnvSnapshot(_Strict):
    """``runs/<run_id>/train/env.<n>.json`` (spec 4.4): what the framework venv reported."""

    python: str
    executable: str
    platform: str
    hostname: str
    packages: dict[str, str]
    torch: str | None = None
    cuda: str | None = None
    cudnn: str | None = None
    gpus: list[str] = Field(default_factory=list)
    nvidia_driver: str | None = None
    mlverify_version: str = Field(validation_alias=VERSION_FIELD_ALIASES)
    git: GitInfo | None = None
    taken_at: str
    disk: DiskCheck | None = None  # 0.16.0: an older env.json has none
    # 0.18.0 (spec 2026-10-31 §4.3): the code the run ran, the installed distributions and the
    # identity claims. An older env.json has none; mlverify reads them back only through
    # ``mlverify.train.env.read_sections``, one section at a time.
    code: CodeSection | None = None
    distributions: list[Distribution] | None = None
    identity: EnvIdentity | None = None
