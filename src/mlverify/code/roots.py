"""Which code roots a training run has, and what each of them leaves out (spec 2026-10-31 §5.1
step 4, §4.2, §4.3).

A run's code is the working directory's repository, the script the command runs, every editable
distribution of the training environment, and any ``--code-root``. This module only plans: it
reads the process environment, asks git, and never reads a file's content. A file belongs to the
innermost root that holds it (``skip_dirs_for``), so a root nested in another is skipped by the
outer one.

``editables_of`` is the seam tests replace: callers reach it as ``roots.editables_of(...)``, never
by an imported name, so a test can give a run an editable root without installing anything.

The distributions of an environment are read by one piece of source (``_DISTRIBUTIONS_SRC``): the
probe the training venv's interpreter runs embeds it, and ``local_distributions`` runs the same text
in this process, so the two cannot drift apart.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from urllib.request import url2pathname

from mlverify.code.generated import generated_locations
from mlverify.code.scan import RootKind, nearest_dot_git, root_kind
from mlverify.code.schema import DirectUrl, Distribution, EnvIdentity, RootSource
from mlverify.core.hashing import sha256_text
from mlverify.core.legacy import ROOT_LABEL_TWINS
from mlverify.core.paths import is_under, key_within, path_key
from mlverify.core.proc import git_environment, redact, resolve_program

__all__ = [
    "Editable",
    "PlannedRoot",
    "canonical_name",
    "checkpoint_exclusions",
    "clean_url",
    "distribution_record",
    "editable_dir",
    "editables_of",
    "generated_exclusions",
    "identity_of",
    "local_distributions",
    "plan_roots",
    "repo_top",
    "script_of",
    "skip_dirs_for",
    "twin_name",
]

_WILDCARDS = frozenset("*?[")
_UNREADABLE_URL = "<redacted>"  # what a URL that cannot be taken apart is recorded as

# Standard library only: it runs in the training venv, which has no mlverify. One row per PEP 503
# name (importlib lists the distributions in ``sys.path`` order, so the first one is the one that
# resolves); a distribution without a name or a version is no row. A damaged dist-info costs its own
# ``record_sha256`` or ``direct_url`` -- never the probe. The empty ``sys.path`` entry is left out:
# ``python -c`` puts it first and it is the current directory, so an ``*.egg-info`` wherever the
# command was typed would otherwise shadow the environment's own distribution.
_DISTRIBUTIONS_SRC = """
def installed_distributions():
    import hashlib
    import importlib.metadata
    import json
    import re
    import sys
    from pathlib import Path

    def record_sha256(dist):
        try:
            digest = hashlib.sha256()
            with (Path(dist._path) / "RECORD").open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            return digest.hexdigest()
        except Exception:
            return None

    def direct_url(dist):
        try:
            found = json.loads(dist.read_text("direct_url.json"))
        except Exception:
            return None
        return found if isinstance(found, dict) else None

    rows, seen = [], set()
    for dist in importlib.metadata.distributions(path=[p for p in sys.path if p]):
        try:
            headers = dist.metadata  # .get: a missing header is None, not a warning or a KeyError
            name, version = headers.get("Name"), headers.get("Version")
        except Exception:
            continue
        if not (isinstance(name, str) and name and isinstance(version, str) and version):
            continue
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key not in seen:
            seen.add(key)
            rows.append(
                {
                    "name": name,
                    "version": version,
                    "record_sha256": record_sha256(dist),
                    "direct_url": direct_url(dist),
                }
            )
    rows.sort(key=lambda r: re.sub(r"[-_.]+", "-", r["name"]).lower())
    return rows
