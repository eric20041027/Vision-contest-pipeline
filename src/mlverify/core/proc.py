"""Subprocess plumbing shared by every layer that shells out (rclone, kaggle, git): an injectable
runner that inherits the environment and records none of it, the environment every git call runs
in, and the redaction every byte of a third-party CLI's output passes through before it can reach
a message, a VERDICT, a log or a ledger."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]

_KV = re.compile(r"(?im)(key|token|secret|password|authorization)\s*[=:]\s*.+$")
_BEARER = re.compile(r"(?i)\bbearer\s+\S+")
_LONG = re.compile(r"[A-Za-z0-9+/_-]{32,}")
# On a timeout the kill must reach everything a timed child started. On POSIX the child leads a
# new session, which ``killpg`` ends. On Windows it stays in the caller's process group:
# ``taskkill /T`` finds the tree by parent pid, and a child in a new group would ignore Ctrl+C --
# while the caller's wait for it cannot be interrupted there.
_NEW_SESSION: dict[str, Any] = {} if sys.platform == "win32" else {"start_new_session": True}
# git's repository-local variables (`git rev-parse --local-env-vars`). Inherited from a git hook,
# `git submodule foreach` or a shell, they would point every call at another repository and copy
# its content into what is recorded. The config git passes through the environment
# (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT and its KEY/VALUE pairs) is kept, as git keeps it when
# it switches to another repository itself: a container's safe.directory must still apply.
GIT_LOCAL_ENV = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_GRAFT_FILE",
        "GIT_INDEX_FILE",
        "GIT_SHALLOW_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_REPLACE_REF_BASE",
        "GIT_PREFIX",
    }
)


def default_runner(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Inherits the environment (the CLI needs its credentials) and records none of it."""
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def git_environment() -> dict[str, str]:
    """The environment of every git call: without git's repository-local variables, so only the
    repository containing the call's directory is looked at; with ``GIT_OPTIONAL_LOCKS=0``, so
    ``git status`` never rewrites that repository's index (``git diff`` may still refresh its stat
    cache)."""
    env = {key: value for key, value in os.environ.items() if key not in GIT_LOCAL_ENV}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """End ``proc`` and everything it started. A wrapper -- a ``uv tool`` shim -- runs the real
    program as a child that keeps the pipes open, so killing the wrapper alone would leave its
    caller waiting for that child."""
    if sys.platform == "win32":
        # /T the whole tree, /F forcibly. No check: a tree that already ended is fine.
        # Never the current folder: an empty SystemRoot would make the path relative to it.
        system = os.environ.get("SystemRoot") or "C:/Windows"
        taskkill = os.path.join(system, "System32", "taskkill.exe")
        with contextlib.suppress(OSError):  # no taskkill there: the kill below still runs
            subprocess.run([taskkill, "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        with contextlib.suppress(ProcessLookupError):  # the group is gone already
            os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):  # should the tree kill have missed the child, end it
        proc.kill()


def timed_runner(seconds: float) -> Runner:
    """``default_runner`` with a time limit: past it the child's whole process tree is killed and
    ``subprocess.TimeoutExpired`` raised. For calls made while a lock is held -- a submissions
    list inside the ledger's transaction (spec 2026-10-04 §6.3) -- never for an upload itself."""

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        with subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **_NEW_SESSION,
        ) as proc:
            try:
                stdout, stderr = proc.communicate(timeout=seconds)
            except BaseException:
                # The time limit, Ctrl+C or any other exception: as ``subprocess.run`` does, the
                # child -- and here everything it started -- must not outlive the call.
                _kill_tree(proc)
                proc.communicate()  # collect what is left once the pipes close
                raise
        return subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)

    return run


def redact(text: str) -> str:
    text = _KV.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    text = _BEARER.sub("bearer <redacted>", text)
    return _LONG.sub("<redacted>", text)


def last_line(text: str) -> str:
    """The last non-empty line of a CLI's output, redacted: what an error message may quote."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return redact(lines[-1]) if lines else ""


# The extensions that make a name runnable on Windows when PATHEXT is unset.
_DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD"


def _with_extensions(path: str) -> list[str]:
    """The files ``path`` can name. On POSIX, and on Windows when ``path`` already ends in a
    PATHEXT extension (``kaggle.exe``, a ``kaggle.cmd`` named in full), ``path`` itself.
    Otherwise, on Windows, ``path`` with ``.exe`` -- what ``CreateProcess`` adds: a ``.cmd`` or
    ``.bat`` wrapper found for a bare name would re-parse every argument through cmd.exe, and
    ``python3.11`` ends in ``.11``, which is no extension."""
    if sys.platform != "win32":
        return [path]
    pathext = os.environ.get("PATHEXT") or _DEFAULT_PATHEXT
    extensions = {ext.lower() for ext in pathext.split(os.pathsep) if ext}
    if os.path.splitext(path)[1].lower() in extensions:
        return [path]
    return [path + ".exe"]


def resolve_program(name: str) -> str | None:
    """The full path of the program ``name`` names, None when there is none.

    A name with a directory part is looked up there only. A bare name is looked up in the
    absolute directories of PATH and never in the current folder: on Windows ``shutil.which`` and
    ``CreateProcess`` both look there first, so a ``git.exe`` left in the folder mlverify runs
    from would run in place of the real one. Relative and empty PATH entries would bring that
    folder back, so they are skipped too, on every platform. Every candidate is checked with
    ``shutil.which`` given a full path, which looks in that one directory only."""
    if os.path.dirname(name):
        bases = [name]
    else:
        entries = (
            entry.strip('"') for entry in os.environ.get("PATH", os.defpath).split(os.pathsep)
        )
        bases = [os.path.join(entry, name) for entry in entries if entry and os.path.isabs(entry)]
    for base in bases:
        for candidate in _with_extensions(base):
            found = shutil.which(candidate)
            if found is not None:
                return found
    return None


def run_as(program: str, runner: Runner) -> Runner:
    """``runner`` with the first argument replaced by ``program``, the path ``resolve_program``
    found: the command keeps the name it was written with, the process starts from that path."""
    return lambda args: runner([program, *args[1:]])
