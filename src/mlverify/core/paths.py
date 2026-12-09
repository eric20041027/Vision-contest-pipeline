"""Where things live: data root (big, not in git) and configs root (small, in git)."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mlverify.core.errors import ValidationFailed
from mlverify.core.legacy import DATA_ROOT_RENAMED, ENV_RENAMED

if TYPE_CHECKING:
    from mlverify.data.schema import DatasetCard

ENV_DATA_ROOT = "MLVERIFY_DATA_ROOT"
ENV_CONFIGS_ROOT = "MLVERIFY_CONFIGS_ROOT"
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def default_data_root() -> Path:
    if sys.platform == "win32":
        return Path("C:/mlverify-data")
    return Path.home() / "mlverify-data"


def read_env(name: str) -> str | None:
    """The one place the runtime reads one of its own environment variables. A name that was
    renamed (``legacy.ENV_RENAMED``, new -> old) whose new spelling has no value while the old one
    does fails with ``renamed:`` instead of silently falling back; an empty string counts as not
    set. Otherwise it is ``os.environ.get(name)``."""
    value = os.environ.get(name)
    old = ENV_RENAMED.get(name)
    if not value and old is not None and os.environ.get(old):
        raise ValidationFailed(f"renamed: {old} is set but {name} is not; set {name} instead")
    return value


def is_renamed(error: BaseException) -> bool:
    """``error`` is the ``renamed:`` failure of ``read_env`` or ``resolve_data_root``: a name that
    kept its old spelling. Code that otherwise carries on past a failure lets this one through."""
    return isinstance(error, ValidationFailed) and str(error).startswith("renamed:")


def resolve_data_root(override: Path | None = None) -> Path:
    if override is not None:
        return Path(override).expanduser().resolve()
    env = read_env(ENV_DATA_ROOT)
    if env:
        return Path(env).expanduser().resolve()
    default = default_data_root()
    old = DATA_ROOT_RENAMED.get(default.name)
    if old is not None and not default.exists() and default.with_name(old).is_dir():
        raise ValidationFailed(
            f"renamed: the default data root {default} does not exist but {default.with_name(old)} "
            f"does; set {ENV_DATA_ROOT}, pass --data-root, or move the directory to {default}"
        )
    return default


def resolve_configs_root(override: Path | None = None) -> Path:
    if override is not None:
        return Path(override).expanduser().resolve()
    env = read_env(ENV_CONFIGS_ROOT)
    if env:
        return Path(env).expanduser().resolve()
    here = Path.cwd().resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "configs").is_dir():
            return candidate / "configs"
    raise ValidationFailed(
        f"cannot locate configs root: no ancestor of {here} contains pyproject.toml and configs/; "
        f"set {ENV_CONFIGS_ROOT} or pass --configs-root"
    )


# Names a new id or evidence name may not take (validate_new_name). Windows drops a trailing dot
# (`a.` becomes `a`). A name whose part before the first dot is a device name: Windows 11 creates
# most of them (tried: only a bare `nul` failed), but older Windows and tools that keep the old
# rule (Explorer, archive tools, sync clients) may take it for the device. Only names created
# from 1.0 on are held to this; existing ones keep loading (validate_name is the 0.18 rule, and
# every reader uses it).
_WINDOWS_DEVICES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)


def validate_name(name: str) -> None:
    """Dataset / plan ids become path segments; keep them boring. The rule every reader of an
    existing record applies; a name being created also goes through ``validate_new_name``."""
    if not _NAME_RE.match(name):
        raise ValidationFailed(
            f"invalid name {name!r}: must match {_NAME_RE.pattern} (letters, digits, . _ -)"
        )


def validate_new_name(name: str) -> None:
    """``validate_name``, plus what a new id or evidence name may not be: one that ends with
    ``.``, or whose part before the first ``.`` is a Windows device name (case-insensitive).
    Called where a command creates the thing, never where a stored record is read."""
    validate_name(name)
    if name.endswith("."):
        raise ValidationFailed(f"invalid name {name!r}: a name cannot end with '.' on Windows")
    if name.split(".", 1)[0].upper() in _WINDOWS_DEVICES:
        raise ValidationFailed(
            f"invalid name {name!r}: the part before the first '.' is a reserved device name "
            "on Windows (CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9)"
        )


_DRIVE = re.compile(r"^[A-Za-z]:")
_BAD_SEGMENTS = frozenset({"", ".", ".."})


def check_relative_path(path: str) -> None:
    """A path stored inside a card, a manifest or an artifact is a relative posix path under one
    root. Nothing else is accepted: restores and artifact writes land at ``<root>/<path>``, so a
    path that can climb out of the root is a way to write anywhere on the machine. Raises
    ``ValueError`` (the pydantic-validator convention); callers outside a validator wrap it."""
    if not path or "\\" in path or path.startswith("/") or _DRIVE.match(path):
        raise ValueError(f"path must be a relative posix path, got {path!r}")
    if any(segment in _BAD_SEGMENTS for segment in path.split("/")):
        raise ValueError(f"path must have no empty, '.' or '..' segment, got {path!r}")


def artifacts_root(data_root: Path) -> Path:
    return data_root / "artifacts"


def indexes_root(data_root: Path) -> Path:
    return data_root / "indexes"


# mlverify 0.12 and earlier kept one index per data root under this name; 0.13 never reads it.
LEGACY_PROVENANCE_INDEX = "provenance.sqlite3"


_WINDOWS = os.name == "nt"
_EXTENDED = "\\\\?\\"  # the prefix of a Windows extended-length path
_UNC = "UNC\\"


def plain_path(path: str) -> str:
    """Windows' extended-length spelling (``\\\\?\\C:\\...``, ``\\\\?\\UNC\\host\\...``) as the
    plain path it names; any other platform, and any other path, as given. ``Path.resolve`` gives
    a file reached through a junction in the extended form and its directory in the plain one."""
    if not _WINDOWS or not path.startswith(_EXTENDED):
        return path
    rest = path[len(_EXTENDED) :]
    return "\\\\" + rest[len(_UNC) :] if rest.upper().startswith(_UNC) else rest


def path_key(path: Path) -> str:
    """How two spellings of one path are told to be one: resolved, without the extended-length
    prefix, in the platform's case."""
    return os.path.normcase(plain_path(str(Path(path).resolve())))


