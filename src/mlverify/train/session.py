"""``Session``: the one thing a hand-written training loop needs from mlverify (spec 8.2).

``mlverify train run`` exports ``MLVERIFY_RUN_ID`` / ``MLVERIFY_DATA_ROOT`` / ``MLVERIFY_ATTEMPT``
to the command it wraps; a loop running under it can register checkpoints as they are written, leave
notes in the event log, and read ``Session.attempt`` to keep per-attempt files apart after
``--resume``. Only the session writes ``train.yaml`` while the command runs -- the wrapper writes it
before and after -- so there is no concurrent writer.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path

from mlverify.core.errors import ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import is_renamed, read_env, resolve_data_root, store_path
from mlverify.data.access.access import DatasetAccess
from mlverify.data.access.schema import AccessRef, Purpose
from mlverify.data.evidence import (
    RunScope,
    attach_evidence,
    check_evidence_file,
    check_new_evidence_name,
    label_ref,
)
from mlverify.data.evidence_ref import LABELS_ROLE, EvidenceRef, check_name
from mlverify.measure.runs import load_run
from mlverify.measure.schema import RunCard
from mlverify.train.checkpoints import mark_final, register
from mlverify.train.records import (
    append_event,
    bind_ref,
    current_attempt,
    has_record,
    load_record,
    save_record,
)
from mlverify.train.schema import CheckpointRecord


def _trace_skipped(error: Exception) -> None:
    """The one stderr line ``mlverify.code.trace`` writes when it gives up, for a trace module that
    could not be imported (and so cannot write it itself)."""
    try:
        sys.stderr.write(f"[mlverify] code trace skipped: {type(error).__name__}: {error}\n")
    except Exception:  # no stderr to tell: the session goes on regardless
        pass


ENV_RUN_ID = "MLVERIFY_RUN_ID"
ENV_ATTEMPT = "MLVERIFY_ATTEMPT"


class Session:
    def __init__(self, run_id: str, data_root: Path) -> None:
        self.run_id = run_id
        self.data_root = data_root

    @classmethod
    def current(cls, data_root: Path | None = None) -> Session:
        run_id = read_env(ENV_RUN_ID)
        if not run_id:
            raise ValidationFailed(
                "not running under `mlverify train run` (MLVERIFY_RUN_ID is not set)"
            )
        root = resolve_data_root(data_root)
        if not has_record(root, run_id):
            raise ValidationFailed(f"no training record for run {run_id!r} under {root}")
        session = cls(run_id, root)
        # spec 2026-10-31 §5.2: the first session of a process traces its imports at exit. Not
        # imported at the top: the trace module imports the training layer. The import is inside
        # the guard as well: a trace that cannot even load must not change what the child does.
        try:
            from mlverify.code import trace

            trace.arm(session)
        except Exception as e:
            if is_renamed(e):
                raise
            _trace_skipped(e)
        return session

    @property
    def attempt(self) -> int:
        """The attempt this process runs in: ``MLVERIFY_ATTEMPT`` when ``mlverify train run``
        exported it for this run, else the record's running attempt. Receipt ids
        (``<run>-a<n>-<seq>``) and events use the same number."""
        exported = read_env(ENV_ATTEMPT) or ""
        ours = read_env(ENV_RUN_ID) == self.run_id
        if ours and exported.isascii() and exported.isdigit() and int(exported) > 0:
            return int(exported)
        return current_attempt(load_record(self.data_root, self.run_id))

    def _attempt(self) -> int:
        """Kept for loops written before ``attempt`` was public (VCP-043)."""
        return self.attempt

    def register_checkpoint(self, path: str | Path, *, final: bool = False) -> CheckpointRecord:
        """Register a WEIGHTS file (spec 6.2); anything else the loop read is evidence
        (``attach_evidence``) or a label set (``attach_labels``)."""
        file = Path(path).resolve()
        if not file.is_file():
            raise ValidationFailed(f"checkpoint is not a file: {file}")
        record = load_record(self.data_root, self.run_id)
        n = self.attempt  # one answer everywhere: events, checkpoints and receipts
        # 5-5: one read of what may be a multi-GB file; `register` takes the sha rather than
        # hashing the same bytes again.
        stored, digest = store_path(file, self.data_root), sha256_file(file)
        record, added = register(
            record,
            [file],
            data_root=self.data_root,
            attempt=n,
            source="session",
            digests={file: digest},
        )
        if final:
            record = mark_final(record, stored, digest)
        save_record(self.data_root, record)
        entry = next(c for c in record.checkpoints if c.path == stored and c.sha256 == digest)
        append_event(
            self.data_root,
            self.run_id,
            "checkpoint",
            n,
            path=entry.path,
            sha256=entry.sha256,
            bytes=entry.bytes,
            source="session",
            final=final,
        )
        return entry

    def note(self, key: str, value: str | int | float | bool) -> None:
        append_event(self.data_root, self.run_id, "note", self.attempt, key=key, value=value)

    def attach_evidence(
        self, name: str, path: str | Path, *, role: str | None = None
    ) -> EvidenceRef:
        """Copy a file this loop read into an immutable ``evidence`` artifact and bind it to the
        running attempt (spec 2026-09-26 §5.3). Weights are checkpoints, not evidence. The name
        is checked against both ``train.yaml`` and ``run.yaml`` before anything is copied."""
        record = load_record(self.data_root, self.run_id)
        card, scope = self._card_scope()
        file, role_used = Path(path).resolve(), role or name
        check_evidence_file(name, file, role_used)
        check_name([*record.evidence, *card.evidence], name, role_used, "evidence")
        check_new_evidence_name([*record.evidence, *card.evidence], name)
        ref = attach_evidence(
            self.data_root,
            scope,
            name,
            file,
            role=role_used,
            attempt=self.attempt,
            binding="session",
        )
        return bind_ref(self.data_root, record, ref, self.attempt)[1]

    def attach_labels(self, label_set_id: str) -> EvidenceRef:
        """Bind a ``mlverify data labels`` label set this loop trains with (spec §5.3, §4.2); the
        name is checked against both ``train.yaml`` and ``run.yaml`` first."""
        record = load_record(self.data_root, self.run_id)
        card, scope = self._card_scope()
        check_name([*record.evidence, *card.evidence], label_set_id, LABELS_ROLE, "label_set")
        ref = label_ref(
            self.data_root,
            scope,
            label_set_id,
            attempt=self.attempt,
            binding="session",
        )
        return bind_ref(self.data_root, record, ref, self.attempt)[1]

    def _card_scope(self) -> tuple[RunCard, RunScope]:
        """The run card (loaded once per attach) and the scope an attachment must fit, all of
        it read from the card."""
        card = load_run(self.data_root, self.run_id)
        return card, RunScope(
            run_id=self.run_id,
            dataset=card.dataset,
            samples_hash=card.samples_hash,
            plan_id=card.plan_id,
            trained_on=tuple(card.trained_on),
        )

    def access(
        self,
        *,
        subsets: Iterable[str] | None = None,
        roles: Iterable[str] | None = None,
        purpose: Purpose = "train",
        unseal_reason: str | None = None,
        notes: str = "",
    ) -> DatasetAccess:
        """A role-scoped access of this run's dataset and plan whose receipt is bound to the
        running attempt (spec 7.1). ``MLVERIFY_CONFIGS_ROOT`` (exported by ``mlverify train run``)
        says where the card and plan are."""
        record = load_record(self.data_root, self.run_id)
        return DatasetAccess.open(
            record.dataset,
            record.plan_id,
            subsets=subsets,
            roles=roles,
            purpose=purpose,
            unseal_reason=unseal_reason,
            caller=f"mlverify train run {self.run_id}",
            binding=SessionBinding(self),
            notes=notes,
            data_root=self.data_root,
        )


class SessionBinding:
    """The training layer's ``ReceiptBinding``: receipts of the running attempt are numbered
    ``<run_id>-a<attempt>-<seq>`` and land in ``train.yaml`` plus an ``access`` event."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.run_id = session.run_id
        self.attempt = session.attempt

    def receipt_id(self, seq: int) -> str:
        return f"{self.run_id}-a{self.attempt}-{seq}"

    def next_seq(self) -> int:
        prefix = f"{self.run_id}-a{self.attempt}-"
        record = load_record(self.session.data_root, self.run_id)
        return sum(1 for r in record.access if r.artifact_id.startswith(prefix)) + 1

    def on_commit(self, ref: AccessRef) -> None:
        record = load_record(self.session.data_root, self.run_id)
        save_record(
            self.session.data_root, record.model_copy(update={"access": [*record.access, ref]})
        )
        append_event(
            self.session.data_root,
            self.run_id,
            "access",
            self.attempt,
            artifact_id=ref.artifact_id,
            purpose=ref.purpose,
            subsets=ref.subsets,
            denied=ref.denied,
            sealed_accessed=ref.sealed_accessed,
        )
