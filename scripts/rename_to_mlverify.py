"""Rename the project from vcp to mlverify, in place. A second run changes nothing.

    python scripts/rename_to_mlverify.py            apply, then regenerate uv.lock, rebuild
                                                    the environment, sort imports and format
                                                    (`uv lock`, `uv sync`, ruff)
    python scripts/rename_to_mlverify.py --check    write nothing; exit 1 when a run would change
                                                    something, an old name is left unexplained,
                                                    or the lock file, the import order or the
                                                    format are not what the tools would leave
    --root DIR    the checkout to work on (default: the one this script is in)
    --no-tools    do not call uv or ruff

Run it with a Python outside the project's environment (`uv run --no-project python ...`): the
tool step rebuilds that environment.

Only files git tracks are touched (at the path they have now, or the one the rename gives them),
and the index is left alone: stage the result yourself. Bytes are rewritten as bytes, so line
endings and anything that is not UTF-8 stay as they are.

For each tracked file, in order:

1. a path under an ``untouched`` prefix is skipped: history and records keep the old name;
2. the path is rewritten by the substitutions and the file moves there;
3. the contents are rewritten by the same substitutions, except in a binary file, in a ``frozen``
   file (it moves, its bytes stay) and after the marker of a ``head_only`` file; text a ``mask``
   matches, and the name of any file under an untouched prefix, is never rewritten;
4. the ``patches`` for the file are applied: the few sentences and values a substitution cannot
   get right.

Then every ``mirror`` is replaced by a copy of its source, the directories the moves emptied are
removed (with the ``__pycache__`` they held), and every old name still in the tree must be one a
rule above explains; the ones that are not are listed and the exit code is 1.

Standard library only. The rules of this repository are ``RULES`` at the end of the file.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath

OLD_NAME = re.compile(rb"vcp", re.IGNORECASE)
_HELD = re.compile(rb"\x00(\d+)\x00")
_MIN_MASKED_STEM = 8
_SHOWN = 60
_BATCH = 80  # files per ruff call: a Windows command line has a length limit
_NAMED = 9  # how much of a failed command an error message spells out


@dataclass(frozen=True)
class Patch:
    """One exact replacement in one file, made after the substitutions: ``path`` is the file's
    path after the rename, ``old`` what the substitutions leave there, ``new`` what it must say.
    An old name inside ``new`` is there on purpose and is not reported as left over."""

    path: str
    old: bytes
    new: bytes


@dataclass(frozen=True)
class Rules:
    """What the rename does to one repository (module docstring). Paths are posix, relative to
    the root; ``frozen`` and ``head_only`` name files by their path before the rename."""

    substitutions: tuple[tuple[bytes, bytes], ...]
    masks: tuple[bytes, ...] = ()
    untouched: tuple[str, ...] = ()
    frozen: tuple[str, ...] = ()
    head_only: Mapping[str, bytes] = field(default_factory=dict)
    patches: tuple[Patch, ...] = ()
    mirrors: tuple[tuple[str, str], ...] = ()

    def is_untouched(self, rel: str) -> bool:
        return any(_under(rel, prefix) for prefix in self.untouched)

    def reason(self, rel: str) -> str | None:
        """The untouched prefix ``rel`` is under, or None."""
        return next((prefix for prefix in self.untouched if _under(rel, prefix)), None)


@dataclass
class Report:
    """``changed``: paths a run moved or rewrote (or, with ``check``, would). ``leftovers``: old
    names no rule explains, as ``path:line: text`` (or ``path: path``). ``errors``: what stopped
    a rule from applying. ``kept``: why the remaining old names stay, with how many each.
    ``files``: every tracked file the rules cover, at the path it has after the run."""

    changed: int = 0
    paths: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    leftovers: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    kept: dict[str, int] = field(default_factory=dict)


def _under(rel: str, prefix: str) -> bool:
    """``prefix`` is a directory (trailing slash) holding ``rel``, or ``rel`` itself."""
    return rel.startswith(prefix) if prefix.endswith("/") else rel == prefix


def _inside(rel: str, tops: Sequence[str]) -> bool:
    """``rel`` is one of ``tops`` or a file under one."""
    return any(rel == top or rel.startswith(top + "/") for top in tops)


def substitute(data: bytes, rules: Rules) -> bytes:
    """``data`` with every substitution applied in order, and the masked text as it was."""
    held: list[bytes] = []

    def hold(match: re.Match[bytes]) -> bytes:
        held.append(match.group(0))
        return b"\x00%d\x00" % (len(held) - 1)

    for mask in rules.masks:
        data = re.sub(mask, hold, data)
    for pattern, replacement in rules.substitutions:
        data = re.sub(pattern, replacement, data)
    while _HELD.search(data):  # a later mask may have held an earlier one's placeholder
        data = _HELD.sub(lambda match: held[int(match.group(1))], data)
    return data


def new_path(rel: str, rules: Rules) -> str:
    """Where the rename puts the file now at ``rel``."""
    if rules.is_untouched(rel):
        return rel
    return substitute(rel.encode("utf-8"), rules).decode("utf-8")


def _tracked(root: Path) -> list[str]:
    done = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True)
    return sorted({name.decode("utf-8") for name in done.stdout.split(b"\0") if name})


def _with_history_names(rules: Rules, tracked: Iterable[str]) -> tuple[Rules, frozenset[bytes]]:
    """``rules`` plus one mask per file under an untouched prefix whose name holds the old name:
    a link to it from a rewritten file must keep pointing at it. Longest first, so a name that
    contains another is held whole. Returns the rules and those masks."""
    stems = {
        PurePosixPath(rel).stem
        for rel in tracked
        if rules.is_untouched(rel) and OLD_NAME.search(PurePosixPath(rel).name.encode("utf-8"))
    }
    short = sorted(stem for stem in stems if len(stem) < _MIN_MASKED_STEM)
    if short:
        raise ValueError(f"untouched file names too short to mask safely: {short}")
    masks = tuple(re.escape(stem.encode("utf-8")) for stem in sorted(stems, key=len, reverse=True))
    return replace(rules, masks=(*masks, *rules.masks)), frozenset(masks)


def _is_frozen(rel: str, rules: Rules) -> bool:
    return any(rel in (name, new_path(name, rules)) for name in rules.frozen)


def _marker(rel: str, rules: Rules) -> bytes | None:
    return next(
        (m for name, m in rules.head_only.items() if rel in (name, new_path(name, rules))), None
    )


def _split(data: bytes, marker: bytes | None) -> tuple[bytes, bytes]:
    """``data`` as the part the rename rewrites and the part it keeps."""
    if marker is None:
        return data, b""
    found = re.search(marker, data)
    return (data, b"") if found is None else (data[: found.start()], data[found.start() :])


def _rewritten(rel: str, target: str, data: bytes, rules: Rules) -> bytes:
    """The contents of the tracked file ``rel`` after the substitutions. What a patch already put
    there is held like a mask: its old names are meant, and a second run must not rewrite them."""
    if b"\0" in data or _is_frozen(rel, rules):
        return data
    done = tuple(re.escape(patch.new) for patch in _patches(target, data, rules))
    head, tail = _split(data, _marker(rel, rules))
    return substitute(head, replace(rules, masks=(*done, *rules.masks))) + tail


def _patches(target: str, data: bytes, rules: Rules) -> list[Patch]:
    """The patches of the file at ``target``, in the line endings ``data`` uses (a checkout
    with ``core.autocrlf`` has CRLF where the rules, like the index, have LF)."""
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    return [
        Patch(patch.path, patch.old.replace(b"\n", eol), patch.new.replace(b"\n", eol))
        for patch in rules.patches
        if patch.path == target
    ]


def _patched(target: str, data: bytes, rules: Rules, errors: list[str]) -> bytes:
    for patch in _patches(target, data, rules):
        if patch.new in data:
            continue  # already applied
        if data.count(patch.old) != 1:
            errors.append(
                f"patch for {target}: expected once, found {data.count(patch.old)} times: "
                f"{patch.old[:80].decode('utf-8', 'replace')!r}"
            )
            continue
        data = data.replace(patch.old, patch.new)
    return data


def _files(top: Path) -> dict[str, bytes]:
    """The files of a mirror side by relative path (``""`` for a single file); caches left out."""
    if top.is_file():
        return {"": top.read_bytes()}
    return {
        path.relative_to(top).as_posix(): path.read_bytes()
        for path in sorted(top.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _mirror(root: Path, rules: Rules, check: bool, report: Report) -> None:
    for source, copy in rules.mirrors:
        if not (root / source).exists():
            if (root / copy).exists():  # a copy of nothing: somebody has to decide
                report.errors.append(f"mirror {copy}: its source {source} does not exist")
            continue
        want = _files(root / source)
        if want == (_files(root / copy) if (root / copy).exists() else {}):
            continue
        report.changed += 1
        report.paths.append(copy)
        if check:
            continue
        _remove(root / copy)
        for rel, data in want.items():
            path = root / copy / rel if rel else root / copy
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def _old_directories(tracked: Iterable[str], rules: Rules, copies: Sequence[str]) -> list[str]:
    """Directories of tracked files that the rename moves away, deepest first."""
    found: set[str] = set()
    for rel in tracked:
        if rules.is_untouched(rel) or _inside(rel, copies):
            continue
        for parent in PurePosixPath(rel).parents:
            name = parent.as_posix()
            if name != "." and new_path(name + "/", rules) != name + "/":
                found.add(name)
    return sorted(found, key=lambda name: (-name.count("/"), name))


def _clear_old_directories(
    root: Path, names: Sequence[str], tracked: Sequence[str], check: bool, report: Report
) -> None:
    """A directory the rename moved away must be gone: an empty ``src/<old>`` is still an
    importable namespace package. Caches go with it; anything else left there is reported and
    kept, because nobody asked for it to be deleted. A tracked file still there is one a run
    has yet to move (``check``), not a stray."""
    known = set(tracked)
    strays: set[str] = set()
    for name in names:
        top = root / name
        if not top.is_dir():
            continue
        left = [path for path in top.rglob("*") if path.is_file()]
        mine = [path for path in left if "__pycache__" in path.relative_to(top).parts]
        rest = {path.relative_to(root).as_posix() for path in left if path not in mine}
        strays.update(rest - known)
        if check:
            continue
        for cache in sorted({path.parent for path in mine}, reverse=True):
            shutil.rmtree(cache, ignore_errors=True)
        for path in sorted((p for p in top.rglob("*") if p.is_dir()), reverse=True):
            if not any(path.iterdir()):
                path.rmdir()
        if not any(top.iterdir()):
            top.rmdir()
        elif not {p.relative_to(root).as_posix() for p in top.rglob("*") if p.is_file()} & strays:
            report.errors.append(f"could not remove {name}: a cache in it would not delete")
    report.errors.extend(
        f"left in a directory the rename moved away, not deleted: {stray}"
        for stray in sorted(strays)
    )


Tools = Callable[[Path, Sequence[str], bool], list[str]]


def _blank(text: bytes) -> bytes:
    """``text`` with everything but its line breaks replaced: same lines, nothing to find."""
    return re.sub(rb"[^\n]", b"\x00", text)


def _count(report: Report, reason: str, data: bytes) -> None:
    hits = len(OLD_NAME.findall(data))
    if hits:
        report.kept[reason] = report.kept.get(reason, 0) + hits


def _visible(rel: str, data: bytes, rules: Rules, names: frozenset[bytes], report: Report) -> bytes:
    """``data`` with every old name a mask or a patch explains blanked out (and counted)."""
    for mask in rules.masks:
        for match in re.finditer(mask, data):
            label = "the name of an untouched file" if mask in names else f"mask {mask.decode()}"
            _count(report, label, match.group(0))
        data = re.sub(mask, lambda match: _blank(match.group(0)), data)
    for patch in _patches(rel, data, rules):
        if patch.new in data:
            _count(report, f"patch in {rel}", patch.new * data.count(patch.new))
            data = data.replace(patch.new, _blank(patch.new))
    return data


def _scan(root: Path, rel: str, rules: Rules, names: frozenset[bytes], report: Report) -> None:
    """Add the old names in the file now at ``rel`` to ``report``: explained or left over."""
    data = (root / rel).read_bytes()
    prefix = rules.reason(rel)
    if prefix is not None:
        _count(report, f"untouched {prefix}", rel.encode("utf-8") + b"\n" + data)
        return
    if OLD_NAME.search(_visible(rel, rel.encode("utf-8"), rules, names, report)):
        report.leftovers.append(f"{rel}: path")
    if b"\0" in data:
        return
    if _is_frozen(rel, rules):
        _count(report, f"frozen {rel}", data)
        return
    head, tail = _split(data, _marker(rel, rules))
    _count(report, f"after the marker in {rel}", tail)
    shown = _visible(rel, head, rules, names, report).split(b"\n")
    for number, (line, original) in enumerate(zip(shown, head.split(b"\n"), strict=True), 1):
        if OLD_NAME.search(line):
            text = original.strip().decode("utf-8", "replace")[:160]
            report.leftovers.append(f"{rel}:{number}: {text}")


def rename(root: Path, rules: Rules, *, check: bool = False) -> Report:
    """Apply ``rules`` to the checkout at ``root`` (with ``check``: only say what would change),
    then list the old names no rule explains. With ``check`` and work still to do the list is
    not made: before the rename it would be the whole tree."""
    report = Report()
    tracked = _tracked(root)
    rules, names = _with_history_names(rules, tracked)
    copies = tuple(copy for _, copy in rules.mirrors)
    now: list[str] = []  # every tracked file the scan reads, at the path it has after this run
    patched: set[str] = set()
    for rel in tracked:
        if _inside(rel, copies):
            continue  # replaced whole by a copy of its source, below
        if rules.is_untouched(rel):
            now.append(rel)
            continue
        target = new_path(rel, rules)
        current = next((p for p in (rel, target) if (root / p).is_file()), None)
        if current is None or (root / current).is_symlink():
            continue  # deleted in the working tree, or a link: neither is rewritten
        data = (root / current).read_bytes()
        new = _patched(target, _rewritten(rel, target, data, rules), rules, report.errors)
        patched.add(target)
        taken = current != target and (root / target).exists()
        if taken and (not (root / target).is_file() or (root / target).read_bytes() != new):
            # not this script's own half-finished move: somebody's file, never written over
            report.errors.append(f"{current} cannot move: {target} already exists")
            now.append(current)
            continue
        now.append(current if check else target)
        report.files.append(current if check else target)
        if current == target and new == data:
            continue
        report.changed += 1
        report.paths.append(target)
        if check:
            continue
        (root / target).parent.mkdir(parents=True, exist_ok=True)
        (root / target).write_bytes(new)
        if current != target:
            (root / current).unlink()
    report.errors.extend(
        f"patch for {path}: no such tracked file"
        for path in sorted({patch.path for patch in rules.patches} - patched)
    )
    old = _old_directories(tracked, rules, copies)
    _clear_old_directories(root, old, tracked, check, report)
    _mirror(root, rules, check, report)
    if not (check and report.changed):
        for rel in now:
            if (root / rel).is_file():
                _scan(root, rel, rules, names, report)
    return report


def _python(files: Sequence[str]) -> list[str]:
    return [name for name in files if name.endswith(".py")]


def _tool_commands(files: Sequence[str], check: bool) -> list[list[str]]:
    """The commands of the tool step. In check mode none of them writes: `uv run` would lock
    and sync before running anything, so it is told not to (``--no-sync``, which also keeps
    the lock file as it is)."""
    run = ["uv", "run", "--no-sync"] if check else ["uv", "run"]
    commands = [["uv", "lock", "--check"]] if check else [["uv", "lock"], ["uv", "sync"]]
    sort = [*run, "ruff", "check", "--select", "I001", "-q", *([] if check else ["--fix"])]
    style = [*run, "ruff", "format", "-q", *(["--check"] if check else [])]
    for first in range(0, len(files), _BATCH):
        commands += [[*sort, *files[first : first + _BATCH]]]
        commands += [[*style, *files[first : first + _BATCH]]]
    return commands


def _run_tools(root: Path, files: Sequence[str], check: bool) -> list[str]:
    """Regenerate the lock file for the new project name, rebuild the environment from it (an
    exact sync: `uv run` alone would leave the old distribution installed beside the new one),
    then sort the imports and format ``files``, the tracked Python files the rules cover (the
    longer name moves both). With ``check`` nothing is written: the same tools only say whether
    they would have work to do. Returns what failed."""
    present = [name for name in files if (root / name).is_file()]
    errors = []
    for command in _tool_commands(present, check):
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, errors="replace")
        if done.returncode != 0:
            said = (done.stderr or done.stdout).strip().splitlines()[-3:]
            more = f" ... ({len(command) - _NAMED} more)" if len(command) > _NAMED else ""
            errors.append(f"`{' '.join(command[:_NAMED])}{more}` failed: {' | '.join(said)}")
    return errors


def _say(line: str) -> None:
    """Print ``line``, with what this console cannot encode escaped: a rule or a file may
    be written in any script, and the report must come out whatever the code page."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(line.encode(encoding, "backslashreplace").decode(encoding))