def key_within(key: str, base: str) -> bool:
    """``key`` is ``base`` or lies below it; both are ``path_key`` strings (or built from one), so
    nothing here touches the disk."""
    return key == base or key.startswith(base if base.endswith(os.sep) else base + os.sep)


# Python 3.11's os.DirEntry has no is_junction(); 3.12 added it.
_ENTRY_HAS_IS_JUNCTION = hasattr(os.DirEntry, "is_junction")


def is_junction(entry: os.DirEntry[str]) -> bool:
    """The one way the directory walkers ask whether an entry is a Windows junction.

    Where ``DirEntry.is_junction`` exists (3.12+) it answers. Otherwise (3.11) the answer is read
    from ``entry.stat(follow_symlinks=False)``: on Windows that is served from the same cached
    directory-listing data ``is_junction`` reads, makes no system call and cannot fail for an
    entry removed after the listing, so both routes give the same answer. Nothing is caught here,
    just as the native method catches nothing."""
    if _ENTRY_HAS_IS_JUNCTION:
        return entry.is_junction()
    if sys.platform != "win32":
        return False
    return entry.stat(follow_symlinks=False).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def is_under(path: Path, directory: Path) -> bool:
    """``path`` is ``directory`` itself or inside it, compared by ``path_key``."""
    return key_within(path_key(path), path_key(directory))


def path_id(path: Path) -> str:
    """The first 16 hex of sha256 over the resolved, platform-case-folded path (spec 2026-10-04
    §3.1): the identity of a configs root or a data root, and the name of a lock file. Spellings
    of one directory -- drive-letter case, an 8.3 short name, a junction or a symlink -- share an
    id; moving or renaming the directory gives it a new one."""
    return hashlib.sha256(path_key(path).encode("utf-8")).hexdigest()[:16]


def provenance_index_path(data_root: Path, configs_root: Path) -> Path:
    """``<data_root>/indexes/provenance-<configs root id>.sqlite3``: one SQLite index per
    checkout (spec 2026-10-04 §3.2), so two checkouts that share a data root never take turns
    with one file."""
    return indexes_root(data_root) / f"provenance-{path_id(configs_root)}.sqlite3"