"""
_DISTRIBUTIONS_CODE = compile(_DISTRIBUTIONS_SRC, "<mlverify-distributions>", "exec")


@dataclass(frozen=True)
class PlannedRoot:
    """One root of a run. ``path`` is resolved; ``commit`` is the HEAD of the repository that
    holds it (a git root only, and None for a repository without a commit or one git cannot
    read)."""

    label: str
    source: RootSource
    path: Path
    kind: RootKind
    commit: str | None


@dataclass(frozen=True)
class Editable:
    """An editable distribution and the directory its ``direct_url.json`` points at."""

    name: str
    path: Path


# -- distributions ------------------------------------------------------------------------------


def canonical_name(name: str) -> str:
    """The PEP 503 normalised name: runs of ``-``, ``_`` and ``.`` become one ``-``, lowercase."""
    return re.sub(r"[-_.]+", "-", name).lower()


def twin_name(name: str) -> str | None:
    """``name`` with its root label swapped for the other name of the same root
    (``legacy.ROOT_LABEL_TWINS``), or None when the last dotted part is no such label. Fits
    ``input:code_snapshot.<label>``, ``code.<label>`` and a bare ``<label>``."""
    prefix, sep, label = name.rpartition(".")
    twin = ROOT_LABEL_TWINS.get(label)
    return None if twin is None else prefix + sep + twin


def clean_url(url: str) -> str:
    """``url`` as it may be recorded: no userinfo, query or fragment, then ``redact``. A URL that
    cannot be taken apart is not recorded at all."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return _UNREADABLE_URL
    host = parts.netloc.rpartition("@")[2]
    return redact(urlunsplit((parts.scheme, host, parts.path, "", "")))


def editable_dir(url: str) -> Path | None:
    """The directory a ``file:`` URL names; None for any other scheme or a URL that cannot be read.
    A host other than ``localhost`` makes it a UNC path (on Windows)."""
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() != "file":
            return None
        path = parts.path
        if parts.netloc and parts.netloc.lower() != "localhost":
            path = f"//{parts.netloc}{path}"
        return Path(url2pathname(path))  # url2pathname decodes the %XX escapes itself
    except (ValueError, OSError):  # an invalid host, a malformed drive letter
        return None


