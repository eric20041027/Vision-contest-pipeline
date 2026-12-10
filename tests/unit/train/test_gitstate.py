import hashlib

import pytest

from helpers import git, git_repo
from mlverify.core.errors import ValidationFailed
from mlverify.train import gitstate
from mlverify.train.gitstate import (
    changed_since,
    parse_porcelain,
    probe,
    record,
    require_clean,
    warning,
)
from mlverify.train.schema import GitInfo

pytestmark = pytest.mark.usefixtures("isolated_git")

EMPTY_SHA = hashlib.sha256(b"").hexdigest()


def test_an_older_env_json_still_parses():
    old = GitInfo.model_validate({"commit": "a" * 40, "dirty": True})
    assert old.modified == 0 and old.modified_paths == [] and old.patch is None


def test_parse_porcelain_splits_tracked_from_untracked():
    raw = b" M a.py\0M  b.py\0D  gone.py\0R  new.py\0old.py\0?? out/\0?? note with space.txt\0"
    assert parse_porcelain(raw) == (
        ["a.py", "b.py", "gone.py", "new.py"],
        ["out/", "note with space.txt"],
    )
    assert parse_porcelain(b"") == ([], [])


def test_a_clean_repository(tmp_path):
    repo = git_repo(tmp_path / "repo")
    info = record(repo)
    assert info is not None and len(info.commit) == 40 and info.dirty is False
    assert (info.modified, info.untracked) == (0, 0)
    assert info.modified_paths == [] and info.untracked_paths == []
    assert info.status_sha256 == EMPTY_SHA
    assert info.diff_sha256 is None and info.patch_bytes is None and info.patch is None
    assert warning(info) is None
    require_clean(repo)


def test_untracked_files_are_listed_but_do_not_count(tmp_path):
    repo = git_repo(tmp_path / "repo")
    (repo / "outputs").mkdir()
    (repo / "outputs" / "a.log").write_bytes(b"a")
    (repo / "outputs" / "b.log").write_bytes(b"b")
    info = record(repo)
    assert info.dirty is True and info.modified == 0 and info.untracked == 1
    assert info.untracked_paths == ["outputs/"] and info.diff_sha256 is None
    assert warning(info) is None
    require_clean(repo)


def test_tracked_changes_are_recorded_with_a_patch_that_applies(tmp_path):
    repo = git_repo(
        tmp_path / "repo",
        {
            "train.py": b"print('v1')\n",
            "old.py": b"x = 1\n",
            "gone.py": b"y = 2\n",
            "données.py": b"z = 3\n",
        },
    )
    (repo / "train.py").write_bytes(b"print('v2')\n")
    (repo / "données.py").write_bytes(b"z = 4\n")
    git(repo, "mv", "old.py", "new name.py")
    git(repo, "rm", "-q", "gone.py")
    patch = tmp_path / "git.1.patch"
    info = record(repo, (patch, "train/git.1.patch"))
    assert info.modified == 4 and info.untracked == 0 and info.dirty is True
    assert sorted(info.modified_paths) == sorted(
        ["train.py", "données.py", "new name.py", "gone.py"]
    )
    assert info.patch == "train/git.1.patch" and patch.is_file()
    assert info.diff_sha256 == hashlib.sha256(patch.read_bytes()).hexdigest()
    assert info.patch_bytes == patch.stat().st_size
    assert warning(info) == "modified=4 tracked path(s); patch train/git.1.patch"
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(clone))
    git(clone, "apply", "--check", str(patch))
    with pytest.raises(ValidationFailed, match="dirty_tree: 4 tracked path") as caught:
        require_clean(repo)
    assert caught.value.fields == {"modified": 4, "commit": info.commit[:12]}


def test_limits_truncate_the_lists_and_drop_a_large_patch(tmp_path, monkeypatch):
    repo = git_repo(tmp_path / "repo", {f"f{i}.py": b"a\n" for i in range(3)})
    for i in range(3):
        (repo / f"f{i}.py").write_bytes(b"b\n")
        (repo / f"u{i}.txt").write_bytes(b"u")
    monkeypatch.setattr(gitstate, "PATH_LIMIT", 2)
    monkeypatch.setattr(gitstate, "PATCH_LIMIT", 10)
    patch = tmp_path / "git.1.patch"
    info = record(repo, (patch, "train/git.1.patch"))
    assert (info.modified, info.untracked) == (3, 3)
    assert len(info.modified_paths) == 2 and len(info.untracked_paths) == 2
    assert info.patch is None and not patch.exists()
    assert not patch.with_name(patch.name + ".tmp").exists()
    assert info.patch_bytes > 10 and info.diff_sha256 is not None
    assert warning(info) == (
        f"modified=3 tracked path(s); patch too large ({info.patch_bytes} bytes), sha256 only"
    )


