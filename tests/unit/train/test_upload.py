import subprocess
import sys
from pathlib import Path

import pytest

from mlverify.backup import dest as destmod
from mlverify.core.errors import MLverifyError, PlatformError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.train.checkpoints import mark_final, register
from mlverify.train.schema import TrainRecord
from mlverify.train.upload import NAME_COLLISION, dest_kind, merge_uploads, remote_names, upload


def _record() -> TrainRecord:
    return TrainRecord(
        run_id="r1",
        dataset="tiny",
        plan_id="fixed-v1",
        trained_on=["train"],
        config_hash="ab" * 32,
        cwd="w",
        command=["python"],
    )


def _registered(roots):
    w = roots.data / "work" / "weights"
    w.mkdir(parents=True)
    (w / "best.pt").write_bytes(b"best")
    (w / "last.pt").write_bytes(b"last")
    rec, _ = register(_record(), [w / "best.pt", w / "last.pt"], data_root=roots.data, attempt=1)
    return mark_final(rec, "work/weights/best.pt", sha256_file(w / "best.pt")), w


@pytest.mark.parametrize(
    "dest, kind",
    [
        ("gdrive:mlverify/weights", "rclone"),
        ("s3-team:bucket/w", "rclone"),
        ("remote:", "rclone"),
        ("C:/vault/weights", "local"),
        ("C:\\vault", "local"),
        ("/mnt/vault", "local"),
        ("vault", "local"),
    ],
)
def test_dest_kind(dest, kind):
    assert dest_kind(dest) == kind


@pytest.mark.skipif(
    sys.platform != "win32", reason="a bare drive letter is only ever local on Windows itself"
)
def test_dest_kind_drive_relative_path_is_local_on_windows():
    """rclone itself reads a single letter + ':' as a drive on Windows, whatever follows -- so
    ``C:backup`` (drive-relative, no slash) is local there even though ``_DRIVE`` alone would
    not catch it, and even though the same string is a remote named ``C`` on every other OS."""
    assert dest_kind("C:backup") == "local"


def test_local_upload_copies_verifies_and_is_idempotent(roots, tmp_path):
    rec, w = _registered(roots)
    dest = tmp_path / "vault"
    out = upload(rec, str(dest), data_root=roots.data)
    assert out.uploaded == 2 and out.skipped == 0
    assert sorted(r.name for r in out.records) == ["best.pt", "last.pt"]
    assert all(r.verified and r.kind == "local" and r.dest == str(dest) for r in out.records)
    assert sha256_file(dest / "r1" / "best.pt") == sha256_file(w / "best.pt")
    again = upload(rec, str(dest), data_root=roots.data)
    assert again.uploaded == 0 and again.skipped == 2 and all(r.verified for r in again.records)
    only = upload(rec, str(tmp_path / "v2"), data_root=roots.data, only_final=True)
    assert [r.name for r in only.records] == ["best.pt"]


def test_local_upload_refuses_changed_or_missing_source(roots, tmp_path):
    rec, w = _registered(roots)
    (w / "best.pt").write_bytes(b"changed")
    with pytest.raises(ValidationFailed, match="changed since") as ei:
        upload(rec, str(tmp_path / "vault"), data_root=roots.data)
    assert ei.value.fields == {"checkpoint": "work/weights/best.pt"}
    (w / "best.pt").unlink()
    with pytest.raises(ValidationFailed, match="missing") as ei:
        upload(rec, str(tmp_path / "vault"), data_root=roots.data)
    assert ei.value.fields == {"checkpoint": "work/weights/best.pt"}
    assert not (tmp_path / "vault" / "r1" / "last.pt").exists()  # nothing copied before the check


def test_same_named_checkpoints_upload_under_folder_qualified_names(roots, tmp_path):
    """VCP-039: two checkpoints named best.pt in different folders no longer stop the upload;
    each goes up under the shortest folder-qualified name that tells them apart, and a name
    that is unique in the run (last.pt) stays as it is."""
    rec, w = _registered(roots)
    other = roots.data / "work" / "run2" / "best.pt"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"different best")
    rec, _ = register(rec, [other], data_root=roots.data, attempt=1)

    out = upload(rec, str(tmp_path / "vault"), data_root=roots.data)

    assert sorted(r.name for r in out.records) == ["last.pt", "run2__best.pt", "weights__best.pt"]
    assert all(r.verified for r in out.records) and out.uploaded == 3
    vault = tmp_path / "vault" / "r1"
    assert (vault / "weights__best.pt").read_bytes() == b"best"
    assert (vault / "run2__best.pt").read_bytes() == b"different best"