def _direct_url(raw: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The row's ``direct_url`` when it is a mapping with a string ``url``."""
    direct = raw.get("direct_url")
    if isinstance(direct, Mapping) and isinstance(direct.get("url"), str):
        return direct
    return None


def _is_editable(direct: Mapping[str, Any]) -> bool:
    info = direct.get("dir_info")
    return isinstance(info, Mapping) and info.get("editable") is True


def _commit_id(direct: Mapping[str, Any]) -> str | None:
    """The ``vcs_info.commit_id`` of a ``direct_url.json`` when it is a string."""
    vcs = direct.get("vcs_info")
    commit = vcs.get("commit_id") if isinstance(vcs, Mapping) else None
    return commit if isinstance(commit, str) else None


def distribution_record(raw: Mapping[str, Any]) -> Distribution:
    """The record of one PROBE row (``name``, ``version``, ``record_sha256`` and ``direct_url`` as
    ``direct_url.json`` holds it, or None). The URL is cleaned here, so what is recorded is never
    what a root is planned from (``editables_of``)."""
    direct = _direct_url(raw)
    recorded = None
    if direct is not None:
        recorded = DirectUrl(
            url=clean_url(direct["url"]),
            editable=_is_editable(direct),
            commit_id=_commit_id(direct),
        )
    return Distribution(
        name=raw.get("name"),  # a missing name or version is pydantic's to refuse
        version=raw.get("version"),
        record_sha256=raw.get("record_sha256"),
        direct_url=recorded,
    )


def editables_of(raw: Sequence[Mapping[str, Any]]) -> list[Editable]:
    """The editable distributions of PROBE rows, in order, each with its directory. The directory
    comes from the raw URL: the recorded one passed ``redact``, which turns a long path into
    ``<redacted>``."""
    found = []
    for row in raw:
        direct = _direct_url(row)
        name = row.get("name")
        if direct is None or not isinstance(name, str) or not _is_editable(direct):
            continue
        path = editable_dir(direct["url"])
        if path is not None:
            found.append(Editable(name, path))
    return found


def local_distributions() -> list[dict[str, Any]]:
    """The PROBE rows of this process: the same source the probe runs in the training venv."""
    scope: dict[str, Any] = {}
    exec(_DISTRIBUTIONS_CODE, scope)
    return scope["installed_distributions"]()


def identity_of(raw: Sequence[Mapping[str, Any]], python: str, gpus: Sequence[str]) -> EnvIdentity:
    """What a run claims about its environment (spec 2026-10-31 §4.3). Every row that is no
    editable gives ``<canonical name>==<version> <RECORD sha or -> [<commit>]``; the sha is that of
    the sorted lines, each ended by a newline. An editable is left out -- its code is a root of the
    run, snapshotted -- and so is a row without a name or a version, which is no
    ``Distribution`` either: the identity covers exactly what is recorded."""
    lines = []
    for row in raw:
        name, version, direct = row.get("name"), row.get("version"), _direct_url(row)
        if not isinstance(name, str) or not isinstance(version, str):
            continue
        if direct is not None and _is_editable(direct):
            continue
        line = f"{canonical_name(name)}=={version} {row.get('record_sha256') or '-'}"
        commit = _commit_id(direct) if direct is not None else None
        lines.append(f"{line} {commit}" if commit else line)
    packages = sha256_text("".join(f"{line}\n" for line in sorted(lines)))
    return EnvIdentity(python=python, packages_sha256=packages, gpus=",".join(gpus))


# -- finding the roots ----------------------------------------------------------------------------


def _git_line(path: Path, *args: str) -> str | None:
    """The first line ``git -C path <args>`` prints; None when git is missing, refuses or fails."""
    exe = resolve_program("git")
    if exe is None:
        return None
    try:
        proc = subprocess.run(
            [exe, "-C", str(path), *args], capture_output=True, env=git_environment()
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return os.fsdecode(proc.stdout).rstrip("\r\n") or None


def repo_top(path: Path) -> tuple[Path, str | None] | None:
    """``(top of the repository holding path, its HEAD)``; the commit is None in a repository
    without one. None when ``path`` is in no repository.

    Where git cannot be asked -- missing, or it refuses the repository -- the nearest directory
    above ``path`` that holds a ``.git`` entry is the top and the commit is unknown: the rule
    ``scan.root_kind`` follows, so a tree is never ``git`` for one and a plain directory for the
    other."""
    top = _git_line(path, "rev-parse", "--show-toplevel")
    if top is None:
        fallback = nearest_dot_git(path)
        return None if fallback is None else (fallback, None)
    top_path = Path(top).resolve()
    return top_path, _git_line(top_path, "rev-parse", "HEAD")


def script_of(command: Sequence[str], cwd: Path) -> list[Path]:
    """Every token of ``command`` that ends in ``.py`` (any case) and names a file, resolved, in
    order. A relative token is read from ``cwd`` -- where the child runs -- not from the
    wrapper's own directory."""
    found = []
    for token in command:
        if not token.casefold().endswith(".py"):
            continue
        candidate = Path(cwd) / token
        try:
            if candidate.is_file():
                found.append(candidate.resolve())
        except (OSError, RuntimeError):  # a token the filesystem cannot hold is not a script
            continue
    return found


def _top_or_self(path: Path) -> Path:
    """The top of the repository holding ``path``; ``path`` itself outside any repository."""
    top = repo_top(path)
    return top[0] if top is not None else Path(path).resolve()


def _planned(label: str, source: RootSource, path: Path) -> PlannedRoot:
    path = Path(path).resolve()
    kind = root_kind(path)
    found = repo_top(path) if kind == "git" else None
    return PlannedRoot(label, source, path, kind, found[1] if found else None)


def plan_roots(
    *,
    cwd: Path,
    command: Sequence[str],
    editables: Sequence[Editable],
    extra: Sequence[Path],
) -> list[PlannedRoot]:
    """The roots of a run, in order: ``cwd`` (the top of ``cwd``'s repository, else ``cwd``),
    ``script``, ``dist-<name>`` for each editable, ``root-<i>`` for each ``extra`` (``i`` counts
    from 1 in ``extra``, whatever is dropped before it). One path is one root: the first spelling
    stays. ``script`` is the first ``.py`` of the command that no other root holds; its root is its
    repository's top, else its directory."""
    cwd = Path(cwd).resolve()
    wanted: list[tuple[str, RootSource, Path]] = [("cwd", "cwd", _top_or_self(cwd))]
    wanted += [(f"dist-{canonical_name(e.name)}", "editable", e.path) for e in editables]
    wanted += [(f"root-{i}", "extra", Path(path)) for i, path in enumerate(extra, start=1)]
    planned: list[PlannedRoot] = []
    seen: set[str] = set()
    for label, source, path in wanted:
        key = path_key(path)
        if key not in seen:
            seen.add(key)
            planned.append(_planned(label, source, path))
    for script in script_of(command, cwd):
        if not any(is_under(script, root.path) for root in planned):
            planned.insert(1, _planned("script", "script", _top_or_self(script.parent)))
            break
    return planned


# -- what a root leaves out ----------------------------------------------------------------------


def _strictly_inside(path: Path, directory: Path) -> bool:
    key, base = path_key(path), path_key(directory)
    return key != base and key_within(key, base)


def skip_dirs_for(roots: Sequence[PlannedRoot], i: int, *, fixed: Sequence[Path]) -> list[Path]:
    """What the scan of ``roots[i]`` does not enter: ``fixed`` (the data root, the configs root,
    the excluded directories) and every other root strictly inside it -- a file belongs to the
    innermost root."""
    here = roots[i].path
    nested = [
        root.path for j, root in enumerate(roots) if j != i and _strictly_inside(root.path, here)
    ]
    return [*fixed, *nested]


def _within_roots(directories: Iterable[Path], roots: Sequence[PlannedRoot]) -> list[Path]:
    """The directories strictly inside some root, resolved, once each, in ``path_key`` order. One
    that is a root, or holds one, is left out: a skip directory at or above a root removes
    everything the scan of that root would find."""
    kept: dict[str, Path] = {}
    for directory in directories:
        resolved = Path(directory).resolve()
        key = path_key(resolved)
        holds_a_root = any(key_within(path_key(root.path), key) for root in roots)
        if not holds_a_root and any(_strictly_inside(resolved, root.path) for root in roots):
            kept[key] = resolved
    return [kept[key] for key in sorted(kept)]


def _glob_base(pattern: str) -> str:
    """The directory part of a checkpoint glob before its first wildcard segment (``/`` or ``\\``
    separate segments); with no wildcard, the file's directory. Empty when there is none."""
    segments = pattern.replace("\\", "/").split("/")
    for depth, segment in enumerate(segments):
        if _WILDCARDS.intersection(segment):
            return "/".join(segments[:depth])
    return "/".join(segments[:-1])


def checkpoint_exclusions(
    patterns: Sequence[str], cwd: Path, roots: Sequence[PlannedRoot]
) -> list[Path]:
    """The base directories of the ``--checkpoints`` / ``--final`` globs that lie strictly inside a
    root and neither are nor hold another one (relative ones read from ``cwd``, as the globs are
    expanded): what the child writes there is output, not code."""
    bases = (_glob_base(pattern) for pattern in patterns)
    return _within_roots((Path(cwd) / base for base in bases if base), roots)


def generated_exclusions(roots: Sequence[PlannedRoot]) -> list[Path]:
    """The generated-code directories (``mlverify.code.generated``) that an environment variable
    puts strictly inside a root, unless one is or holds another root."""
    return _within_roots(generated_locations(env_only=True).values(), roots)
