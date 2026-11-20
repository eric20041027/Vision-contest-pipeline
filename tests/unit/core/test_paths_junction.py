"""Junctions are recognised on every supported Python, not only where DirEntry has is_junction."""

from __future__ import annotations

import os
import sys

import pytest

from vcp.core import paths

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")


def _junction(tmp_path):
    import _winapi

    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "jn"
    _winapi.CreateJunction(str(target), str(link))
    return link


@windows_only
def test_reparse_tag_route_sees_a_junction(tmp_path):
    assert paths.junction_by_reparse_tag(_junction(tmp_path)) is True


def test_reparse_tag_route_is_false_for_a_plain_directory_and_a_file(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.txt").write_text("x", encoding="utf-8", newline="\n")
    assert paths.junction_by_reparse_tag(tmp_path / "d") is False
    assert paths.junction_by_reparse_tag(tmp_path / "f.txt") is False


def test_a_path_that_is_gone_is_not_a_junction(tmp_path):
    assert paths.junction_by_reparse_tag(tmp_path / "missing") is False


@windows_only
def test_an_unreadable_entry_counts_as_a_link(tmp_path, monkeypatch):
    (tmp_path / "d").mkdir()

    def _deny(path, *a, **k):
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(paths.os, "lstat", _deny)
    assert paths.junction_by_reparse_tag(tmp_path / "d") is True


@windows_only
def test_is_junction_agrees_with_the_reparse_tag_route(tmp_path):
    _junction(tmp_path)
    (tmp_path / "plain").mkdir()
    seen = {e.name: paths.is_junction(e) for e in os.scandir(tmp_path)}
    assert seen == {"target": False, "jn": True, "plain": False}
    for e in os.scandir(tmp_path):
        assert paths.is_junction(e) == paths.junction_by_reparse_tag(e.path)
