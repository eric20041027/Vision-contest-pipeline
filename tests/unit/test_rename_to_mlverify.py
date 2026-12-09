"""The engine of ``scripts/rename_to_mlverify.py``, on small throwaway repositories.

The rename script never rewrites this file or itself: both spell the old project name on purpose.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "rename_to_mlverify", ROOT / "scripts" / "rename_to_mlverify.py"
)
assert SPEC is not None and SPEC.loader is not None
script = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = script
SPEC.loader.exec_module(script)

Patch, Rules, rename = script.Patch, script.Rules, script.rename

MINI = Rules(
    substitutions=((rb"Vcp", b"MLverify"), (rb"VCP_", b"MLVERIFY_"), (rb"vcp", b"mlverify")),
    masks=(rb"VCP-\d+", rb"vcp-code/1"),
    untouched=("docs/history/",),
    frozen=("src/vcp/legacy.py",),
    head_only={"CHANGELOG.md": rb"(?m)^## \["},
    mirrors=((".claude/skills", ".agents/skills"),),
)


def _git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )


def _repo(root: Path, files: dict[str, bytes], untracked: dict[str, bytes] | None = None) -> Path:
    """A git repository at ``root`` with ``files`` committed and ``untracked`` only on disk."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    for rel, data in {".gitignore": b"__pycache__/\n", **files}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "start")
    for rel, data in (untracked or {}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def _tree(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` outside ``.git``, by posix path."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def test_paths_and_contents_are_renamed(tmp_path):
    root = _repo(tmp_path, {"src/vcp/a.py": b"from vcp.x import VcpError  # VCP_DATA_ROOT\n"})

    report = rename(root, MINI)

    tree = _tree(root)
    assert (
        tree["src/mlverify/a.py"] == b"from mlverify.x import MLverifyError  # MLVERIFY_DATA_ROOT\n"
    )
    assert "src/vcp/a.py" not in tree and not (root / "src" / "vcp").exists()
    assert report.changed == 1 and report.leftovers == [] and report.errors == []


def test_a_second_run_changes_nothing(tmp_path):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n", "README.md": b"run `vcp next`\n"})
    rename(root, MINI)
    first = _tree(root)

    report = rename(root, MINI)

    assert report.changed == 0 and report.errors == [] and report.leftovers == []
    assert _tree(root) == first


def test_a_second_run_after_the_commit_changes_nothing(tmp_path):
    """Once the rename is committed the index holds the new paths: still nothing to do."""
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n", "src/vcp/legacy.py": b"vcp\n"})
    rename(root, MINI)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "renamed")
    first = _tree(root)

    report = rename(root, MINI)

    assert report.changed == 0 and report.errors == [] and report.leftovers == []
    assert _tree(root) == first


def test_check_mode_writes_nothing_and_reports_pending_work(tmp_path):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})
    before = _tree(root)

    pending = rename(root, MINI, check=True)

    assert pending.changed == 1 and _tree(root) == before
    rename(root, MINI)
    assert rename(root, MINI, check=True).changed == 0


def test_substitution_keeps_crlf_and_non_utf8_bytes(tmp_path):
    root = _repo(tmp_path, {"a.txt": b"vcp\r\n\xff\xfevcp\r\n"})

    rename(root, MINI)

    assert (root / "a.txt").read_bytes() == b"mlverify\r\n\xff\xfemlverify\r\n"


def test_binary_files_are_not_rewritten(tmp_path):
    data = b"\x89PNG\x00vcp\x00"
    root = _repo(tmp_path, {"logo.png": data})

    report = rename(root, MINI)

    assert (root / "logo.png").read_bytes() == data
    assert report.changed == 0 and report.leftovers == []


def test_untouched_prefixes_are_neither_moved_nor_rewritten(tmp_path):
    root = _repo(tmp_path, {"docs/history/vcp-notes.md": b"we ran `vcp eval judge`\n"})

    report = rename(root, MINI)

    assert _tree(root)["docs/history/vcp-notes.md"] == b"we ran `vcp eval judge`\n"
    assert report.changed == 0 and report.leftovers == []


def test_frozen_files_move_but_keep_their_bytes(tmp_path):
    root = _repo(tmp_path, {"src/vcp/legacy.py": b'OLD = "vcp"\n', "src/vcp/a.py": b"import vcp\n"})

    report = rename(root, MINI)

    assert _tree(root)["src/mlverify/legacy.py"] == b'OLD = "vcp"\n'
    assert report.leftovers == [] and report.errors == []


def test_head_only_rewrites_up_to_the_marker(tmp_path):
    text = b"# Changelog\nvcp releases\n\n## [0.18.0]\n- `vcp next`\n"
    root = _repo(tmp_path, {"CHANGELOG.md": text})

    report = rename(root, MINI)

    assert (root / "CHANGELOG.md").read_bytes() == (
        b"# Changelog\nmlverify releases\n\n## [0.18.0]\n- `vcp next`\n"
    )
    assert report.leftovers == []


def test_masked_tokens_survive_next_to_substituted_ones(tmp_path):
    text = b"VCP-041 vcp vcp-code/1 docs/history/vcp-notes.md VCP_X\n"
    root = _repo(tmp_path, {"a.md": text, "docs/history/vcp-notes.md": b"x\n"})

    report = rename(root, MINI)

    assert (root / "a.md").read_bytes() == (
        b"VCP-041 mlverify vcp-code/1 docs/history/vcp-notes.md MLVERIFY_X\n"
    )
    assert report.leftovers == []


def test_a_patch_is_applied_once_and_allows_its_own_old_names(tmp_path):
    patch = Patch("src/mlverify/a.py", b"KEY = 1  # mlverify\n", b"KEY = 2  # was vcp\n")
    rules = dataclasses.replace(MINI, patches=(patch,))
    root = _repo(tmp_path, {"src/vcp/a.py": b"KEY = 1  # vcp\nimport vcp\n"})

    first = rename(root, rules)
    second = rename(root, rules)

    assert (root / "src/mlverify/a.py").read_bytes() == b"KEY = 2  # was vcp\nimport mlverify\n"
    assert first.leftovers == [] and first.errors == []
    assert second.changed == 0 and second.leftovers == [] and second.errors == []


def test_a_patch_whose_text_is_gone_fails_and_names_itself(tmp_path, capsys):
    patch = Patch("src/mlverify/a.py", b"KEY = 1\n", b"KEY = 2\n")
    rules = dataclasses.replace(MINI, patches=(patch,))
    root = _repo(tmp_path, {"src/vcp/a.py": b"KEY = 3\n"})

    report = rename(root, rules, check=True)
    code = script.main(["--root", str(root), "--no-tools"], rules=rules)

    assert len(report.errors) == 1
    assert "src/mlverify/a.py" in report.errors[0] and "KEY = 1" in report.errors[0]
    assert code == 1 and "KEY = 1" in capsys.readouterr().out


def test_a_patch_for_a_file_that_does_not_exist_is_an_error(tmp_path):
    rules = dataclasses.replace(MINI, patches=(Patch("nowhere.py", b"a", b"b"),))
    root = _repo(tmp_path, {"a.txt": b"x\n"})

    assert any("nowhere.py" in error for error in rename(root, rules).errors)


def test_an_unlisted_leftover_fails_with_its_position(tmp_path, capsys):
    rules = dataclasses.replace(MINI, substitutions=((rb"vcp", b"mlverify"),))
    root = _repo(tmp_path, {"a.txt": b"fine\nclass VcpError: ...\n"})

    report = rename(root, rules)
    code = script.main(["--root", str(root), "--no-tools"], rules=rules)

    assert report.leftovers == ["a.txt:2: class VcpError: ..."]
    assert code == 1 and "a.txt:2" in capsys.readouterr().out


def test_a_leftover_in_a_path_is_reported(tmp_path):
    rules = dataclasses.replace(MINI, substitutions=((rb"vcp", b"mlverify"),))
    root = _repo(tmp_path, {"docs/VCP_GUIDE.md": b"x\n"})

    assert rename(root, rules).leftovers == ["docs/VCP_GUIDE.md: path"]


def test_the_old_package_directory_is_gone_after_the_move(tmp_path):
    root = _repo(
        tmp_path,
        {"src/vcp/a.py": b"import vcp\n", "src/vcp/sub/b.py": b"x = 1\n"},
        untracked={
            "src/vcp/__pycache__/a.cpython-312.pyc": b"\x00",
            "src/vcp/sub/__pycache__/b.pyc": b"\x00",
        },
    )

    report = rename(root, MINI)

    assert not (root / "src" / "vcp").exists() and report.errors == []
    assert set(_tree(root)) >= {"src/mlverify/a.py", "src/mlverify/sub/b.py"}


def test_a_stray_file_in_the_old_directory_is_reported_and_kept(tmp_path):
    root = _repo(
        tmp_path, {"src/vcp/a.py": b"import vcp\n"}, untracked={"src/vcp/scratch.txt": b"mine\n"}
    )

    report = rename(root, MINI)

    assert (root / "src/vcp/scratch.txt").read_bytes() == b"mine\n"
    assert len(report.errors) == 1 and "src/vcp/scratch.txt" in report.errors[0]


def test_a_run_interrupted_after_the_moves_converges(tmp_path):
    files = {"src/vcp/a.py": b"import vcp\n", "src/vcp/legacy.py": b"vcp\n", "b.md": b"`vcp`\n"}
    whole = _repo(tmp_path / "whole", files)
    rename(whole, MINI)
    part = _repo(tmp_path / "part", files)
    (part / "src" / "vcp").rename(part / "src" / "mlverify")  # moved, nothing rewritten yet

    report = rename(part, MINI)

    assert _tree(part) == _tree(whole)
    assert report.errors == [] and report.leftovers == []


def test_untracked_files_are_left_alone(tmp_path):
    root = _repo(tmp_path, {"a.md": b"vcp\n"}, untracked={"notes-vcp.txt": b"my vcp notes\n"})

    report = rename(root, MINI)

    assert (root / "notes-vcp.txt").read_bytes() == b"my vcp notes\n"
    assert report.leftovers == []


def test_mirrors_are_copied_from_their_source(tmp_path):
    skill = b"use `vcp next`\n"
    root = _repo(
        tmp_path,
        {
            ".claude/skills/vcp-orientation/SKILL.md": skill,
            ".agents/skills/vcp-orientation/SKILL.md": skill,
            ".agents/skills/vcp-stale/SKILL.md": b"gone upstream\n",
        },
    )

    first = rename(root, MINI)
    second = rename(root, MINI)

    tree = _tree(root)
    renamed = b"use `mlverify next`\n"
    assert tree[".claude/skills/mlverify-orientation/SKILL.md"] == renamed
    assert tree[".agents/skills/mlverify-orientation/SKILL.md"] == renamed
    assert [path for path in tree if "vcp" in path] == []
    assert first.errors == [] and first.leftovers == [] and second.changed == 0


def test_a_file_mirror_is_a_copy_of_its_source(tmp_path):
    rules = dataclasses.replace(
        MINI,
        mirrors=(("CLAUDE.md", "AGENTS.md"),),
        patches=(Patch("CLAUDE.md", b"mlverify rules\n", b"MLverify rules\n"),),
    )
    root = _repo(tmp_path, {"CLAUDE.md": b"vcp rules\n", "AGENTS.md": b"vcp rules\n"})

    report = rename(root, rules)

    assert (
        (root / "AGENTS.md").read_bytes()
        == (root / "CLAUDE.md").read_bytes()
        == b"MLverify rules\n"
    )
    assert report.errors == [] and rename(root, rules).changed == 0


def test_main_reports_a_clean_tree_with_exit_0(tmp_path, capsys):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})

    assert script.main(["--root", str(root), "--no-tools"], rules=MINI) == 0
    assert script.main(["--root", str(root), "--check", "--no-tools"], rules=MINI) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_check_on_a_tree_not_yet_renamed_exits_1_and_writes_nothing(tmp_path):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})
    before = _tree(root)

    assert script.main(["--root", str(root), "--check"], rules=MINI) == 1
    assert _tree(root) == before


@pytest.mark.parametrize("field", ["substitutions", "masks"])
def test_the_rules_of_this_repository_compile(field):
    import re

    for entry in getattr(script.RULES, field):
        re.compile(entry[0] if isinstance(entry, tuple) else entry)


def test_a_patch_follows_the_line_endings_of_its_file(tmp_path):
    """A checkout with core.autocrlf has CRLF where the rules, like the index, have LF."""
    patch = Patch("a.md", b"# mlverify\nrules\n", b"# mlverify\nwas vcp\nrules\n")
    rules = dataclasses.replace(MINI, patches=(patch,))
    root = _repo(tmp_path, {"a.md": b"# vcp\r\nrules\r\nvcp\r\n"})

    first = rename(root, rules)
    second = rename(root, rules)

    assert (root / "a.md").read_bytes() == b"# mlverify\r\nwas vcp\r\nrules\r\nmlverify\r\n"
    assert first.errors == [] and first.leftovers == [] and second.changed == 0


def test_every_rule_of_this_repository_names_a_tracked_file():
    """Before the rename the paths are the old ones, after it the new ones: either is tracked."""
    rules = script.RULES
    tracked = set(script._tracked(ROOT))
    moved = {script.new_path(rel, rules) for rel in tracked}

    for name in (*rules.frozen, *rules.head_only):
        assert name in tracked or script.new_path(name, rules) in tracked, name
    for patch in rules.patches:
        assert patch.path in tracked | moved, patch.path
        assert patch.old != patch.new and patch.old not in patch.new.replace(patch.old, b"", 1)
    for prefix in rules.untouched:
        assert any(script._under(rel, prefix) for rel in tracked), prefix
    for source, copy in rules.mirrors:
        assert (ROOT / source).exists() and (ROOT / copy).exists(), (source, copy)


def test_a_renamed_checkout_holds_no_old_name_the_rules_do_not_explain():
    """Once the rename has run, the script finds nothing to do here and every old name left in
    the tracked files is one a rule names: an old name somebody writes afterwards fails this,
    whether a substitution would rewrite it (``changed``) or not (``leftovers``). Before the
    rename there is nothing to hold."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    if not (ROOT / "src" / "mlverify" / "__init__.py").is_file():
        pytest.skip("this checkout is not renamed yet")

    report = rename(ROOT, script.RULES, check=True)

    assert report.changed == 0, report.paths[:10]
    assert report.errors == [] and report.leftovers == []


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("readme", ["README.md", "README.zh-TW.md"])
def test_the_readme_masks_hold_with_either_line_ending(readme, newline):
    """A Windows checkout with ``core.autocrlf`` (CI's Windows runners) has CRLF line endings:
    the masks for the READMEs' passages about the old name must hold there as well as on LF."""
    data = (ROOT / readme).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline)

    assert script.substitute(data, script.RULES) == data


def test_a_failed_tool_step_is_run_again_by_the_next_run(tmp_path):
    """The tools are not a consequence of "something changed": a run that failed in them left
    the tree renamed, and the next run must still regenerate the lock file and format."""
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})
    calls = []

    def failing(root_, files, check):
        calls.append(check)
        return ["`uv lock` failed"]

    def fine(root_, files, check):
        calls.append(check)
        return []

    assert script.main(["--root", str(root)], rules=MINI, tools=failing) == 1
    assert script.main(["--root", str(root)], rules=MINI, tools=fine) == 0
    assert script.main(["--root", str(root), "--check"], rules=MINI, tools=failing) == 1
    assert script.main(["--root", str(root), "--check"], rules=MINI, tools=fine) == 0
    assert calls == [False, False, True, True]


def test_check_does_not_ask_the_tools_about_a_tree_not_yet_renamed(tmp_path):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})
    calls = []

    code = script.main(
        ["--root", str(root), "--check"],
        rules=MINI,
        tools=lambda root_, files, check: calls.append(check) or [],
    )

    assert code == 1 and calls == []


def test_the_tools_are_given_the_tracked_python_files_the_rules_cover(tmp_path):
    root = _repo(
        tmp_path,
        {"src/vcp/a.py": b"import vcp\n", "docs/history/old.py": b"x = 1\n", "b.md": b"vcp\n"},
        untracked={"notes.py": b"import vcp\n"},
    )
    seen = []

    script.main(
        ["--root", str(root)],
        rules=MINI,
        tools=lambda root_, files, check: seen.append(list(files)) or [],
    )

    assert seen == [["src/mlverify/a.py"]]
    assert (root / "notes.py").read_bytes() == b"import vcp\n"


@pytest.mark.parametrize("tracked", [True, False])
def test_a_target_that_already_exists_is_an_error_and_is_kept(tmp_path, tracked):
    there = {"src/mlverify/a.py": b"KEEP ME\n"}
    root = _repo(
        tmp_path,
        {"src/vcp/a.py": b"import vcp\n", **(there if tracked else {})},
        untracked={} if tracked else there,
    )

    report = rename(root, MINI)

    assert (root / "src/mlverify/a.py").read_bytes() == b"KEEP ME\n"
    assert (root / "src/vcp/a.py").read_bytes() == b"import vcp\n"
    assert any("src/mlverify/a.py" in error and "exists" in error for error in report.errors)
    assert script.main(["--root", str(root), "--check", "--no-tools"], rules=MINI) == 1


def test_a_run_interrupted_between_the_write_and_the_removal_converges(tmp_path):
    """The new file is there with what the run would write, the old one not yet removed."""
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n"})
    (root / "src" / "mlverify").mkdir()
    (root / "src" / "mlverify" / "a.py").write_bytes(b"import mlverify\n")

    report = rename(root, MINI)

    assert report.errors == [] and report.leftovers == []
    assert _tree(root)["src/mlverify/a.py"] == b"import mlverify\n"
    assert not (root / "src" / "vcp").exists()


def test_a_cache_that_cannot_be_removed_is_an_error(tmp_path, monkeypatch):
    """The old package directory must be gone (an empty one still imports): when its cache
    cannot be deleted the run says so instead of ending clean."""
    root = _repo(
        tmp_path,
        {"src/vcp/a.py": b"import vcp\n"},
        untracked={"src/vcp/__pycache__/a.cpython-312.pyc": b"\x00"},
    )
    monkeypatch.setattr(script.shutil, "rmtree", lambda *args, **kwargs: None)

    report = rename(root, MINI)

    assert (root / "src" / "vcp").exists()
    assert any("src/vcp" in error and "could not" in error for error in report.errors)


def test_the_check_tools_write_nothing():
    """`uv run` locks and syncs before it runs anything: in check mode that would rewrite the
    very lock file the check is about, and rebuild the environment."""
    commands = script._tool_commands(["a.py"], check=True)

    assert commands[0] == ["uv", "lock", "--check"]
    assert ["uv", "sync"] not in commands and ["uv", "lock"] not in commands
    for command in commands[1:]:
        assert command[:3] == ["uv", "run", "--no-sync"], command
        assert "--fix" not in command
    assert any("--check" in command and "format" in command for command in commands)


def test_the_apply_tools_lock_sync_sort_and_format():
    commands = script._tool_commands(["a.py", "b.py"], check=False)

    assert commands[:2] == [["uv", "lock"], ["uv", "sync"]]
    assert commands[2][-2:] == ["a.py", "b.py"] and "--fix" in commands[2]
    assert commands[3][:4] == ["uv", "run", "ruff", "format"] and "--check" not in commands[3]


def test_the_report_survives_a_console_that_cannot_encode_a_rule(monkeypatch):
    """A mask may be written in any script; a console in another code page still gets the
    report, with what it cannot show escaped."""
    import io

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    report = script.Report(
        kept={"mask \u672c\u6a5f `C:/vcp-data`": 1}, leftovers=["a.md:1: \u820a vcp"]
    )

    script._print(report, check=True)
    sys.stdout.flush()

    said = raw.getvalue().decode("cp1252")
    assert "\\u672c\\u6a5f" in said and "\\u820a vcp" in said


def test_a_refused_move_is_not_reported_as_nothing_to_do(tmp_path, capsys):
    root = _repo(tmp_path, {"src/vcp/a.py": b"import vcp\n", "src/mlverify/a.py": b"KEEP ME\n"})

    assert script.main(["--root", str(root), "--check", "--no-tools"], rules=MINI) == 1

    said = capsys.readouterr().out
    assert "nothing to do" not in said and "already exists" in said