def test_outside_a_repository_or_without_git(tmp_path, monkeypatch):
    assert probe(tmp_path) is None and record(tmp_path) is None
    with pytest.raises(ValidationFailed, match="not_found: git repository") as caught:
        require_clean(tmp_path)
    assert "(fatal: not a git repository" in str(caught.value)  # M1: git's own first line
    assert caught.value.fields == {"commit": "none"}
    repo = git_repo(tmp_path / "repo")
    monkeypatch.setattr(gitstate, "resolve_program", lambda name, *a, **k: None)
    assert record(repo) is None
    with pytest.raises(ValidationFailed, match="not_found: git repository") as caught:
        require_clean(repo)
    assert str(caught.value).endswith("(git not found on PATH)")


def test_changed_since_looks_at_head_and_the_tracked_diff_only(tmp_path):
    repo = git_repo(tmp_path / "repo")
    start = record(repo)
    (repo / "out.log").write_bytes(b"an output the run wrote")
    assert changed_since(repo, start).changed == ()
    (repo / "train.py").write_bytes(b"print('edited mid-run')\n")
    delta = changed_since(repo, start)
    assert delta.changed == ("diff",) and delta.commit == start.commit and delta.diff_sha256
    git(repo, "commit", "-q", "--no-verify", "-am", "mid-run commit")
    delta = changed_since(repo, start)
    assert delta.changed == ("commit",) and delta.diff_sha256 is None


def test_changed_since_without_git(tmp_path, monkeypatch):
    repo = git_repo(tmp_path / "repo")
    start = record(repo)
    monkeypatch.setattr(gitstate, "resolve_program", lambda name, *a, **k: None)
    assert changed_since(repo, start).changed == ("unavailable",)


def test_a_patch_applies_whatever_the_users_diff_prefix_settings(tmp_path):
    """spec 2026-09-27 §3.2 (fix round 1): a repo-local ``diff.noprefix`` or
    ``diff.mnemonicPrefix`` must not break the plain ``git apply`` the run-restore promise
    (spec §3.3) depends on."""
    for i, setting in enumerate(("diff.noprefix", "diff.mnemonicPrefix")):
        repo = git_repo(tmp_path / f"repo{i}")
        git(repo, "config", setting, "true")
        (repo / "train.py").write_bytes(b"print('v2')\n")
        patch = tmp_path / f"git{i}.patch"
        info = record(repo, (patch, "train/git.1.patch"))
        assert info.patch == "train/git.1.patch" and patch.is_file()
        clone = tmp_path / f"clone{i}"
        git(tmp_path, "clone", "-q", str(repo), str(clone))
        git(clone, "apply", "--check", str(patch))


def test_diff_sha256_is_the_same_whatever_the_users_quotepath_setting(tmp_path):
    """spec 2026-09-27 §3.2 (fix round 1): ``core.quotepath`` must not change what gets hashed,
    so two machines with different settings agree on the same non-ASCII change."""
    shas = []
    for i, value in enumerate(("true", "false")):
        repo = git_repo(tmp_path / f"repo{i}", {"données.py": b"z = 3\n"})
        git(repo, "config", "core.quotepath", value)
        (repo / "données.py").write_bytes(b"z = 4\n")
        shas.append(record(repo).diff_sha256)
    assert shas[0] is not None and shas[0] == shas[1]