def _print(report: Report, *, check: bool) -> None:
    if report.changed:
        _say(f"{'would change' if check else 'changed'} {report.changed} path(s)")
        for path in report.paths[:_SHOWN] if check else []:
            _say(f"  {path}")
    elif not report.errors:
        _say("nothing to do: the tree is already renamed")
    for reason, hits in sorted(report.kept.items()):
        _say(f"kept {hits:6}  {reason}")
    for error in report.errors:
        _say(f"ERROR {error}")
    if report.leftovers:
        _say(f"{len(report.leftovers)} old name(s) no rule explains:")
        for line in report.leftovers[:_SHOWN]:
            _say(f"  {line}")
        if len(report.leftovers) > _SHOWN:
            _say(f"  ... and {len(report.leftovers) - _SHOWN} more")


def main(
    argv: Sequence[str] | None = None, *, rules: Rules | None = None, tools: Tools | None = None
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-tools", action="store_true")
    args = parser.parse_args(argv)
    rules = RULES if rules is None else rules
    tools = _run_tools if tools is None else tools
    root = args.root.resolve()

    report = rename(root, rules, check=args.check)
    if args.check and not args.no_tools and not report.changed and not report.errors:
        report.errors.extend(tools(root, _python(report.files), True))
    if not args.check and not report.errors:
        # Every time, not only when this run moved something: a run that stopped in the tools
        # left a renamed tree with the old lock file, and the next run has to finish the job.
        if not args.no_tools:
            report.errors.extend(tools(root, _python(report.files), False))
        again = rename(root, rules, check=True)  # a second run must find nothing to do
        report.errors.extend(again.errors)
        if again.changed:
            report.errors.append(
                f"not stable: a second run would change {again.changed} path(s), "
                f"starting with {again.paths[:5]}"
            )
        else:  # the tree as the tools left it
            report.leftovers, report.kept = again.leftovers, again.kept
    _print(report, check=args.check)
    failed = bool(report.errors or report.leftovers or (args.check and report.changed))
    return 1 if failed else 0


_WORD = rb"A-Za-z0-9_"

# The few places a substitution cannot get right: a value that is not text, and sentences that
# speak of both names. ``old`` is what the substitutions leave; an old name in ``new`` is meant.
_LEGACY_DOC_OLD = b'''\
"""Old and new names side by side: what every reader accepts while writers keep the old one.

vcp is being renamed MLverify. Until the writers switch, readers take both spellings; this module
is the single table of the pairs. The W6 rename script rewrites ``vcp`` to ``mlverify`` in code but
never edits this file, so the old names stay here as literals. It imports nothing from ``vcp`` and
holds only constants (stdlib and pydantic only).
"""
'''
_LEGACY_DOC_NEW = b'''\
"""Old and new names side by side: what every reader accepts now that writers use the new one.

The project was vcp before it was MLverify. Writers use the new names; readers take both
spellings, and this module is the single table of the pairs. The rename script
(``scripts/rename_to_mlverify.py``) rewrote ``vcp`` to ``mlverify`` in code and never edits this
file, so the old names stay here as literals. It imports nothing from the package and holds only
constants (stdlib and pydantic only).
"""
'''
_LEGACY_FIELD = b"# A record's version field: accepted under either key, always dumped as ``%s``.\n"
_LOCK_KEY_NEW = b"""\
WRITER_LOCK_KEY = 0x4D4C564552494659  # ASCII "MLVERIFY" ("VCPPROV1" before the rename)
"""
_AGENTS_TITLE = "# mlverify 操作慣例（給 agent 與人看）\n"
_AGENTS_NOTE = (
    "\n"
    "本專案在 1.0 之前叫 `vcp`。`CHANGELOG.md` 的舊條目、`configs/`、`projects/`、"
    "`docs/superpowers/`、`docs/benchmarks/`、`docs/postmortems/`、`docs/audits/`、"
    "`docs/skill-evals/` 保留舊名字：那是當時真的跑過的指令與寫下的欄位，不要改。"
    "讀舊紀錄時新舊名字的對照表在 `src/mlverify/core/legacy.py`；"
    "改名的規則在 `scripts/rename_to_mlverify.py`。\n"
)


def _text(path: str, old: str, new: str) -> Patch:
    return Patch(path, old.encode("utf-8"), new.encode("utf-8"))


_PATCHES = (
    Patch(
        "src/mlverify/provenance/postgres_schema.py",
        b"WRITER_LOCK_KEY = 0x56435050524F5631\n",
        _LOCK_KEY_NEW,
    ),
    Patch("src/mlverify/core/legacy.py", _LEGACY_DOC_OLD, _LEGACY_DOC_NEW),
    Patch(
        "src/mlverify/core/legacy.py",
        _LEGACY_FIELD % b"vcp_version",
        _LEGACY_FIELD % b"mlverify_version",
    ),
    _text(
        "docs/reference/cli.md",
        "只設了舊的 `MLVERIFY_*` 名字就 FAIL `renamed:`",
        "只設了舊的 `VCP_*` 名字就 FAIL `renamed:`",
    ),
    _text(
        "docs/reference/cli.md",
        "只剩舊的 `mlverify-data` 時 FAIL `renamed:`",
        "只剩舊的 `vcp-data` 時 FAIL `renamed:`",
    ),
    _text(
        "docs/handover/HANDOVER.md",
        "`mlverify`（vision contest pipeline）：",
        "`mlverify`（1.0 之前叫 `vcp`，vision contest pipeline；歷史文件與舊紀錄保留舊名字）：",
    ),
    _text(
        "docs/handover/CODEX_PROMPT.md",
        "你接手的是 `mlverify`（vision contest pipeline，",
        "你接手的是 `mlverify`（1.0 之前叫 `vcp`，vision contest pipeline，",
    ),
    _text("CLAUDE.md", _AGENTS_TITLE, _AGENTS_TITLE + _AGENTS_NOTE),
    _text(
        "docs/reference/cli.md",
        "（不會默默沿用）。預設資料根目錄也一樣",
        "（不會默默沿用）。`MLVERIFY_SEED` 是 `train run` 設給訓練腳本讀的，工具自己不讀，"
        "所以沒有這項檢查：還在讀 `VCP_SEED` 的腳本拿不到 `--seed` 給的值，要自己改。"
        "預設資料根目錄也一樣",
    ),
    _text(
        ".claude/skills/mlverify-release-and-environments/SKILL.md",
        "產生自己的 `.venv/Scripts/mlverify.exe`。",
        "產生自己的 `.venv/Scripts/mlverify.exe`（1.0 之前的 tag 是 `vcp.exe`）。",
    ),
    _text(
        "docs/guides/AGENT_SKILLS.md",
        "(append `@v0.9.1` to pin a release)",
        "(append `@v<X.Y.Z>` to pin a release; a tag before 1.0 has the old names, plugin `vcp` "
        "in marketplace `vision-contest-pipeline`)",
    ),
    _text(
        "CHANGELOG.md",
        "舊版本寫下的 `mlverify_version` 永遠留著",
        "舊版本寫下的版本欄位（1.0 之前是 `vcp_version`）永遠留著",
    ),
)


RULES = Rules(
    substitutions=(
        (rb"Vcp", b"MLverify"),  # VcpError
        (rb"VCP_", b"MLVERIFY_"),  # environment variables, constants, VCP_VISUAL_GUIDE.md
        (rb"(?<![" + _WORD + rb"])VCP(?![" + _WORD + rb"])", b"MLverify"),  # the name in prose
        (rb"vcp", b"mlverify"),
        # the plugin marketplace's name (not the GitHub repository's, which has a capital V)
        (rb"(?<![" + _WORD + rb"/-])vision-contest-pipeline(?![" + _WORD + rb"-])", b"mlverify"),
    ),
    masks=(
        rb"VCP-\d+",  # ticket ids of the 2026-09 audit and after
        rb"vcp-code/1",  # IDENTITY_PREFIX: part of every code snapshot id, never renamed
        # names of things outside the repository, which this script does not rename
        rb"VCP-PostgreSQL-17",  # the scheduled task of the evidence database on one machine
        rb"vcp-pg17-evidence",  # its libpq service
        rb"codex/vcp-visual-guide",  # a branch a hand-over note refers to
        rb"C:/vcp-backup",  # where that machine's backup was pushed (the backup log says so)
        rb"C:/vcp-data/services/postgresql-17\.11-vcp",  # the database's directory there
        rb"C:/vcp-data/bench",  # the benchmark supervisor and its outputs there
        "本機 `C:/vcp-data`".encode(),  # "on this machine": where its real data is today
        # the READMEs, rewritten by hand after the rename: their passages about the old name
        rb"(?ms)^### Migrating from vcp\r?\n.*?(?=^### )",  # \r: a CRLF checkout on Windows
        r"(?ms)^### 從 vcp 遷移\r?\n.*?(?=^### )".encode(),
        rb"MLverify, then named vcp,",
        "MLverify 當時名為 vcp".encode(),
    ),
    untouched=(
        # records: what was written stays as it was written
        "configs/",
        "projects/",
        # history: the commands that were run and the fields that were written at the time
        "docs/audits/",
        "docs/benchmarks/",
        "docs/postmortems/",
        "docs/skill-evals/",
        "docs/superpowers/",
        "docs/reference/commit-map-2026-10.tsv",
        # regenerated by `uv lock`
        "uv.lock",
        # this script and its tests spell the old name on purpose
        "scripts/rename_to_mlverify.py",
        "tests/unit/test_rename_to_mlverify.py",
    ),
    frozen=(
        "src/vcp/core/legacy.py",  # the table of old and new names
        "tests/compat_v0170.py",  # records as 0.17.0 wrote them
        "tests/compat_v0180.py",  # records as 0.18.0 wrote them
    ),
    head_only={"CHANGELOG.md": rb"(?m)^## \["},  # the entries are history, the header is not
    patches=_PATCHES,
    mirrors=((".claude/skills", ".agents/skills"), ("CLAUDE.md", "AGENTS.md")),
)


if __name__ == "__main__":
    sys.exit(main())