def test_final_only_upload_uses_the_same_names_as_a_full_upload(roots, tmp_path):
    """Names are worked out over every checkpoint of the run, so --final does not upload the
    final best.pt under a different name than a full upload would."""
    rec, w = _registered(roots)
    other = roots.data / "work" / "run2" / "best.pt"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"different best")
    rec, _ = register(rec, [other], data_root=roots.data, attempt=1)

    out = upload(rec, str(tmp_path / "vault"), data_root=roots.data, only_final=True)

    assert [r.name for r in out.records] == ["weights__best.pt"]


def test_remote_names_use_the_shortest_distinguishing_folders():
    paths = [
        "ckpt/fold-0/best/model.pt",
        "ckpt/fold-1/best/model.pt",
        "ckpt/last.pt",
        "a/x/model2.pt",
        "b/a/x/model2.pt",
        "C:/w/solo.pt",
    ]

    assert remote_names(paths) == {
        "ckpt/fold-0/best/model.pt": "fold-0__best__model.pt",
        "ckpt/fold-1/best/model.pt": "fold-1__best__model.pt",
        "ckpt/last.pt": "last.pt",
        "a/x/model2.pt": "a__x__model2.pt",
        "b/a/x/model2.pt": "b__a__x__model2.pt",
        "C:/w/solo.pt": "solo.pt",
    }


def test_remote_names_never_carry_a_drive_or_a_root():
    names = remote_names(["C:/w/model.pt", "D:/w/model.pt", "/mnt/w/model.pt"])

    assert names == {
        "C:/w/model.pt": "C__w__model.pt",
        "D:/w/model.pt": "D__w__model.pt",
        "/mnt/w/model.pt": "mnt__w__model.pt",
    }


def test_resume_same_path_different_sha_uploads_newest_not_a_collision(roots, tmp_path):
    """I1: a --resume that changes a checkpoint's bytes registers a SECOND CheckpointRecord for
    the SAME path (old sha, then new sha) -- that is history, not a name collision, and only
    the newest bytes should be uploaded."""
    rec = _record()
    w = roots.data / "work" / "weights"
    w.mkdir(parents=True)
    (w / "best.pt").write_bytes(b"best v1")
    rec, _ = register(rec, [w / "best.pt"], data_root=roots.data, attempt=1)
    old_sha = sha256_file(w / "best.pt")
    (w / "best.pt").write_bytes(b"best v2")
    rec, _ = register(rec, [w / "best.pt"], data_root=roots.data, attempt=2)
    new_sha = sha256_file(w / "best.pt")
    rec = mark_final(rec, "work/weights/best.pt", new_sha)
    assert [c.sha256 for c in rec.checkpoints] == [old_sha, new_sha]

    dest = tmp_path / "vault"
    out = upload(rec, str(dest), data_root=roots.data)
    assert out.uploaded == 1 and out.skipped == 0
    assert [r.sha256 for r in out.records] == [new_sha]
    assert sha256_file(dest / "r1" / "best.pt") == new_sha

    # last.pt also present (a normal run's checkpoints): still no collision, one more upload
    (w / "last.pt").write_bytes(b"last")
    rec, _ = register(rec, [w / "last.pt"], data_root=roots.data, attempt=2)
    out2 = upload(rec, str(tmp_path / "vault2"), data_root=roots.data)
    assert out2.uploaded == 2 and out2.skipped == 0
    assert sorted(r.name for r in out2.records) == ["best.pt", "last.pt"]


class FakeRclone:
    """A remote that remembers what was copied; ``hashsum`` reports what it holds."""

    def __init__(self, *, corrupt: str | None = None, fail_copy: bool = False):
        self.store: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.corrupt = corrupt
        self.fail_copy = fail_copy

    def __call__(self, args):
        self.calls.append(args)
        if args[1] == "copyto":
            if self.fail_copy:
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="copy failed")
            src, target = args[2], args[3]
            self.store[target.rsplit("/", 1)[1]] = sha256_file(Path(src))
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        if args[1] == "hashsum":
            lines = [
                f"{'0' * 64 if name == self.corrupt else sha}  {name}"
                for name, sha in self.store.items()
            ]
            return subprocess.CompletedProcess(args, 0, stdout="\n".join(lines) + "\n", stderr="")
        raise AssertionError(args)


