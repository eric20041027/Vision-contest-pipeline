"""``--plugin``: a module Python can import is imported as is; one it cannot see is looked for once
more in the current folder, which the installed ``mlverify`` command leaves off ``sys.path``."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from mlverify.core.errors import MLverifyError
from mlverify.measure.plugins import load_plugins

NAMES = (
    "cwd_plugin_a",
    "cwd_pkg_b",
    "cwd_ns_c",
    "cwd_plugin_dep",
    "cwd_taken",
    "cwd_nsx",
    "elsewhere_plugin_dep",
)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The current folder as the installed command sees it: not on ``sys.path``."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p not in ("", ".", str(tmp_path))])
    yield tmp_path
    for name in list(sys.modules):
        if name.split(".")[0] in NAMES:
            del sys.modules[name]


def _write(path, text: str = "VALUE = 1\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def test_a_module_in_the_current_folder_is_imported(folder):
    _write(folder / "cwd_plugin_a.py")
    before = list(sys.path)
    assert load_plugins(["cwd_plugin_a"]) == ["cwd_plugin_a"]
    assert sys.modules["cwd_plugin_a"].VALUE == 1
    assert sys.path == [*before, str(folder)]  # after the installed packages, never in front


@pytest.mark.parametrize(("package", "with_init"), [("cwd_pkg_b", True), ("cwd_ns_c", False)])
def test_a_module_in_a_package_of_the_current_folder_is_imported(folder, package, with_init):
    if with_init:
        _write(folder / package / "__init__.py", "")
    _write(folder / package / "metrics.py")
    assert load_plugins([f"{package}.metrics"]) == [f"{package}.metrics"]
    assert sys.modules[f"{package}.metrics"].VALUE == 1


def test_a_module_python_already_sees_leaves_sys_path_alone(folder):
    before = list(sys.path)
    assert load_plugins(["json"]) == ["json"]
    assert sys.path == before


def test_a_module_found_nowhere_says_the_current_folder_was_tried(folder):
    before = list(sys.path)
    with pytest.raises(MLverifyError, match="cannot import plugin") as raised:
        load_plugins(["cwd_plugin_a"])
    assert "No module named 'cwd_plugin_a'" in str(raised.value)
    assert "also looked in the current folder" in str(raised.value)
    assert sys.path == before


def test_a_missing_dependency_of_a_plugin_in_the_current_folder_is_what_is_reported(folder):
    _write(folder / "cwd_plugin_dep.py", "import not_a_real_dependency_xyz\n")
    before = list(sys.path)
    with pytest.raises(MLverifyError, match="cannot import plugin") as raised:
        load_plugins(["cwd_plugin_dep"])
    assert "No module named 'not_a_real_dependency_xyz'" in str(raised.value)
    assert sys.path == before


def test_the_command_imports_a_plugin_from_the_folder_it_runs_in(roots, tmp_path):
    # "-P" keeps the current folder off sys.path, as the installed mlverify command does
    folder = tmp_path / "contest"
    _write(folder / "cwd_e2e_plugin.py", "from pathlib import Path\nPath('imported').touch()\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    args = ["eval", "measure", "--run", "nope", "--plugin", "cwd_e2e_plugin"]
    done = subprocess.run(
        [sys.executable, "-P", "-m", "mlverify", *args],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    verdict = [line for line in done.stdout.splitlines() if line.startswith("VERDICT ")]
    assert verdict, done.stdout + done.stderr
    assert "cannot import plugin" not in verdict[-1]
    assert "not_found: run not found" in verdict[-1]  # got past the plugin to the run
    assert (folder / "imported").is_file()


def test_a_top_package_taken_elsewhere_is_named_in_the_error(folder, tmp_path_factory, monkeypatch):
    # python -m mlverify puts the current folder first and would find it; the second look comes
    # last, so a top package that already comes from somewhere else wins and the error says where
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    _write(elsewhere / "cwd_taken" / "__init__.py", "")
    monkeypatch.syspath_prepend(str(elsewhere))
    _write(folder / "cwd_taken" / "__init__.py", "")
    _write(folder / "cwd_taken" / "metrics.py")
    with pytest.raises(MLverifyError, match="also looked in the current folder") as raised:
        load_plugins(["cwd_taken.metrics"])
    assert "'cwd_taken' already comes from" in str(raised.value)
    assert str(elsewhere / "cwd_taken") in str(raised.value)


@pytest.mark.parametrize("name", ["cwd_nsx.metrics", "sys.metrics"])
def test_a_namespace_or_builtin_top_package_is_not_called_taken(
    folder, tmp_path_factory, monkeypatch, name
):
    # a namespace package takes in the folder's part once the folder is on sys.path, and a
    # builtin has no file: neither is what kept the folder's copy from being read
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    _write(elsewhere / "cwd_nsx" / "first.py")
    monkeypatch.syspath_prepend(str(elsewhere))
    _write(folder / "cwd_nsx" / "local.py")
    with pytest.raises(MLverifyError, match="also looked in the current folder") as raised:
        load_plugins([name])
    assert "already comes from" not in str(raised.value)


def test_an_entry_on_sys_path_that_is_not_a_folder_name_is_skipped(folder, monkeypatch):
    _write(folder / "cwd_plugin_a.py")
    monkeypatch.setattr(sys, "path", [*sys.path, b"not-a-str"])
    assert load_plugins(["cwd_plugin_a"]) == ["cwd_plugin_a"]


def test_a_plugin_python_sees_is_not_retried_when_its_dependency_is_missing(
    folder, tmp_path_factory, monkeypatch
):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    _write(elsewhere / "elsewhere_plugin_dep.py", "import not_a_real_dependency_xyz\n")
    monkeypatch.syspath_prepend(str(elsewhere))
    before = list(sys.path)
    with pytest.raises(MLverifyError, match="not_a_real_dependency_xyz") as raised:
        load_plugins(["elsewhere_plugin_dep"])
    assert "current folder" not in str(raised.value)
    assert sys.path == before
