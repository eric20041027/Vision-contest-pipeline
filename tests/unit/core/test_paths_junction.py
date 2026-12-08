"""Junctions are recognised on every supported Python, not only where DirEntry has is_junction."""

from __future__ import annotations

import os
import shutil
import sys

import pytest

from mlverify.core import paths

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the off-Windows answer")


def _junction(link, target):
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def _layout(tmp_path):
    (tmp_path / "target").mkdir()
    _junction(tmp_path / "jn", tmp_path / "target")
    (tmp_path / "plain").mkdir()


@windows_only
def test_is_junction_sees_a_junction_and_not_a_plain_directory(tmp_path):
    _layout(tmp_path)
    seen = {e.name: paths.is_junction(e) for e in os.scandir(tmp_path)}
    assert seen == {"target": False, "jn": True, "plain": False}


@windows_only
def test_the_fallback_route_gives_the_same_answers(tmp_path, monkeypatch):
    _layout(tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8", newline="\n")
    monkeypatch.setattr(paths, "_ENTRY_HAS_IS_JUNCTION", False)
    seen = {e.name: paths.is_junction(e) for e in os.scandir(tmp_path)}
    assert seen == {"target": False, "jn": True, "plain": False, "f.txt": False}


@windows_only
def test_the_fallback_route_sees_a_junction_back_to_an_ancestor(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    _junction(tmp_path / "a" / "loop", tmp_path)
    monkeypatch.setattr(paths, "_ENTRY_HAS_IS_JUNCTION", False)
    entries = {e.name: e for e in os.scandir(tmp_path / "a")}
    assert paths.is_junction(entries["loop"]) is True


@windows_only
def test_the_fallback_route_answers_for_an_entry_removed_after_the_listing(tmp_path, monkeypatch):
    (tmp_path / "gone").mkdir()
    entries = list(os.scandir(tmp_path))
    shutil.rmtree(tmp_path / "gone")
    monkeypatch.setattr(paths, "_ENTRY_HAS_IS_JUNCTION", False)
    assert paths.is_junction(entries[0]) is False


@posix_only
def test_the_fallback_route_is_false_off_windows(tmp_path, monkeypatch):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.txt").write_text("x", encoding="utf-8", newline="\n")
    monkeypatch.setattr(paths, "_ENTRY_HAS_IS_JUNCTION", False)
    assert {e.name: paths.is_junction(e) for e in os.scandir(tmp_path)} == {
        "d": False,
        "f.txt": False,
    }
