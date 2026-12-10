"""Where copies live (spec 5, 6.1): an rclone remote or a local directory behind one small
interface, so push / verify / pull never branch on the kind again. rclone is shelled out through
an injectable runner and every byte it prints is redacted before it can reach a message
(spec 9)."""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mlverify.backup.schema import FileEntry, RemoteCopy
from mlverify.core.errors import MLverifyError, PlatformError
from mlverify.core.hashing import sha256_file
from mlverify.core.proc import Runner, default_runner, last_line, redact, resolve_program, run_as

# The rclone command prefix; the end-to-end test points it at a stand-in script.
RCLONE: list[str] = ["rclone"]
ConfState = Literal["present", "absent", "unknown"]
# rclone's exit codes for "directory not found" and "file not found": nothing there yet.
NOT_THERE = (3, 4)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_REMOTE = re.compile(r"^[A-Za-z0-9_-]+:")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_DRIVE_LETTER = re.compile(r"^[A-Za-z]:")


def dest_kind(dest: str) -> Literal["rclone", "local"]:
    """``remote:path`` is rclone unless it names a Windows drive. ``C:/`` or ``C:\\`` reads as a
    local drive on every platform; on Windows itself, a bare single letter followed by ``:`` is
    *always* a drive -- even drive-relative, with no slash, like ``C:backup`` -- because that is
    how rclone itself reads a destination string when it is the one running on Windows."""
    if _DRIVE.match(dest):
        return "local"
    if sys.platform == "win32" and _DRIVE_LETTER.match(dest):
        return "local"
    return "rclone" if _REMOTE.match(dest) else "local"


def _inside(path: str, base: str) -> bool:
    child = os.path.normcase(str(Path(path).resolve()))
    parent = os.path.normcase(str(Path(base).resolve()))
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def covers(dest: str, copy: RemoteCopy) -> bool:
    """spec 2026-10-04 §5.1: a remote_copy is checked where it lies, and never pushed, only when
    it is off this machine already (on an rclone remote) or lies inside this very local
    destination. Any other copy is handled at ``dest`` exactly like a file."""
    if dest_kind(copy.dest) == "rclone":
        return True
    return dest_kind(dest) == "local" and _inside(copy.dest, dest)


def travels(entry: FileEntry, dest: str) -> bool:
    """Whether ``entry`` belongs at ``dest`` under the layout ``<dest>/<root>/<path>``: every
    file, and every remote_copy ``dest`` does not cover."""
    return entry.remote is None or not covers(dest, entry.remote)


def copy_path(copy: RemoteCopy) -> Path:
    """Where ``train upload`` put a local copy: ``<dest>/<run>/<name>``."""
    return Path(copy.dest) / copy.run / copy.name


def _failed(what: str, proc: Any) -> PlatformError:
    detail = last_line(proc.stderr or proc.stdout or "")
    return PlatformError(
        f"rclone {what} failed (exit {proc.returncode}): {detail}",
        fields={"exit_code": proc.returncode},
    )


@dataclass(frozen=True)
class LocalDest:
    """A directory on this machine or a mounted drive; copies are read back to verify."""

    dest: str
    kind: Literal["local"] = "local"

    def _target(self, sub: str, rel: str) -> Path:
        return Path(self.dest) / sub / rel

    def hashes(self, sub: str, rels: Iterable[str]) -> dict[str, str]:
        """{relative path: sha256} of the listed files that exist under ``<dest>/<sub>``."""
        out: dict[str, str] = {}
        for rel in rels:
            p = self._target(sub, rel)
            if p.is_file():
                out[rel] = sha256_file(p)
        return out

    def put(self, src: Path, sub: str, rel: str) -> None:
        target = self._target(sub, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)

    def get(self, sub: str, rel: str, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self._target(sub, rel), dst)


@dataclass(frozen=True)
class RcloneDest:
    """``remote:path``; hashes come from ``rclone hashsum sha256``, copies go through
    ``copyto --checksum``, and ``forget`` is ``rclone config delete <remote>``."""

    dest: str
    runner: Runner
    kind: Literal["rclone"] = "rclone"

    def _path(self, sub: str, rel: str = "") -> str:
        base = f"{self.dest.rstrip('/')}/{sub}"
        return f"{base}/{rel}" if rel else base

    def _run(self, *args: str) -> Any:
        return self.runner([*RCLONE, *args])

    def hashes(self, sub: str, rels: Iterable[str]) -> dict[str, str]:
        """``rclone hashsum sha256 <dest>/<sub>`` as {relative path: sha}, limited to ``rels``.
        A base that is not there yet is empty; any other failure, and any token that is not a
        sha256 (a backend that cannot hash reports ``UNSUPPORTED``), is an error -- treating it
        as "the destination holds nothing" would push everything again and verify nothing."""
        proc = self._run("hashsum", "sha256", self._path(sub))
        if proc.returncode in NOT_THERE:
            return {}
        if proc.returncode != 0:
            raise _failed("hashsum", proc)
        wanted = set(rels)
        out: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) != 2:
                continue
            if not _SHA256.fullmatch(parts[0]):
                raise PlatformError(
                    f"rclone hashsum: {self._path(sub)} does not report sha256 "
                    f"({redact(line)[:80]})",
                    fields={"dest": self.dest},
                )
            if parts[1].strip() in wanted:
                out[parts[1].strip()] = parts[0]
        return out

    def put(self, src: Path, sub: str, rel: str) -> None:
        proc = self._run("copyto", str(src), self._path(sub, rel), "--checksum")
        if proc.returncode != 0:
            raise _failed("copyto", proc)

    def get(self, sub: str, rel: str, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        proc = self._run("copyto", self._path(sub, rel), str(dst))
        if proc.returncode != 0:
            raise _failed("copyto", proc)

    def forget(self) -> str:
        """``rclone config delete <remote>``: the credential is gone from this machine. mlverify
        never reads what the config held."""
        remote = self.dest.split(":", 1)[0]
        proc = self._run("config", "delete", remote)
        if proc.returncode != 0:
            raise _failed("config delete", proc)
        return remote


Destination = LocalDest | RcloneDest


def _rclone_runner(runner: Runner | None, dest: str) -> Runner:
    if runner is not None:
        return runner
    program = resolve_program(RCLONE[0])
    if program is None:
        raise MLverifyError(
            f"rclone_not_found: {RCLONE[0]!r} is not on PATH; install it or use a local directory",
            fields={"dest": dest},
        )
    return run_as(program, default_runner)


def open_dest(dest: str, runner: Runner | None = None) -> Destination:
    """``remote:path`` -> rclone; a Windows drive, drive-relative or plain path -> local."""
    if dest_kind(dest) == "local":
        return LocalDest(dest)
    return RcloneDest(dest, _rclone_runner(runner, dest))


def rclone_conf_state(runner: Runner | None = None) -> ConfState:
    """Whether an rclone config file exists here -- judged by the path ``rclone config file``
    prints, never by reading the file (spec 9). ``unknown`` when rclone is not installed."""
    if runner is None:
        program = resolve_program(RCLONE[0])
        if program is None:
            return "unknown"
        runner = run_as(program, default_runner)
    proc = runner([*RCLONE, "config", "file"])
    lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
    if proc.returncode != 0 or not lines:
        return "unknown"
    return "present" if Path(lines[-1]).is_file() else "absent"