def test_rclone_upload_verifies_via_hashsum(roots):
    rec, w = _registered(roots)
    remote = FakeRclone()
    out = upload(rec, "gdrive:mlverify/weights", data_root=roots.data, runner=remote)
    assert out.uploaded == 2 and out.skipped == 0 and all(r.verified for r in out.records)
    assert all(r.kind == "rclone" and r.dest == "gdrive:mlverify/weights" for r in out.records)
    copy_calls = [c for c in remote.calls if c[1] == "copyto"]
    assert (
        copy_calls[0][3] == "gdrive:mlverify/weights/r1/best.pt" and "--checksum" in copy_calls[0]
    )
    again = upload(rec, "gdrive:mlverify/weights", data_root=roots.data, runner=remote)
    assert again.uploaded == 0 and again.skipped == 2 and all(r.verified for r in again.records)


def test_rclone_upload_reports_unverified_and_failures(roots):
    rec, w = _registered(roots)
    bad = FakeRclone(corrupt="last.pt")
    out = upload(rec, "gdrive:w", data_root=roots.data, runner=bad)
    assert {r.name: r.verified for r in out.records} == {"best.pt": True, "last.pt": False}
    with pytest.raises(MLverifyError, match="copyto failed"):
        upload(rec, "gdrive:w", data_root=roots.data, runner=FakeRclone(fail_copy=True))


def test_default_runner_requires_rclone(roots, monkeypatch):
    rec, _ = _registered(roots)
    monkeypatch.setattr(destmod.shutil, "which", lambda name, *a, **k: None)
    with pytest.raises(MLverifyError, match="rclone_not_found"):
        upload(rec, "gdrive:w", data_root=roots.data)


def test_merge_uploads_replaces_same_identity(roots, tmp_path):
    rec, w = _registered(roots)
    out = upload(rec, str(tmp_path / "vault"), data_root=roots.data)
    merged = merge_uploads(rec, out.records)
    assert len(merged.uploads) == 2
    merged2 = merge_uploads(
        merged, upload(rec, str(tmp_path / "vault"), data_root=roots.data).records
    )
    assert (
        len(merged2.uploads) == 2
        and merged2.uploads[0].uploaded_at >= merged.uploads[0].uploaded_at
    )
    merged3 = merge_uploads(
        merged2, upload(rec, str(tmp_path / "v2"), data_root=roots.data).records
    )
    assert len(merged3.uploads) == 4


def test_rclone_failure_message_is_redacted(roots):
    rec, _ = _registered(roots)
    secret = "fakesecretfakesecretfakesecret1234"

    def runner(args):
        if args[1] == "hashsum":
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"copy failed key={secret}")

    with pytest.raises(MLverifyError, match="copyto failed") as ei:
        upload(rec, "gdrive:w", data_root=roots.data, runner=runner)
    assert secret not in str(ei.value) and "<redacted>" in str(ei.value)


def test_rclone_upload_hashsum_failure_is_a_platform_error(roots):
    """Going through `backup/dest.py`'s `RcloneDest` means a `hashsum` that runs and fails is no
    longer silently "nothing there" (the old `_hashsum` treated any non-zero exit that way): it
    is now a `PlatformError`, redacted, and raised before a single byte is copied."""
    rec, _ = _registered(roots)
    secret = "fakesecretfakesecretfakesecret1234"

    def runner(args):
        assert args[1] != "copyto"  # the before-hashsum must fail first: nothing to copy yet
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"token={secret}")

    with pytest.raises(PlatformError, match="hashsum failed") as ei:
        upload(rec, "gdrive:w", data_root=roots.data, runner=runner)
    assert secret not in str(ei.value) and "<redacted>" in str(ei.value)


def test_paths_no_folder_can_tell_apart_are_a_name_collision():
    backslash = chr(92)
    with pytest.raises(ValidationFailed, match=NAME_COLLISION) as ei:
        remote_names(["w/a.pt", f"w{backslash}a.pt"])
    assert ei.value.fields == {"checkpoint": "w__a.pt"}


@pytest.mark.parametrize("bad", ["", ".", "//"])
def test_a_path_without_a_file_name_is_refused_cleanly(bad):
    with pytest.raises(ValidationFailed, match="no file name"):
        remote_names(["w/model.pt", bad])
