"""``ArtifactWriter`` (spec 7): claims an id by ``os.mkdir``, writes every file through
``write_once``, and commits by writing ``manifest.json`` last. Nothing before that line is an
artifact; nothing after it can be changed. The writer never deletes anything."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from mlverify.artifact import store
from mlverify.artifact.ledger import append_supersession, row_for
from mlverify.artifact.schema import (
    AUTHORIZATION_INPUT,
    CODE_INPUT_PREFIX,
    ArtifactManifest,
    ArtifactSpec,
    FailureRecord,
    FileEntry,
    InputRef,
    SpecRecord,
    check_file_name,
)
from mlverify.core.atomic import write_once, write_once_stream
from mlverify.core.build import build_string
from mlverify.core.errors import IntegrityError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.log import FieldValue
from mlverify.core.paths import (
    artifact_dir,
    artifacts_root,
    resolve_stored_path,
    validate_new_name,
)
from mlverify.core.proc import redact
from mlverify.core.time import stamp

_CHUNK = 1 << 20


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def _chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            yield chunk


def _check_code_snapshot(spec: ArtifactSpec, ref: InputRef, data_root: Path) -> None:
    """A ``code_snapshot.<label>`` input: ``artifacts/code_snapshot/<id>/snapshot.json`` of this
    data root (``not_found:`` otherwise), and that snapshot intact against its manifest and its own
    index (``mismatch:``). A snapshot that is not there or never committed keeps the word
    ``store.load_manifest`` gives it."""
    from mlverify.code.snapshot import KIND, SNAPSHOT_PATH, check_snapshot  # imports this module

    fields: dict[str, FieldValue] = {"kind": spec.kind, "id": spec.id, "input": ref.name}
    found = SNAPSHOT_PATH.fullmatch(ref.path or "")
    if found is None:
        raise ValidationFailed(
            f"not_found: input {ref.name!r} is not artifacts/{KIND}/<id>/snapshot.json of this "
            f"data root ({ref.path or 'no path'})",
            fields=fields,
        )
    snapshot_id = found[1]
    try:
        checked = check_snapshot(data_root, snapshot_id)
    except (ValidationFailed, IntegrityError) as e:  # not_found / partial / an unreadable manifest
        raise type(e)(f"{e.args[0]} (input {ref.name!r})", fields=fields) from e
    if not checked.ok:
        bad = [*checked.mismatch, *checked.missing]
        raise IntegrityError(
            f"mismatch: input {ref.name!r}: {KIND}/{snapshot_id} does not hold "
            f"(mismatch={len(checked.mismatch)} missing={len(checked.missing)}: "
            f"{', '.join(bad[:5])}); move the directory aside and snapshot again",
            fields=fields,
        )


def _check_code_inputs(spec: ArtifactSpec, data_root: Path) -> None:
    """Every ``code_snapshot.*`` input is an intact snapshot of this data root; then the snapshots
    this process took (``mlverify.code.process.snapshot_inputs``) hold the modules it has loaded.
    Not a single import of the code layer unless the spec has such an input."""
    code = [ref for ref in spec.inputs if ref.name.startswith(CODE_INPUT_PREFIX)]
    if not code:
        return
    for ref in code:
        _check_code_snapshot(spec, ref, data_root)
    from mlverify.code import (
        process,  # not at import time: mlverify.code.snapshot imports this module
    )

    process.check_imports(spec, data_root)


def _check_authorization(spec: ArtifactSpec, data_root: Path) -> None:
    """The ``authorization`` input is ``artifacts/authorization/<id>/manifest.json`` of this data
    root (``not_found:`` otherwise) and the job meets it
    (``mlverify.artifact.authorization.consume``: ``superseded:`` / ``unauthorized:``). Not an
    import of the authorization layer unless the spec has such an input."""
    refs = [ref for ref in spec.inputs if ref.name == AUTHORIZATION_INPUT]
    if not refs:
        return
    from mlverify.artifact import authorization  # not at import time: it imports this module

    ref = refs[0]
    found = authorization.AUTHORIZATION_PATH.fullmatch(ref.path or "")
    if found is None:
        raise ValidationFailed(
            f"not_found: input {ref.name!r} is not artifacts/{authorization.KIND}/<id>/"
            f"manifest.json of this data root ({ref.path or 'no path'})",
            fields={"kind": spec.kind, "id": spec.id, "input": ref.name},
        )
    authorization.consume(
        data_root,
        found[1],
        consumer="artifact",
        target_kind=spec.kind,
        claims=authorization.artifact_claims(spec),
    )


def _check_reserved_inputs(spec: ArtifactSpec, data_root: Path) -> None:
    """spec 2026-10-31 §5.5: the inputs the writer understands -- ``code_snapshot.<label>`` and
    ``authorization``. Asked at ``create`` before anything is claimed, and at ``commit``."""
    _check_code_inputs(spec, data_root)
    _check_authorization(spec, data_root)


class ArtifactWriter:
    """``with ArtifactWriter.create(spec, data_root=root) as art:`` ... ``art.commit()``.

    Leaving the block without ``commit()`` keeps the directory as a partial (plus
    ``failure.json`` when an exception did it); the id stays claimed until ``mlverify artifact
    clean``.
    """

    def __init__(self, spec: ArtifactSpec, data_root: Path, directory: Path) -> None:
        self.spec = spec
        self.data_root = data_root
        self.dir = directory
        self.manifest: ArtifactManifest | None = None
        self._files: dict[str, FileEntry] = {}
        self._reserved: list[str] = []
        self._closed = False

    @classmethod
    def create(cls, spec: ArtifactSpec, *, data_root: Path) -> ArtifactWriter:
        """Open: resolve the inputs (their sha is fixed now), check the reserved ones, require a
        supersedes target that exists and is committed, claim the directory, write
        ``spec.json``. The id is new, so it meets ``validate_new_name``; so does the kind when
        no artifact of that kind exists yet."""
        data_root = Path(data_root)
        if not (artifacts_root(data_root) / spec.kind).is_dir():
            validate_new_name(spec.kind)
        validate_new_name(spec.id)
        return cls._open(spec, data_root)

    @classmethod
    def _open(cls, spec: ArtifactSpec, data_root: Path) -> ArtifactWriter:
        resolved = store.resolve_inputs(spec, data_root)
        _check_reserved_inputs(resolved, data_root)
        if resolved.supersedes is not None:
            store.load_manifest(data_root, resolved.kind, resolved.supersedes)
        directory = artifact_dir(data_root, resolved.kind, resolved.id)
        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir()
        except FileExistsError:
            raise ValidationFailed(
                f"exists: artifact {resolved.kind}/{resolved.id} already exists (complete or "
                "partial); pick a new id, or supersede it",
                fields={"kind": resolved.kind, "id": resolved.id},
            ) from None
        record = SpecRecord(spec=resolved, opened_at=stamp(), mlverify_version=build_string())
        write_once(directory / store.SPEC, _json_bytes(record.model_dump(mode="json")))
        return cls(resolved, data_root, directory)

    # -- context manager ----------------------------------------------------------------------

    def __enter__(self) -> ArtifactWriter:
        return self

    def __exit__(self, exc_type: object, exc: BaseException | None, tb: object) -> None:
        if exc is not None and self.manifest is None:
            self._record_failure(exc)
        self._closed = True

    def _record_failure(self, exc: BaseException) -> None:
        if not (self.dir / store.SPEC).is_file():
            # The directory was removed from under the job (`clean`, most likely): writing a
            # lone failure.json here would resurrect it as a foreign directory nothing can clean
            # or create over.
            return
        record = FailureRecord(ts=stamp(), exception=type(exc).__name__, message=redact(str(exc)))
        try:
            write_once(self.dir / store.FAILURE, _json_bytes(record.model_dump(mode="json")))
        except Exception:
            # The job's own exception is the one to surface; failing to record it must not hide it.
            pass

    # -- files --------------------------------------------------------------------------------

    def _ident(self) -> dict[str, str]:
        return {"kind": self.spec.kind, "id": self.spec.id}

    def _still_claimed(self) -> None:
        """The directory this writer claimed must still be there: `clean` can remove an open
        job's partial directory out from under it (spec 16), and silently recreating it via a
        later `mkdir(parents=True)` would commit a directory missing its earlier files."""
        if not (self.dir / store.SPEC).is_file():
            raise ValidationFailed(
                f"not_found: artifact {self.spec.kind}/{self.spec.id} was removed while the "
                "job was open (clean?)",
                fields=self._ident(),
            )

    def _claim(self, name: str) -> Path:
        if self._closed:
            raise ValidationFailed(
                f"closed: artifact {self.spec.kind}/{self.spec.id} is committed or closed; "
                "open a new id",
                fields=self._ident(),
            )
        self._still_claimed()
        try:
            check_file_name(name)
        except ValueError as e:
            raise ValidationFailed(str(e), fields={**self._ident(), "file": name}) from e
        if name in self._files or name in self._reserved:
            raise ValidationFailed(
                f"exists: {name!r} is already written or reserved in artifact "
                f"{self.spec.kind}/{self.spec.id}",
                fields={**self._ident(), "file": name},
            )
        target = self.dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def _record(self, name: str, size: int, digest: str) -> FileEntry:
        entry = FileEntry(name=name, bytes=size, sha256=digest)
        self._files[name] = entry
        return entry

    def write_bytes(self, name: str, data: bytes) -> FileEntry:
        target = self._claim(name)
        return self._record(name, len(data), write_once(target, data))

    def write_text(self, name: str, text: str) -> FileEntry:
        return self.write_bytes(name, text.encode("utf-8"))

    def write_json(self, name: str, obj: Any) -> FileEntry:
        return self.write_bytes(name, _json_bytes(obj))

    def add_file(self, name: str, src: Path) -> FileEntry:
        """Copy ``src`` in, hashing as it streams (a 20 GB file is read once)."""
        src = Path(src)
        if not src.is_file():
            raise ValidationFailed(
                f"not_found: {src} (add_file source)", fields={**self._ident(), "file": name}
            )
        target = self._claim(name)
        size, digest = write_once_stream(target, _chunks(src))
        return self._record(name, size, digest)

    def reserve(self, name: str) -> Path:
        """Register a name and return its final path for the caller to write directly (numpy,
        memmap). Hashed at commit; ``not_found:`` then if it was never written."""
        target = self._claim(name)
        self._reserved.append(name)
        return target

    # -- commit -------------------------------------------------------------------------------

    def _check_reserved(self) -> None:
        for name in self._reserved:
            path = self.dir / name
            if not path.is_file():
                raise ValidationFailed(
                    f"not_found: reserved file {name!r} was never written",
                    fields={**self._ident(), "file": name},
                )
            self._record(name, path.stat().st_size, sha256_file(path))

    def _check_drift(self) -> None:
        """Re-hash every input that has a path; a sha that moved since open is ``drift:``."""
        for ref in self.spec.inputs:
            if ref.path is None or ref.sha256 is None:
                continue
            path = resolve_stored_path(ref.path, self.data_root)
            now = sha256_file(path) if path.is_file() else "gone"
            if now != ref.sha256:
                raise IntegrityError(
                    f"drift: input {ref.name!r} changed during the job "
                    f"({ref.sha256[:12]} -> {now[:12]})",
                    location=str(path),
                    fields={**self._ident(), "input": ref.name},
                )

    def _check_supersedes(self) -> str | None:
        """The old artifact must exist, be committed and verify clean (mismatch / missing /
        extra); a missing ledger row on it does not block. Returns the sha of its manifest."""
        old = self.spec.supersedes
        if old is None:
            return None
        res = store.verify(self.data_root, self.spec.kind, old)
        if res.failed:
            raise IntegrityError(
                f"mismatch: superseded artifact {self.spec.kind}/{old} no longer matches its "
                f"manifest (mismatch={len(res.mismatch)} missing={len(res.missing)} "
                f"extra={len(res.extra)}); it cannot be superseded until "
                "`mlverify artifact verify` passes",
                fields={**self._ident(), "supersedes": old},
            )
        return sha256_file(store.manifest_path(self.data_root, self.spec.kind, old))

    def _link(self, manifest: ArtifactManifest) -> None:
        """The ledger row, after the commit point. A crash between the two leaves a valid
        artifact that ``verify`` reports as unlinked and ``relink`` repairs."""
        if manifest.spec.supersedes is None:
            return
        append_supersession(
            self.data_root, row_for(manifest, sha256_file(self.dir / store.MANIFEST))
        )

    def commit(self) -> ArtifactManifest:
        """Reserved files present → inputs unchanged → reserved inputs hold again →
        superseded artifact verified → ``manifest.json`` (the commit point) → ledger row.
        Afterwards the writer is closed."""
        if self._closed:
            raise ValidationFailed(
                f"closed: artifact {self.spec.kind}/{self.spec.id} is committed or closed",
                fields=self._ident(),
            )
        self._still_claimed()
        self._check_reserved()
        self._check_drift()
        _check_reserved_inputs(self.spec, self.data_root)
        supersedes_sha256 = self._check_supersedes()
        manifest = ArtifactManifest(
            spec=self.spec,
            files=[self._files[n] for n in sorted(self._files)],
            created_at=stamp(),
            mlverify_version=build_string(),
            supersedes_sha256=supersedes_sha256,
        )
        write_once(self.dir / store.MANIFEST, _json_bytes(manifest.model_dump(mode="json")))
        self.manifest = manifest
        self._closed = True
        self._link(manifest)
        return manifest


def open_derived(spec: ArtifactSpec, *, data_root: Path) -> ArtifactWriter:
    """``ArtifactWriter.create`` for an id mlverify builds from a run id (an evidence copy, an
    access receipt, a code trace): the run id met the name rule of its own time when it was
    created, so a run 0.18 named ``aux.v1`` can still be resumed and given new artifacts."""
    return ArtifactWriter._open(spec, Path(data_root))