def artifact_dir(data_root: Path, kind: str, artifact_id: str) -> Path:
    """``<data_root>/artifacts/<kind>/<id>/``: the only place an artifact can live (spec 5)."""
    validate_name(kind)
    validate_name(artifact_id)
    return artifacts_root(data_root) / kind / artifact_id


def logs_dir(data_root: Path) -> Path:
    return data_root / "logs"


def runs_root(data_root: Path) -> Path:
    return data_root / "runs"


def run_path(data_root: Path, run_id: str) -> Path:
    validate_name(run_id)
    return runs_root(data_root) / run_id


def store_path(path: Path, data_root: Path) -> str:
    """How a filesystem path is written into a git-tracked card.

    Inside ``data_root`` -> posix path relative to it (portable across machines that follow the
    data-root convention); elsewhere -> absolute posix path.
    """
    resolved = Path(path).expanduser().resolve()
    root = Path(data_root).expanduser().resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return resolved.as_posix()


def resolve_stored_path(stored: str, data_root: Path) -> Path:
    """Inverse of ``store_path``: relative values are re-anchored at ``data_root``."""
    p = Path(stored)
    return p if p.is_absolute() else Path(data_root) / p


@dataclass(frozen=True)
class DatasetPaths:
    name: str
    data_root: Path
    configs_root: Path

    @classmethod
    def resolve(
        cls, name: str, *, data_root: Path | None = None, configs_root: Path | None = None
    ) -> DatasetPaths:
        validate_name(name)
        return cls(name, resolve_data_root(data_root), resolve_configs_root(configs_root))

    @property
    def raw_dir(self) -> Path:
        return self.data_root / "raw" / self.name

    @property
    def dataset_dir(self) -> Path:
        return self.data_root / "datasets" / self.name

    @property
    def samples_jsonl(self) -> Path:
        return self.dataset_dir / "samples.jsonl"

    @property
    def raw_manifest(self) -> Path:
        return self.dataset_dir / "raw_manifest.txt"

    @property
    def cache_dir(self) -> Path:
        return self.dataset_dir / "cache"

    @property
    def config_dir(self) -> Path:
        return self.configs_root / "datasets" / self.name

    @property
    def card_yaml(self) -> Path:
        return self.config_dir / "dataset.yaml"

    @property
    def splits_dir(self) -> Path:
        return self.config_dir / "splits"

    def plan_json(self, plan_id: str) -> Path:
        validate_name(plan_id)
        return self.splits_dir / f"{plan_id}.json"

    def unseal_jsonl(self, plan_id: str) -> Path:
        validate_name(plan_id)
        return self.splits_dir / f"{plan_id}.unseal.jsonl"

    @property
    def runs_dir(self) -> Path:
        return runs_root(self.data_root)

    def run_dir(self, run_id: str) -> Path:
        return run_path(self.data_root, run_id)

    @property
    def measure_dir(self) -> Path:
        return self.data_root / "measure" / self.name

    @property
    def prereg_dir(self) -> Path:
        return self.config_dir / "prereg"

    @property
    def prereg_log(self) -> Path:
        return self.config_dir / "prereg.log.jsonl"

    @property
    def submit_yaml(self) -> Path:
        return self.config_dir / "submit.yaml"

    @property
    def configs_submissions_log(self) -> Path:
        """The submissions ledger under the configs root: the ledger in use when
        ``submit.yaml`` says ``ledger: configs``. With ``ledger: shared`` the ledger
        lives at ``<data_root>/submit/<name>/submissions.jsonl`` and this file is
        one mlverify no longer reads."""
        return self.config_dir / "submissions.jsonl"

    @property
    def submit_dir(self) -> Path:
        return self.data_root / "submit" / self.name

    def submission_dir(self, submission_id: str) -> Path:
        validate_name(submission_id)
        return self.submit_dir / submission_id

    @property
    def backup_dir(self) -> Path:
        return self.config_dir / "backup"

    @property
    def backup_log(self) -> Path:
        return self.config_dir / "backup.log.jsonl"

    def backup_manifest(self, manifest_id: str) -> Path:
        validate_name(manifest_id)
        return self.backup_dir / f"{manifest_id}.json"

    def resolve_image_root(self, card: DatasetCard) -> Path:
        """Absolute image root for this dataset on this machine (see ``store_path``)."""
        return resolve_stored_path(card.image_root, self.data_root)
