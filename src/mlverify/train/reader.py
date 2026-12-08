"""Read a materialize cache from a training loop (spec 8.1) through a role-scoped access.

Arrays come from ``cache/materialize/<mode_dir>/`` through its manifest -- the data layer's
authoritative map -- and labels from ``samples.jsonl`` via ``DatasetAccess``: with a plan and a
subset only that subset's rows are ever parsed, and the receipt is committed when the reader is
closed (``with MaterializedReader(...) as reader:``). Under ``mlverify train run``
(``MLVERIFY_RUN_ID``) the receipt is bound to the running attempt and a reader must name its subset.
Nothing here augments, batches or depends on a training framework.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from mlverify.core.errors import AccessDeniedError, IntegrityError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths, read_env
from mlverify.data.access.access import DatasetAccess
from mlverify.data.access.schema import Purpose
from mlverify.data.dataset import Dataset
from mlverify.data.materialize.manifest import ManifestRow, read_manifest
from mlverify.data.schema import DatasetCard, Labels, Sample
from mlverify.train.records import load_record
from mlverify.train.session import ENV_RUN_ID, Session


@dataclass(frozen=True)
class Record:
    """One sample: its arrays keyed by view index (``"0"``) or, for stacked rows, by seq_id."""

    sample_id: str
    sample: Sample
    labels: Labels | None
    arrays: dict[str, np.ndarray]


def _key(row: ManifestRow) -> str:
    return str(row.view) if row.view is not None else (row.seq_id or "")


class MaterializedReader:
    def __init__(
        self,
        name: str,
        mode_dir: str,
        *,
        plan_id: str | None = None,
        subset: str | None = None,
        unseal: bool = False,
        reason: str | None = None,
        purpose: Purpose | None = None,
        access: DatasetAccess | None = None,
        data_root: Path | None = None,
        configs_root: Path | None = None,
        verify: bool = False,
    ) -> None:
        if (plan_id is None) != (subset is None):
            raise ValidationFailed("plan_id and subset must be given together")
        self.paths = DatasetPaths.resolve(name, data_root=data_root, configs_root=configs_root)
        self.root = self.paths.cache_dir / "materialize" / mode_dir
        self.verify = verify
        manifest = self.root / "manifest.jsonl"
        if not manifest.is_file():
            raise ValidationFailed(f"not_found: materialize cache not found: {manifest}")
        rows: dict[str, list[ManifestRow]] = {}
        for row in read_manifest(manifest).values():
            rows.setdefault(row.sample_id, []).append(row)
        under_run = bool(read_env(ENV_RUN_ID))
        self.access: DatasetAccess | None = None
        self._owns_access = False
        self.card: DatasetCard
        samples: list[Sample]
        # Everything below can raise after an owned access has already been claimed (and may
        # already have parsed rows through it): `.iter()` itself, or the "materialized rows
        # missing" check just below. Without this try, such an exception would abandon the
        # object mid-construction -- no `self` is ever returned, so neither `close()` nor
        # `__exit__` could run for it, leaving the receipt claimed but never committed (no
        # manifest.json, no failure.json). Mirrors the identical hazard in
        # `mlverify/data/access/access.py`'s `DatasetAccess.open` around `append_unseal`.
        try:
            if plan_id is not None and subset is not None:
                if access is not None:
                    self.access = access
                elif under_run:
                    session = Session.current(data_root)
                    record = load_record(session.data_root, session.run_id)
                    # F4: the session binds a receipt to record.dataset/plan_id regardless of
                    # what this reader asked for -- a mismatched name/plan_id would otherwise
                    # train silently on the run's own plan with no signal.
                    if record.dataset != name or record.plan_id != plan_id:
                        raise ValidationFailed(
                            f"mismatch: reader asked for {name!r}/{plan_id!r} but "
                            f"mlverify train run bound {record.dataset!r}/{record.plan_id!r}",
                            fields={"run": record.run_id},
                        )
                    self.access = session.access(
                        subsets={subset},
                        purpose="train",
                        unseal_reason=reason if unseal else None,
                    )
                    self._owns_access = True
                else:
                    self.access = DatasetAccess.open(
                        name,
                        plan_id,
                        subsets={subset},
                        purpose=purpose or "custom",
                        unseal_reason=reason if unseal else None,
                        caller="MaterializedReader",
                        data_root=data_root,
                        configs_root=configs_root,
                    )
                    self._owns_access = True
                self.card = self.access.card
                samples = list(self.access.iter(subset))
            else:
                if under_run:
                    scope = "plan_id and subset"
                    raise AccessDeniedError(
                        f"denied: a training reader must name {scope} under mlverify train run"
                    )
                dataset = Dataset.load(name, data_root=data_root, configs_root=configs_root)
                self.card = dataset.card
                samples = list(dataset.samples)
            absent = [s.sample_id for s in samples if s.sample_id not in rows]
            if absent:
                raise ValidationFailed(
                    f"{len(absent)} samples have no materialized rows in {mode_dir!r} "
                    f"(e.g. {absent[:3]}); run mlverify data materialize first",
                    location=absent[0],
                )
            self._rows = {s.sample_id: rows[s.sample_id] for s in samples}
            self._samples = {s.sample_id: s for s in samples}
            self.ids: list[str] = [s.sample_id for s in samples]
        except BaseException as exc:
            if self._owns_access and self.access is not None:
                self.access.__exit__(type(exc), exc, exc.__traceback__)
            raise

    def close(self) -> None:
        """Commit the receipt (only for an access this reader opened itself)."""
        if self._owns_access and self.access is not None:
            self.access.close()

    def __enter__(self) -> MaterializedReader:
        return self

    def __exit__(self, exc_type: object, exc: BaseException | None, tb: object) -> None:
        if self._owns_access and self.access is not None:
            self.access.__exit__(exc_type, exc, tb)

    def __len__(self) -> int:
        return len(self.ids)

    def __iter__(self) -> Iterator[Record]:
        for sid in self.ids:
            yield self[sid]

    def sample(self, sample_id: str) -> Sample:
        """The sample record without loading its arrays."""
        return self._samples[sample_id]

    def rows(self, sample_id: str) -> list[ManifestRow]:
        return list(self._rows[sample_id])

    def __getitem__(self, sample_id: str) -> Record:
        sample = self._samples[sample_id]
        arrays = {_key(row): self._load(row) for row in self._rows[sample_id]}
        return Record(sample_id=sample_id, sample=sample, labels=sample.labels, arrays=arrays)

    def _load(self, row: ManifestRow) -> np.ndarray:
        path = self.root / row.out
        if self.verify and sha256_file(path) != row.sha256:
            raise IntegrityError(
                f"materialized file {row.out} does not match its manifest sha256",
                location=row.sample_id,
            )
        if path.suffix == ".npy":
            return np.load(path)
        with Image.open(path) as im:
            return np.asarray(im)
