"""The evidence graph (spec 7): from a conclusion to every file that supports it.

A conclusion is a final submission, a judgement, a run, or a whole dataset. Walking it yields the
files a reader would need to reproduce or re-verify that conclusion, each tagged with a role (and
so a tier) and with the conclusions it serves. Nothing here copies anything.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from itertools import islice
from pathlib import Path
from typing import Any, Protocol

from mlverify.artifact import store
from mlverify.artifact.authorization import BASIS_INPUT, load_authorization, parse_basis
from mlverify.artifact.authorization import KIND as AUTHORIZATION_KIND
from mlverify.backup.completeness import manifest_gaps
from mlverify.backup.ledger import BackupLedger
from mlverify.backup.manifest import default_manifest_id, locate_file, write_manifest
from mlverify.backup.manifest import external_path as external_path
from mlverify.backup.schema import ROLES, TIER_OF, BackupRow, FileEntry, Manifest, RemoteCopy
from mlverify.core.build import build_string
from mlverify.core.config import load_yaml_model
from mlverify.core.errors import IntegrityError, InvariantError, ValidationFailed
from mlverify.core.hashing import sha256_file, sha256_prefix
from mlverify.core.legacy import COMMAND_LOG_GLOBS
from mlverify.core.paths import (
    DatasetPaths,
    artifact_dir,
    logs_dir,
    resolve_stored_path,
    validate_name,
    validate_new_name,
)
from mlverify.core.time import stamp
from mlverify.data.evidence_ref import EvidenceRef, merge_refs
from mlverify.fuse.build import load_record, record_path
from mlverify.fuse.recipes import recipe_path
from mlverify.measure.ledger import JUDGEMENTS_LEDGER, READINGS_LEDGER, SIGMA_LEDGER
from mlverify.measure.prereg import list_preregs, load_prereg, prereg_path
from mlverify.measure.runs import load_run, run_dir
from mlverify.measure.schema import RunCard
from mlverify.submit.ledger import complete_length
from mlverify.submit.location import locate, read_only
from mlverify.submit.profile import load_profile
from mlverify.submit.stage import load_staged, stage_json
from mlverify.train.checkpoints import newest_per_path
from mlverify.train.records import events_path, has_record, train_dir, train_yaml
from mlverify.train.records import load_record as load_train_record
from mlverify.train.schema import TrainRecord
from mlverify.train.upload import remote_names

CONCLUSIONS = ("submission", "judgement", "run", "all")
HISTORY = "history.jsonl"
ANCHORS = "anchors.json"
ANCHORS_LOG = "anchors.log.jsonl"
MEASURE_LEDGERS = (
    (READINGS_LEDGER, "readings"),
    (JUDGEMENTS_LEDGER, "judgements"),
    (SIGMA_LEDGER, "sigma"),
    (ANCHORS, "anchors"),
    (ANCHORS_LOG, "anchors_log"),
)


def parse_conclusion(text: str) -> tuple[str, str]:
    """``all`` -> ("all", ""); ``run:<id>`` -> ("run", "<id>"); anything else is a FAIL."""
    kind, sep, ident = text.partition(":")
    if kind == "all" and not sep:
        return "all", ""
    if kind not in CONCLUSIONS or kind == "all" or not ident:
        raise ValidationFailed(
            f"bad conclusion {text!r}: expected submission:<id>, judgement:<prereg>, "
            "run:<id> or all"
        )
    validate_name(ident)
    return kind, ident


class Recorder(Protocol):
    """A replaceable recording end for the walk (0.17.0 spec 5.3): gc wants every file the walk
    reaches, not a hashed manifest. With one, ``Collector.add`` forwards each file untouched --
    nothing is hashed and ``entries`` stays empty -- and a walk unit that fails is taken back
    with ``mark`` / ``rollback``. ``tolerates`` is what that unit may raise and be stepped over;
    without a recorder only ``ValidationFailed`` is, as backup has always done."""

    tolerates: tuple[type[Exception], ...]

    def add(
        self,
        path: Path,
        role: str,
        conclusion: str,
        *,
        sha256: str | None = None,
        size: int | None = None,
        remote: RemoteCopy | None = None,
    ) -> None: ...

    def mark(self) -> int: ...

    def rollback(self, mark: int) -> None: ...


@dataclass
class Collector:
    data_root: Path
    configs_root: Path
    entries: dict[str, FileEntry] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    _seen: set[tuple[str, str]] = field(default_factory=set)
    recorder: Recorder | None = field(default=None, kw_only=True)

    def locate(self, path: Path) -> tuple[str, str, str | None]:
        """(root, relative posix path, source): ``mlverify.backup.manifest.locate_file``, the one
        rule the completeness check keys files by as well."""
        return locate_file(path, self.data_root, self.configs_root)

    def add(
        self,
        path: Path,
        role: str,
        conclusion: str,
        *,
        sha256: str | None = None,
        size: int | None = None,
        remote: RemoteCopy | None = None,
    ) -> None:
        """Record one file. A present file is hashed now; an absent one is listed with the sha a
        record vouches for (so verify / pull can still act on it), or dropped as `unlisted`.
        With a ``recorder`` the file is handed over as it is, and nothing here keeps it."""
        if self.recorder is not None:
            self.recorder.add(path, role, conclusion, sha256=sha256, size=size, remote=remote)
            return
        root, rel, source = self.locate(path)
        key = f"{root}/{rel}"
        entry = self.entries.get(key)
        if entry is not None:
            if conclusion not in entry.for_:
                entry.for_.append(conclusion)
            return
        present = path.is_file()
        if present and role == "submissions_log":
            # spec 2026-09-28 §4.2: backup takes no lock, so the ledger may be mid-row; the
            # manifest describes its whole rows only, and push sends exactly those bytes
            size = complete_length(path)
            sha256 = sha256_prefix(path, size)
        elif present:
            sha256 = sha256_file(path)
            size = path.stat().st_size
        elif sha256 is None:
            if key not in self.unlisted:
                self.unlisted.append(key)
            return
        else:
            self.missing.append(key)
            size = size or 0
        self.entries[key] = FileEntry(
            root=root,  # type: ignore[arg-type]
            path=rel,
            sha256=sha256,
            bytes=size,
            role=role,
            tier=TIER_OF[role],
            kind="remote_copy" if remote is not None else "file",
            present=present,
            remote=remote,
            source=source,
            for_=[conclusion],
        )

    def files_of(self) -> list[FileEntry]:
        return sorted(
            self.entries.values(), key=lambda e: (e.tier, ROLES.index(e.role), e.root, e.path)
        )

    def measure_ledgers(self, dpaths: DatasetPaths, conclusion: str) -> None:
        for name, role in MEASURE_LEDGERS:
            p = dpaths.measure_dir / name
            if p.is_file():
                self.add(p, role, conclusion)

    def dataset_basics(self, dpaths: DatasetPaths, plan_id: str | None, conclusion: str) -> None:
        if dpaths.card_yaml.is_file():
            self.add(dpaths.card_yaml, "dataset_card", conclusion)
        if plan_id is not None:
            self.add(dpaths.plan_json(plan_id), "plan", conclusion)
            unseal = dpaths.unseal_jsonl(plan_id)
            if unseal.is_file():
                self.add(unseal, "unseal_log", conclusion)

    def _dataset_paths(self, name: str) -> DatasetPaths:
        return DatasetPaths.resolve(name, data_root=self.data_root, configs_root=self.configs_root)

    def walk_run(self, run_id: str, conclusion: str) -> None:
        if (run_id, conclusion) in self._seen:
            return
        rdir = run_dir(self.data_root, run_id)
        if not (rdir / "run.yaml").is_file():  # marked seen only once it is really there, so a
            raise ValidationFailed(  # dangling run is reported for every conclusion that names it
                f"not_found: run {run_id!r} has no run.yaml under {rdir}", fields={"run": run_id}
            )
        self._seen.add((run_id, conclusion))
        card = load_run(self.data_root, run_id)
        self.add(rdir / "run.yaml", "run_card", conclusion)
        for ref in card.access:  # spec 8: the receipts are the evidence of what it trained on
            adir = artifact_dir(self.data_root, "access_receipt", ref.artifact_id)
            self.add(adir / "manifest.json", "access_receipt", conclusion)
            self.add(adir / "receipt.json", "access_receipt", conclusion, sha256=ref.receipt_sha256)
            if ref.source_audit is not None:  # 1b-2: the audit the receipt verified rows against
                sdir = artifact_dir(self.data_root, "source_audit", ref.source_audit)
                for name in ("manifest.json", "audit.json", "index.jsonl"):
                    self.add(sdir / name, "source_audit", conclusion)
        for ref in self._evidence_of(run_id, card.evidence):  # spec 2026-09-26 §6.1
            self._artifact(ref, conclusion)
        if (rdir / HISTORY).is_file():
            self.add(rdir / HISTORY, "history", conclusion)
        for entry in card.predictions.values():
            self.add(rdir / entry.path, "prediction", conclusion, sha256=entry.sha256)
        if record_path(self.data_root, run_id).is_file():
            self.add(record_path(self.data_root, run_id), "fuse_record", conclusion)
            rec = load_record(self.data_root, run_id)
            rpath = recipe_path(self._dataset_paths(card.dataset), rec.recipe_id)
            if rpath.is_file():
                self.add(rpath, "recipe", conclusion)
            for m in rec.members:
                self.walk_run(m.run, conclusion)
        if has_record(self.data_root, run_id):
            self.add(train_yaml(self.data_root, run_id), "train_record", conclusion)
            if events_path(self.data_root, run_id).is_file():
                self.add(events_path(self.data_root, run_id), "train_log", conclusion)
            tdir = train_dir(self.data_root, run_id)
            if tdir.is_dir():
                for p in sorted(tdir.rglob("*")):
                    if p.is_file():
                        self.add(p, "train_dir", conclusion)
            self._checkpoints(load_train_record(self.data_root, run_id), conclusion)
        dpaths = self._dataset_paths(card.dataset)
        self.dataset_basics(dpaths, card.plan_id, conclusion)
        self.measure_ledgers(dpaths, conclusion)

    def _evidence_of(self, run_id: str, card_refs: list[EvidenceRef]) -> list[EvidenceRef]:
        """Every reference, history included: run.yaml's, then train.yaml's it lacks."""
        if not has_record(self.data_root, run_id):
            return list(card_refs)
        return merge_refs(card_refs, load_train_record(self.data_root, run_id).evidence)

    def _artifact(self, ref: EvidenceRef, conclusion: str) -> None:
        """The artifact a run's ref pins, under the role its kind names; an authorization brings
        its basis along (0.18.0)."""
        self._artifact_files(
            ref.kind, ref.artifact_id, ref.kind, conclusion, pinned_sha=ref.manifest_sha256
        )
        if ref.kind == AUTHORIZATION_KIND:
            self._authorization_basis(ref, conclusion)

    def _artifact_files(
        self,
        kind: str,
        artifact_id: str,
        role: str,
        conclusion: str,
        pinned_sha: str | None = None,
    ) -> None:
        """An artifact's ``manifest.json`` and every file it lists, under ``role``. A manifest
        that cannot be read is listed with the sha that vouches for it (``pinned_sha``), or not
        at all, and its files are left out."""
        adir = artifact_dir(self.data_root, kind, artifact_id)
        self.add(adir / "manifest.json", role, conclusion, sha256=pinned_sha)
        try:
            manifest = store.load_manifest(self.data_root, kind, artifact_id)
        except (ValidationFailed, IntegrityError):
            return  # listed above as missing, with the sha that was pinned
        for f in manifest.files:
            self.add(adir / f.name, role, conclusion, sha256=f.sha256, size=f.bytes)

    def _authorization_basis(self, ref: EvidenceRef, conclusion: str) -> None:
        """What an authorization rests on (0.18.0, spec 2026-10-31 §4.8): an artifact basis is
        listed as ``authorization_basis`` -- with the sha the authorization pinned, so a basis
        that is gone is still named -- and a run basis is walked as a run. An authorization that
        cannot be read costs its basis and nothing else: it is already listed above. A run basis
        that names a run being walked ends there (``_seen``)."""
        try:
            manifest = store.load_manifest(self.data_root, ref.kind, ref.artifact_id)
            word, first, second = parse_basis(
                load_authorization(self.data_root, ref.artifact_id).basis
            )
        except (ValidationFailed, IntegrityError):
            return
        if word == "run":
            self.walk_run(first, conclusion)
            return
        pinned = next((i.sha256 for i in manifest.spec.inputs if i.name == BASIS_INPUT), None)
        self._artifact_files(first, second, "authorization_basis", conclusion, pinned_sha=pinned)

    def _checkpoints(self, record: TrainRecord, conclusion: str) -> None:
        """The newest record of every checkpoint path: a --resume that changed a path's bytes is
        history, but five folds that each write ``model.pt`` are five checkpoints (VCP-035). A
        copy `train upload` verified with the same bytes becomes a remote_copy instead of a file
        -- but only under a name that is this path's own: the name the upload gives it now, or
        the plain file name every upload used before 0.10.0. Matching bytes alone would hand a
        fold the copy of an identical sibling."""
        newest = newest_per_path(record.checkpoints)
        try:
            upload_names = remote_names(newest)
        except ValidationFailed:  # paths no folder tells apart: only plain names can match
            upload_names = {}
        for path, c in newest.items():
            own = {upload_names.get(path), Path(path).name}
            matches = [
                u for u in record.uploads if u.verified and u.sha256 == c.sha256 and u.name in own
            ]
            # spec 2026-10-04 §5.2: a copy on an rclone remote is off this machine already, so
            # it wins over a local one; within one kind the newest wins
            pick = next((u for u in reversed(matches) if u.kind == "rclone"), None)
            pick = pick or (matches[-1] if matches else None)
            remote = None
            if pick is not None:
                remote = RemoteCopy(dest=pick.dest, run=record.run_id, name=pick.name)
            self.add(
                resolve_stored_path(c.path, self.data_root),
                "checkpoint_final" if c.final else "checkpoint",
                conclusion,
                sha256=c.sha256,
                size=c.bytes,
                remote=remote,
            )

    def walk_judgement(self, dpaths: DatasetPaths, prereg_id: str, conclusion: str) -> None:
        path = prereg_path(dpaths, prereg_id)
        if not path.is_file():
            raise ValidationFailed(
                f"not_found: pre-registration {prereg_id!r} ({path})", fields={"prereg": prereg_id}
            )
        pr = load_prereg(dpaths, prereg_id)
        self.add(path, "prereg", conclusion)
        if dpaths.prereg_log.is_file():
            self.add(dpaths.prereg_log, "prereg_log", conclusion)
        self.measure_ledgers(dpaths, conclusion)
        self.walk_run(pr.baseline_run, conclusion)
        self.walk_run(pr.candidate_run, conclusion)

    def walk_submission(self, tpaths: DatasetPaths, submission_id: str, conclusion: str) -> None:
        profile, _ = load_profile(tpaths)
        if not stage_json(tpaths, submission_id).is_file():
            raise ValidationFailed(
                f"not_found: submission {submission_id!r} has no stage.json under "
                f"{tpaths.submission_dir(submission_id)}",
                fields={"id": submission_id},
            )
        staged = load_staged(tpaths, submission_id)
        self.add(tpaths.submit_yaml, "submit_profile", conclusion)
        ledger = locate(tpaths, profile)  # spec 2026-09-28 §3.1: where submit.yaml puts it
        if ledger.is_file():
            self.add(ledger, "submissions_log", conclusion)
        self.add(stage_json(tpaths, submission_id), "stage", conclusion)
        if staged.artifact.kind == "file":
            self.add(
                tpaths.submission_dir(submission_id) / str(staged.artifact.path),
                "artifact",
                conclusion,
                sha256=staged.artifact.sha256,
                size=staged.artifact.bytes,
            )
        if staged.artifact.code_snapshot:  # a kernel's notebook (0.18.0, spec 2026-10-31 §4.7)
            self._artifact_files(
                "code_snapshot", staged.artifact.code_snapshot, "code_snapshot", conclusion
            )
        self.walk_run(staged.eval_run, conclusion)
        if staged.test_run:
            self.walk_run(staged.test_run, conclusion)
        for w in staged.artifact.weights:
            self.walk_run(w.run, conclusion)
        epaths = self._dataset_paths(profile.eval_dataset)
        for pid in staged.gate.judgements:
            self.walk_judgement(epaths, pid, conclusion)
        self.dataset_basics(tpaths, profile.test_plan, conclusion)

    def attempt(self, label: str, walk: Callable[..., None], *args: Any) -> None:
        """``all`` means "everything this dataset still has": one conclusion whose evidence has
        gone missing is recorded and stepped over, never a reason to lose all the others.

        A walk that fails leaves nothing behind. What it listed is taken back, so the manifest
        never holds half a run -- a run.yaml without the evidence it names, which the self-check
        would take for a mlverify bug. The runs it visited are unmarked too: a later conclusion that
        names one walks it again, so a run that cannot be read is stepped over by every
        conclusion that names it, like a run that is gone, and a run that was read is listed.

        A failure is a ``ValidationFailed`` -- or, with a ``recorder``, whatever its
        ``tolerates`` names, and the recorder takes its own rows back."""
        take_back = self._checkpoint()
        tolerates = ValidationFailed if self.recorder is None else self.recorder.tolerates
        seen = set(self._seen)
        try:
            walk(*args)
        except tolerates as e:
            take_back()
            self._seen = seen
            self.skipped.append(f"{label}: {e}")

    def _checkpoint(self) -> Callable[[], None]:
        """A function that takes back everything recorded since now."""
        if self.recorder is not None:
            return partial(self.recorder.rollback, self.recorder.mark())
        n_entries, n_missing, n_unlisted = len(self.entries), len(self.missing), len(self.unlisted)

        def restore() -> None:
            # a walk only adds: new keys go to the end of the dict, new names to the lists
            self.entries = dict(islice(self.entries.items(), n_entries))
            self.missing = self.missing[:n_missing]
            self.unlisted = self.unlisted[:n_unlisted]

        return restore

    def walk_all(self, dpaths: DatasetPaths, *, split: bool = False) -> None:
        """Every conclusion this dataset still has. Backup lists them all under ``all``. With
        ``split`` each walk unit is its own conclusion -- ``run:<id>``, ``judgement:<name>/<pid>``,
        ``submission:<name>/<sid>`` and ``dataset:<name>`` for the dataset's own files, which
        are an attempt of their own -- so a recorder can tell which unit a file belongs to; the
        machine-wide logs are left out."""
        name = dpaths.name

        def conclusion_of(label: str) -> str:
            return label if split else "all"

        if dpaths.runs_dir.is_dir():
            for p in sorted(dpaths.runs_dir.glob("*/run.yaml")):
                try:
                    card = load_yaml_model(p, RunCard)
                except (ValidationFailed, OSError, UnicodeDecodeError):
                    continue  # another project's or a half-written card is not this dataset's
                if card.dataset == name:
                    label = f"run:{card.run_id}"
                    self.attempt(label, self.walk_run, card.run_id, conclusion_of(label))
        for pid in list_preregs(dpaths):
            label = f"judgement:{name}/{pid}" if split else f"judgement:{pid}"
            self.attempt(label, self.walk_judgement, dpaths, pid, conclusion_of(label))
        if dpaths.submit_yaml.is_file():
            label = f"submissions:{name}" if split else "submissions"
            self.attempt(label, self._walk_submissions, dpaths, None if split else "all")
        own = conclusion_of(f"dataset:{name}")
        if split:
            # a unit of its own, so a failure here is told apart from the units above and takes
            # back none of them; backup keeps the block outside any attempt, as it always has
            self.attempt(f"dataset:{name}", self._own_files, dpaths, own)
        else:
            self._own_files(dpaths, own)
            logs = {
                p.name: p
                for pattern in COMMAND_LOG_GLOBS
                for p in logs_dir(self.data_root).glob(pattern)
            }
            for name in sorted(logs):
                self.add(logs[name], "logs", own)

    def _own_files(self, dpaths: DatasetPaths, own: str) -> None:
        """The dataset's own files: card, plans, unseal logs, measure ledgers, samples and the
        raw manifest."""
        self.dataset_basics(dpaths, None, own)
        if dpaths.splits_dir.is_dir():
            for p in sorted(dpaths.splits_dir.glob("*.json")):
                self.add(p, "plan", own)
            for p in sorted(dpaths.splits_dir.glob("*.unseal.jsonl")):
                self.add(p, "unseal_log", own)
        self.measure_ledgers(dpaths, own)
        if dpaths.samples_jsonl.is_file():
            self.add(dpaths.samples_jsonl, "samples", own)
        if dpaths.raw_manifest.is_file():
            self.add(dpaths.raw_manifest, "raw_manifest", own)

    def _walk_submissions(self, dpaths: DatasetPaths, conclusion: str | None) -> None:
        """Every staged id of the ledger submit.yaml names, read without its lock (spec
        2026-09-28 §4.2). A profile that does not load or a shared ledger not adopted yet is
        stepped over like any other missing evidence. ``conclusion`` None: each submission is
        its own, ``submission:<name>/<sid>``."""
        profile, _ = load_profile(dpaths)
        for sid in read_only(dpaths, profile).ids():
            label = f"submission:{sid}" if conclusion else f"submission:{dpaths.name}/{sid}"
            self.attempt(label, self._walk_one_submission, dpaths, sid, conclusion or label)

    def _walk_one_submission(self, dpaths: DatasetPaths, sid: str, conclusion: str) -> None:
        """One ledger id: an id that is not a valid name (``submission_dir`` refuses it) fails
        only itself; an id with no ``stage.json`` is not this walk's concern."""
        if stage_json(dpaths, sid).is_file():
            self.walk_submission(dpaths, sid, conclusion)


