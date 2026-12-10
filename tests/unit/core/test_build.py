"""Build identity: the ``mlverify_version`` every artifact records must resolve to code, not to a
label. Run from a checkout it carries the commit (and a dirty marker); installed without git it
is the bare version, which then names a tagged release or nothing."""

import subprocess
from pathlib import Path

import pytest

import mlverify
from mlverify.core import build as buildmod
from mlverify.core.build import (
    RELEASE_VERSION,
    BuildInfo,
    build_info,
    build_string,
    git_head,
    parse_build_string,
    probe_build,
    release_key,
)

SHA = "0123456789abcdef" * 2 + "01234567"


def _git(cwd: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A throwaway repository whose tracked ``src/mlverify`` stands in for the real package."""
    pkg = tmp_path / "src" / "mlverify"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('__version__ = "9.9.9"\n', encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "src/mlverify/__init__.py")
    _git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path, pkg


def test_version_is_semver() -> None:
    assert RELEASE_VERSION.match(mlverify.__version__), mlverify.__version__


def test_only_build_strings_accept_a_trailing_newline() -> None:
    assert RELEASE_VERSION.match("1.0.0rc1\n") is None
    assert RELEASE_VERSION.match("1.0.0rc1")
    assert parse_build_string("1.0.0rc1\n") == BuildInfo("1.0.0rc1", None, None)


def test_probe_from_a_clean_tracked_checkout(repo):
    root, pkg = repo
    info = probe_build(pkg)
    assert info.version == mlverify.__version__  # the running package's version, not the stand-in's
    assert info.commit == _git(root, "rev-parse", "HEAD") and len(info.commit) == 40
    assert info.dirty is False
    assert build_string(info) == f"{mlverify.__version__}+g{info.commit}"


def test_probe_reports_a_dirty_tree(repo):
    root, pkg = repo
    (root / "notes.txt").write_text("wip\n", encoding="utf-8")  # anywhere in the repo counts
    info = probe_build(pkg)
    assert info.dirty is True and build_string(info).endswith(f"+g{info.commit}.dirty")


def test_probe_of_an_untracked_directory_is_the_bare_version(tmp_path, monkeypatch):
    pkg = tmp_path / "mlverify"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    assert probe_build(pkg) == BuildInfo(mlverify.__version__, None, None)
    assert build_string(probe_build(pkg)) == mlverify.__version__
    monkeypatch.setattr(buildmod, "resolve_program", lambda *a, **k: None)  # and without git at all
    assert probe_build(pkg) == BuildInfo(mlverify.__version__, None, None)


def test_a_copy_installed_inside_someone_elses_repo_is_not_claimed(repo):
    """A wheel unpacked into a venv that lives inside a git repository must not borrow that
    repository's commit: only a directory git TRACKS is a checkout of mlverify."""
    root, _ = repo
    venv_pkg = root / ".venv" / "site-packages" / "mlverify"
    venv_pkg.mkdir(parents=True)
    (venv_pkg / "__init__.py").write_text("", encoding="utf-8")
    assert probe_build(venv_pkg) == BuildInfo(mlverify.__version__, None, None)


def test_mlverify_version_ignores_a_git_dir_pointing_elsewhere(repo, tmp_path, monkeypatch):
    """A ``GIT_DIR`` left by a git hook or a shell must not make ``mlverify_version`` name another
    repository's commit: the build is read from mlverify's own repository."""
    root, pkg = repo
    other = tmp_path / "other"
    other.mkdir()
    (other / "__init__.py").write_text("", encoding="utf-8")  # tracked there too, at its top
    _git(other, "init", "-q")
    _git(other, "add", "__init__.py")
    _git(other, "commit", "-q", "-m", "elsewhere")
    own_head, other_head = _git(root, "rev-parse", "HEAD"), _git(other, "rev-parse", "HEAD")
    assert own_head != other_head  # both read before the variable is set
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert probe_build(pkg).commit == own_head


def test_git_head_names_the_enclosing_repository(repo, monkeypatch):
    root, _ = repo
    head = git_head(root / "src")
    assert head == (_git(root, "rev-parse", "HEAD"), False)
    (root / "x").write_text("", encoding="utf-8")
    assert git_head(root / "src") == (head[0], True)
    monkeypatch.setattr(buildmod, "resolve_program", lambda *a, **k: None)
    assert git_head(root) is None


def test_build_info_is_probed_once_and_describes_this_checkout():
    info = build_info()
    assert info is build_info() and info.version == mlverify.__version__
    if info.commit is not None:  # the test suite runs from a checkout; a wheel would give None
        assert len(info.commit) == 40 and isinstance(info.dirty, bool)
    assert build_string() == build_string(info)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("0.2.0", BuildInfo("0.2.0", None, None)),
        (f"0.2.0+g{SHA}", BuildInfo("0.2.0", SHA, False)),
        (f"0.2.0+g{SHA}.dirty", BuildInfo("0.2.0", SHA, True)),
        ("1.0.0rc1", BuildInfo("1.0.0rc1", None, None)),
        (f"1.0.0rc2+g{'a' * 40}", BuildInfo("1.0.0rc2", "a" * 40, False)),
        (f"1.0.0rc12+g{'b' * 40}.dirty", BuildInfo("1.0.0rc12", "b" * 40, True)),
    ],
)
def test_build_string_round_trips(text: str, expected: BuildInfo) -> None:
    assert parse_build_string(text) == expected and build_string(expected) == text


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "0.2",
        "0.2.0+banana",
        f"0.2.0+g{SHA[:7]}",
        f"0.2.0-g{SHA}",
        "1.0.0a1",
        "1.0.0b1",
        "1.0.0.dev1",
        "1.0.0.post1",
        "1.0.0rc",
        "1.0.0rc0",
        "1.0.0rc01",
        "1.0.0-rc1",
        "1.0.0.rc1",
        "1.0.0RC1",
        "1.0.0rc1.dirty",
        f"1.0.0+g{'a' * 40}rc1",
    ],
)
def test_parse_rejects_anything_that_is_not_a_build_string(bad: str) -> None:
    with pytest.raises(ValueError, match="build string"):
        parse_build_string(bad)


