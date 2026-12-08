"""``EvidenceRef``: a run's reference to an immutable artifact it read -- a label set or a
copied evidence file (spec 2026-09-26 §3.3), or, since 0.18.0, a code snapshot, a code trace or an
authorization (spec 2026-10-31 §4.3). The model and the list rules only; making the artifacts is
``mlverify.data.evidence``'s job, writing the list is the caller's."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from mlverify.core.errors import ValidationFailed
from mlverify.core.paths import validate_name
from mlverify.core.time import parse_stamp

EvidenceKind = Literal["evidence", "label_set", "code_snapshot", "code_trace", "authorization"]
Binding = Literal["cli", "session", "manual"]
LABELS_ROLE = "labels"
# The roles and names mlverify's own refs carry (spec §4.3). ``--evidence`` and
# ``Session.attach_evidence`` cannot use them (``role_reserved:``), so a ref with one of these
# is always mlverify's.
CODE_ROLE = "code"
CODE_TRACE_ROLE = "code_trace"
AUTHORIZATION_ROLE = "authorization"
RESERVED_ROLES = (LABELS_ROLE, CODE_ROLE, CODE_TRACE_ROLE, AUTHORIZATION_ROLE)
AUTHORIZATION_NAME = "authorization"
RESERVED_NAME_PREFIXES = ("code.", "code_trace.")
# The two kinds a person attaches: the ones the VERDICT's ``evidence=`` and ``labels=`` count.
ORIGINAL_KINDS = ("evidence", "label_set")


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    role: str
    kind: EvidenceKind
    artifact_id: str
    manifest_sha256: str
    attempt: int | None = None
    attached_at: str
    binding: Binding

    @field_validator("name", "role", "artifact_id")
    @classmethod
    def _path_safe(cls, v: str) -> str:
        try:
            validate_name(v)
        except ValidationFailed as e:
            raise ValueError(str(e)) from e
        return v


def check_name(refs: list[EvidenceRef], name: str, role: str, kind: str) -> None:
    """The list rule that can fail (spec §3.3): a name keeps its role and kind."""
    same = [r for r in refs if r.name == name]
    if any(r.role != role or r.kind != kind for r in same):
        raise ValidationFailed(
            f"evidence_conflict: {name!r} is attached as {same[-1].kind}/{same[-1].role}, "
            f"not {kind}/{role}",
            fields={"evidence_name": name},
        )


def add_ref(refs: list[EvidenceRef], ref: EvidenceRef) -> list[EvidenceRef]:
    """The list only grows (spec §3.3): the same name and manifest again is no new row, the same
    name with another manifest is a new row that becomes current, and the same name under
    another role or kind is ``evidence_conflict:``."""
    check_name(refs, ref.name, ref.role, ref.kind)
    held = [r for r in current(refs) if r.name == ref.name]
    if held and held[0].manifest_sha256 == ref.manifest_sha256:
        return list(refs)
    return [*refs, ref]


def add_refs(refs: list[EvidenceRef], new: list[EvidenceRef]) -> list[EvidenceRef]:
    out = list(refs)
    for ref in new:
        out = add_ref(out, ref)
    return out


def current(refs: list[EvidenceRef]) -> list[EvidenceRef]:
    """The row of every name with the latest ``attached_at`` (a tie, or a stamp that does not
    parse, goes to the later list position), names in the order they were first listed."""
    newest: dict[str, EvidenceRef] = {}
    for r in refs:
        held = newest.get(r.name)
        newest[r.name] = r if held is None or not _is_earlier(r, held) else held
    return list(newest.values())


def _is_earlier(row: EvidenceRef, other: EvidenceRef) -> bool:
    """``row`` was attached strictly before ``other``; False when either stamp cannot be read."""
    try:
        return parse_stamp(row.attached_at) < parse_stamp(other.attached_at)
    except ValueError:
        return False


def merge_refs(first: list[EvidenceRef], second: list[EvidenceRef]) -> list[EvidenceRef]:
    """``first``'s rows, then those of ``second`` it lacks by (kind, artifact_id): how
    ``train.yaml``'s list is merged into ``run.yaml``'s, as access receipts are."""
    seen = {(r.kind, r.artifact_id) for r in first}
    return [*first, *(r for r in second if (r.kind, r.artifact_id) not in seen)]


def is_reserved_name(name: str) -> bool:
    """A name only mlverify's own refs may carry: ``authorization``, ``code.*``,
    ``code_trace.*``."""
    return name == AUTHORIZATION_NAME or name.startswith(RESERVED_NAME_PREFIXES)


def evidence_count(refs: list[EvidenceRef]) -> int:
    """How many names are attached as evidence or label sets: the VERDICT's ``evidence=``. The
    code layer's refs (snapshot, trace, authorization) are not counted."""
    return sum(1 for r in current(refs) if r.kind in ORIGINAL_KINDS)


def labels_field(refs: list[EvidenceRef]) -> str:
    """``dataset`` when no label set is attached, else the current label-set ids."""
    ids = [r.artifact_id for r in current(refs) if r.kind == "label_set"]
    return ",".join(ids) if ids else "dataset"
