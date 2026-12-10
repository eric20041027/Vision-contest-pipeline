import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

import mlverify
from mlverify.core.proc import (
    GIT_LOCAL_ENV,
    _kill_tree,
    default_runner,
    git_environment,
    last_line,
    redact,
    resolve_program,
)
from mlverify.train import gitstate

SECRET = "fakesecretfakesecretfakesecret1234"


def test_redact_rules():
    assert redact(f"KAGGLE_KEY={SECRET} done") == "KAGGLE_KEY=<redacted>"
    assert redact("Authorization: Bearer abc.def") == "Authorization=<redacted>"
    assert redact("token: xyz") == "token=<redacted>"
    assert redact(f"echo {SECRET}") == "echo <redacted>"
    assert redact("short id S1 ok") == "short id S1 ok"


def test_last_line_is_redacted_and_handles_empty():
    assert last_line(f"first\n\n401 denied key={SECRET}\n \n") == "401 denied key=<redacted>"
    assert last_line("") == "" and last_line(" \n\n") == ""


def test_default_runner_runs_a_subprocess():
    proc = default_runner([sys.executable, "-c", "print('hi')"])
    assert proc.returncode == 0 and proc.stdout.strip() == "hi"


def test_git_environment_drops_repository_local_variables(monkeypatch):
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'safe.directory=*'")
    env = git_environment()
    assert not {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"} & set(env)
    assert env["GIT_CONFIG_PARAMETERS"] == "'safe.directory=*'" and env["GIT_OPTIONAL_LOCKS"] == "0"
    assert GIT_LOCAL_ENV == gitstate._LOCAL_ENV
    assert isinstance(GIT_LOCAL_ENV, frozenset) and len(GIT_LOCAL_ENV) == 13


def test_git_environment_is_a_copy_that_pins_optional_locks(monkeypatch):
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "1")
    monkeypatch.setenv("GIT_DIR", "x")
    env = git_environment()
    assert env["GIT_OPTIONAL_LOCKS"] == "0"
    assert os.environ["GIT_OPTIONAL_LOCKS"] == "1" and os.environ["GIT_DIR"] == "x"
    env["PROBE"] = "1"
    assert "PROBE" not in os.environ


# -- finding external programs ---------------------------------------------------------------------

SRC = Path(mlverify.__file__).parent


@dataclass(frozen=True)
class FakeProc:
    pid: int

    def kill(self) -> None:
        pass


def _executable(path: Path) -> Path:
    path.write_bytes(b"")
    path.chmod(0o755)
    return path


@pytest.mark.skipif(
    sys.platform != "win32", reason="the current-folder lookup is Windows behaviour"
)
def test_resolve_program_skips_the_current_folder_on_windows(tmp_path, monkeypatch):
    here, on_path = tmp_path / "here", tmp_path / "bin"
    here.mkdir()
    on_path.mkdir()
    _executable(here / "git.exe")
    _executable(on_path / "git.exe")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(on_path))
    found = resolve_program("git")
    assert found is not None
    assert os.path.normcase(found) == os.path.normcase(str(on_path / "git.exe"))


@pytest.mark.skipif(
    sys.platform != "win32", reason="the current-folder lookup is Windows behaviour"
)
def test_resolve_program_finds_nothing_that_is_only_in_the_current_folder(tmp_path, monkeypatch):
    _executable(tmp_path / "rclone.exe")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "")
    assert resolve_program("rclone") is None


def test_resolve_program_ignores_relative_path_entries(tmp_path, monkeypatch):
    """``.`` or an empty entry in PATH would bring the current folder back in."""
    name = "git.exe" if sys.platform == "win32" else "git"
    _executable(tmp_path / name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", ""]))
    assert resolve_program("git") is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX lookup")
def test_resolve_program_finds_a_program_on_path_on_posix(tmp_path, monkeypatch):
    exe = _executable(tmp_path / "git")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert resolve_program("git") == str(exe)


def test_resolve_program_keeps_a_path_as_given(tmp_path):
    exe = _executable(tmp_path / "kaggle.exe")
    assert resolve_program(str(exe)) == str(exe)
    assert resolve_program(str(tmp_path / "missing.exe")) is None


def test_kill_tree_runs_taskkill_from_the_system_folder(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    _kill_tree(FakeProc(pid=4321))
    assert Path(calls[0][0]) == Path("C:/Windows/System32/taskkill.exe")
    assert calls[0][1:] == ["/T", "/F", "/PID", "4321"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows extension lookup")
def test_resolve_program_never_picks_a_batch_wrapper_for_a_bare_name(tmp_path, monkeypatch):
    """A bare name runs as Windows would run it, ``<name>.exe``: a ``.cmd`` or ``.bat`` wrapper
    would re-parse every argument through cmd.exe. A wrapper named in full is used as given."""
    _executable(tmp_path / "kaggle.cmd")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert resolve_program("kaggle") is None
    exe = _executable(tmp_path / "kaggle.exe")
    assert os.path.normcase(resolve_program("kaggle")) == os.path.normcase(str(exe))
    assert resolve_program(str(tmp_path / "kaggle.cmd")) == str(tmp_path / "kaggle.cmd")


def test_kill_tree_ignores_an_empty_system_root(monkeypatch):
    """An empty SystemRoot would make taskkill a path relative to the current folder."""
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", "")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    _kill_tree(FakeProc(pid=4321))
    assert Path(calls[0][0]) == Path("C:/Windows/System32/taskkill.exe")


def test_kill_tree_still_kills_the_child_when_taskkill_cannot_start(monkeypatch):
    killed = []

    def missing(args, **kw):
        raise FileNotFoundError(args[0])

    class Proc:
        pid = 4321

        def kill(self) -> None:
            killed.append(self.pid)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", missing)
    _kill_tree(Proc())
    assert killed == [4321]


def test_external_programs_are_found_through_resolve_program():
    """No call site outside core/proc.py and train/run.py looks a program up with shutil.which:
    on Windows it would look in the current folder first."""
    hits = {
        p.relative_to(SRC).as_posix()
        for p in SRC.rglob("*.py")
        if "shutil.which(" in p.read_text(encoding="utf-8")
    }
    assert hits <= {"core/proc.py", "train/run.py"}