def test_release_key_orders_candidates_before_their_release() -> None:
    versions = ["1.0.0", "1.0.0rc2", "0.18.0", "1.0.0rc1", "1.0.0rc10", "1.0.1rc1", "0.9.9"]
    assert sorted(versions, key=release_key) == [
        "0.9.9",
        "0.18.0",
        "1.0.0rc1",
        "1.0.0rc2",
        "1.0.0rc10",
        "1.0.0",
        "1.0.1rc1",
    ]


@pytest.mark.parametrize("bad", ["1.0.0rc0", "1.0.0a1", f"1.0.0+g{'a' * 40}", "", "1.0"])
def test_release_key_takes_a_version_not_a_build_string(bad: str) -> None:
    with pytest.raises(ValueError):
        release_key(bad)


@pytest.mark.parametrize(
    "version", ["0.18.0", "1.0.0rc1", "1.0.0rc2", "1.0.0rc10", "1.0.0", "2.3.4rc7"]
)
def test_every_accepted_version_is_already_pep_440_canonical(version: str) -> None:
    """hatchling writes the normalized form into the installed metadata; a version PEP 440 would
    rewrite could never equal ``__version__`` there."""
    from packaging.version import Version

    assert str(Version(version)) == version


def test_release_key_agrees_with_pep_440_ordering() -> None:
    from packaging.version import Version

    versions = ["1.0.0", "1.0.0rc2", "0.18.0", "1.0.0rc1", "1.0.0rc10", "1.0.1rc1"]
    assert sorted(versions, key=release_key) == sorted(versions, key=Version)