@dataclass(frozen=True)
class ManifestResult:
    manifest: Manifest
    path: Path
    missing: list[str]
    unlisted: list[str]
    skipped: list[str]


def build_manifest(
    dataset: str,
    conclusion: str,
    *,
    manifest_id: str | None = None,
    data_root: Path | None = None,
    configs_root: Path | None = None,
) -> ManifestResult:
    """Walk the conclusion, write the manifest (once) and its ledger row."""
    paths = DatasetPaths.resolve(dataset, data_root=data_root, configs_root=configs_root)
    kind, ident = parse_conclusion(conclusion)
    if not paths.card_yaml.is_file():
        raise ValidationFailed(f"not_found: dataset {dataset!r} ({paths.card_yaml})")
    mid = manifest_id or default_manifest_id(conclusion)
    validate_name(mid)
    if paths.backup_manifest(mid).exists():
        raise ValidationFailed(f"exists: manifest {mid!r}", fields={"manifest": mid})
    validate_new_name(mid)
    # spec 2026-10-04 §4.1: stamped before the walk, so a checkpoint registered while it runs is
    # not this manifest's to list -- it makes the next one differ instead
    created = stamp()
    col = Collector(paths.data_root, paths.configs_root)
    if kind == "run":
        if not (run_dir(paths.data_root, ident) / "run.yaml").is_file():
            raise ValidationFailed(f"not_found: run {ident!r}", fields={"run": ident})
        if load_run(paths.data_root, ident).dataset != dataset:
            raise ValidationFailed(
                f"run {ident!r} belongs to dataset {load_run(paths.data_root, ident).dataset!r}, "
                f"not {dataset!r}",
                fields={"run": ident},
            )
        col.walk_run(ident, conclusion)
    elif kind == "judgement":
        col.walk_judgement(paths, ident, conclusion)
    elif kind == "submission":
        col.walk_submission(paths, ident, conclusion)
    else:
        col.walk_all(paths)
    manifest = Manifest(
        manifest_id=mid,
        dataset=dataset,
        conclusion=conclusion,
        created_at=created,
        mlverify_version=build_string(),
        data_root=paths.data_root.as_posix(),
        files=col.files_of(),
    )
    gaps = manifest_gaps(manifest, paths)
    if gaps:  # the walk left out a file its runs registered: a mlverify bug, so nothing is written
        raise InvariantError(
            f"walk_incomplete: the walk left out {len(gaps)} file(s) its runs registered, "
            f"first {gaps[0].what}; nothing was written",
            fields={"incomplete": len(gaps)},
        )
    path = write_manifest(paths, manifest)
    BackupLedger(paths.backup_log).append(
        BackupRow(
            event="manifest",
            ts=stamp(),
            manifest_id=mid,
            conclusion=conclusion,
            files=len(manifest.files),
            bytes_by_tier=manifest.bytes_by_tier(),
            missing=len(col.missing),
            remote_copies=sum(1 for f in manifest.files if f.kind == "remote_copy"),
        )
    )
    return ManifestResult(manifest, path, col.missing, col.unlisted, col.skipped)