def test_a_repository_with_no_commits_yet(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    assert probe(repo) is None and record(repo) is None
    with pytest.raises(ValidationFailed, match="not_found: git repository"):
        require_clean(repo)


def _with_submodule(tmp_path):
    """A repository whose second commit adds a submodule at ``vendor`` (a local repository)."""
    lib = git_repo(tmp_path / "lib", {"lib.py": b"X = 1\n"})
    repo = git_repo(tmp_path / "repo")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor")
    git(repo, "commit", "-q", "--no-verify", "-m", "add submodule")
    return repo


def test_files_written_inside_a_submodule_are_not_a_change(tmp_path):
    """I1: by default porcelain prints `` M vendor`` for an untracked file inside the submodule
    while ``git diff HEAD`` is empty -- a false dirty_tree:, modified= and git_changed=diff."""
    repo = _with_submodule(tmp_path)
    start = record(repo)
    (repo / "vendor" / "runs").mkdir()
    (repo / "vendor" / "runs" / "x").write_bytes(b"an output the run wrote")
    assert record(repo).modified == 0
    require_clean(repo)
    assert changed_since(repo, start).changed == ()
    (repo / "vendor" / "lib.py").write_bytes(b"X = 99\n")  # tracked content still counts
    assert record(repo).modified_paths == ["vendor"]


def test_a_submodule_pointer_change_applies_whatever_the_users_diff_submodule(tmp_path):
    """I2: ``diff.submodule=log`` must not turn the patch into a ``Submodule vendor a..b:``
    summary that ``git apply`` rejects (exit 128, no valid patches)."""
    repo = _with_submodule(tmp_path)
    git(repo, "config", "diff.submodule", "log")
    (repo / "vendor" / "lib.py").write_bytes(b"X = 2\n")
    git(repo / "vendor", "commit", "-q", "--no-verify", "-am", "bump")
    patch = tmp_path / "git.1.patch"
    info = record(repo, (patch, "train/git.1.patch"))
    assert info.modified_paths == ["vendor"] and info.patch == "train/git.1.patch"
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(clone))  # the submodule is not initialised
    git(clone, "apply", "--check", str(patch))


def test_an_inherited_git_dir_cannot_point_the_probes_at_another_repository(tmp_path, monkeypatch):
    """I3: ``GIT_DIR`` left by a git hook, ``git submodule foreach`` or a shell must not make
    mlverify record another repository, or copy that repository's content into the patch."""
    repo = git_repo(tmp_path / "repo")
    other = git_repo(tmp_path / "other", {"secret.cfg": b"token=old\n"})
    (other / "secret.cfg").write_bytes(b"token=new\n")
    (repo / "train.py").write_bytes(b"print('v2')\n")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    head = git(repo, "rev-parse", "HEAD").strip()  # helpers.git drops GIT_DIR as well
    assert probe(repo).commit == head
    patch = tmp_path / "git.1.patch"
    info = record(repo, (patch, "train/git.1.patch"))
    assert info.commit == head and info.modified_paths == ["train.py"]
    data = patch.read_bytes()
    assert b"print('v2')" in data and b"secret" not in data and b"token" not in data


def test_a_top_level_file_named_head_does_not_make_the_diff_ambiguous(tmp_path):
    """I4: without the closing ``--`` a top-level path named HEAD makes ``git diff HEAD`` exit
    128 (both revision and filename) and a dirty run records no git at all."""
    repo = git_repo(tmp_path / "repo", {"train.py": b"print('v1')\n", "HEAD": b"not a ref\n"})
    (repo / "train.py").write_bytes(b"print('v2')\n")
    patch = tmp_path / "git.1.patch"
    info = record(repo, (patch, "train/git.1.patch"))
    assert info is not None and info.modified == 1 and info.patch == "train/git.1.patch"
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(clone))
    git(clone, "apply", "--check", str(patch))


def test_a_failed_patch_write_leaves_no_tmp_behind(tmp_path, monkeypatch):
    """M6: the error still propagates (the attempt ABORTs), but no ``.tmp`` is left."""
    repo = git_repo(tmp_path / "repo")
    (repo / "train.py").write_bytes(b"print('v2')\n")
    patch = tmp_path / "git.1.patch"

    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(gitstate.os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        record(repo, (patch, "train/git.1.patch"))
    assert not patch.exists() and not patch.with_name(patch.name + ".tmp").exists()


def test_config_given_through_the_environment_still_applies(tmp_path, monkeypatch):
    """Config passed through the environment (``GIT_CONFIG_COUNT`` pairs, the way containers and
    CI mark a mounted checkout as a safe.directory) reaches mlverify's git calls, as it reaches git
    itself when git switches to another repository: only the variables that pick the repository
    are dropped."""
    repo = git_repo(tmp_path / "repo")
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    assert probe(repo) is None  # git refuses a repository it believes someone else owns
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "*")
    assert probe(repo) is not None and record(repo) is not None


def test_a_staged_edit_reverted_in_the_worktree_is_not_a_diff(tmp_path):
    """spec §4.3: the index differs from HEAD (``MM``) while the worktree matches it, so
    ``git diff HEAD`` is empty -- which counts as no diff, not as a change from a clean start."""
    repo = git_repo(tmp_path / "repo")
    start = record(repo)
    (repo / "train.py").write_bytes(b"print('staged')\n")
    git(repo, "add", "train.py")
    (repo / "train.py").write_bytes(b"print('v1')\n")
    assert record(repo).modified == 1  # the index still differs from HEAD
    assert changed_since(repo, start).changed == ()
