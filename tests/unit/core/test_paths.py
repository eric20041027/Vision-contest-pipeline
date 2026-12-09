import ast
import hashlib
import os
import re
import sys
from pathlib import Path

import pytest

from helpers import make_card
from legacy_names import other_name
from mlverify.core import paths
from mlverify.core.errors import ValidationFailed
from mlverify.core.legacy import DATA_ROOT_RENAMED, ENV_RENAMED

# New names are spelled out (the rename leaves them as they are); each old one comes from the table.
NEW_DATA_ROOT_ENV = "MLVERIFY_DATA_ROOT"
OLD_DATA_ROOT_ENV = ENV_RENAMED[NEW_DATA_ROOT_ENV]
NEW_CONFIGS_ROOT_ENV = "MLVERIFY_CONFIGS_ROOT"
OLD_CONFIGS_ROOT_ENV = ENV_RENAMED[NEW_CONFIGS_ROOT_ENV]
NEW_DEFAULT = "mlverify-data"
OLD_DEFAULT = DATA_ROOT_RENAMED[NEW_DEFAULT]


def _without_data_root_env(monkeypatch):
    """Neither spelling of the data-root variable is set, whatever this machine has."""
    for name in (paths.ENV_DATA_ROOT, other_name(ENV_RENAMED, paths.ENV_DATA_ROOT)):
        monkeypatch.delenv(name, raising=False)


def test_default_data_root_is_its_directory_in_the_platform_place():
    default = paths.default_data_root()
    assert default.parent == (Path("C:/") if sys.platform == "win32" else Path.home())
    assert default.name in {*DATA_ROOT_RENAMED, *DATA_ROOT_RENAMED.values()}


def test_data_root_precedence(monkeypatch, tmp_path):
    # the default's own name, somewhere no other directory of this machine decides the answer
    default = tmp_path / paths.default_data_root().name
    monkeypatch.setattr(paths, "default_data_root", lambda: default)
    _without_data_root_env(monkeypatch)
    assert paths.resolve_data_root() == default
    monkeypatch.setenv(paths.ENV_DATA_ROOT, str(tmp_path / "env"))
    assert paths.resolve_data_root() == (tmp_path / "env").resolve()
    assert paths.resolve_data_root(tmp_path / "override") == (tmp_path / "override").resolve()


def test_configs_root_env_and_walk_up(monkeypatch, tmp_path):
    monkeypatch.setenv(paths.ENV_CONFIGS_ROOT, str(tmp_path / "cfg"))
    assert paths.resolve_configs_root() == (tmp_path / "cfg").resolve()
    monkeypatch.delenv(paths.ENV_CONFIGS_ROOT)
    repo = tmp_path / "repo"
    (repo / "configs").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    sub = repo / "a" / "b"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert paths.resolve_configs_root() == (repo / "configs").resolve()


def test_configs_root_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(paths.ENV_CONFIGS_ROOT, str(tmp_path / "cfg"))
    assert paths.resolve_configs_root(tmp_path / "o") == (tmp_path / "o").resolve()


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a b", ".hidden", "a\\b"])
def test_validate_name_rejects(bad):
    with pytest.raises(ValidationFailed):
        paths.validate_name(bad)


@pytest.mark.parametrize("good", ["ds1", "marine-debris", "rsna.knee_2026", "A"])
def test_validate_name_accepts(good):
    paths.validate_name(good)


def test_dataset_paths_layout(tmp_path):
    p = paths.DatasetPaths.resolve("ds1", data_root=tmp_path / "d", configs_root=tmp_path / "c")
    d = (tmp_path / "d").resolve()
    c = (tmp_path / "c").resolve()
    assert p.raw_dir == d / "raw" / "ds1"
    assert p.dataset_dir == d / "datasets" / "ds1"
    assert p.samples_jsonl == d / "datasets" / "ds1" / "samples.jsonl"
    assert p.raw_manifest == d / "datasets" / "ds1" / "raw_manifest.txt"
    assert p.cache_dir == d / "datasets" / "ds1" / "cache"
    assert p.config_dir == c / "datasets" / "ds1"
    assert p.card_yaml == c / "datasets" / "ds1" / "dataset.yaml"
    assert p.splits_dir == c / "datasets" / "ds1" / "splits"
    assert p.plan_json("fixed-v1") == c / "datasets" / "ds1" / "splits" / "fixed-v1.json"
    assert p.unseal_jsonl("fixed-v1") == c / "datasets" / "ds1" / "splits" / "fixed-v1.unseal.jsonl"
    assert paths.logs_dir(d) == d / "logs"


def test_dataset_paths_validates_name(tmp_path):
    with pytest.raises(ValidationFailed):
        paths.DatasetPaths.resolve("../evil", data_root=tmp_path, configs_root=tmp_path)


def test_configs_root_errors_when_not_found(monkeypatch, tmp_path):
    monkeypatch.delenv(paths.ENV_CONFIGS_ROOT, raising=False)
    lonely = tmp_path / "lonely"
    lonely.mkdir()
    monkeypatch.chdir(lonely)
    with pytest.raises(ValidationFailed, match="MLVERIFY_CONFIGS_ROOT"):
        paths.resolve_configs_root()


def test_store_and_resolve_paths(tmp_path):
    root = tmp_path / "data"
    inside = root / "raw" / "ds"
    inside.mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert paths.store_path(inside, root) == "raw/ds"
    assert paths.store_path(outside, root) == outside.resolve().as_posix()
    assert paths.resolve_stored_path("raw/ds", root) == root / "raw" / "ds"
    assert paths.resolve_stored_path(outside.resolve().as_posix(), root) == outside.resolve()


def test_dataset_paths_resolve_image_root(tmp_path):
    p = paths.DatasetPaths.resolve("ds1", data_root=tmp_path / "d", configs_root=tmp_path / "c")
    card = make_card("det", name="ds1", image_root="raw/ds1")
    assert p.resolve_image_root(card) == (tmp_path / "d").resolve() / "raw" / "ds1"
    absolute = (tmp_path / "abs").resolve().as_posix()
    assert p.resolve_image_root(make_card("det", name="ds1", image_root=absolute)) == Path(absolute)


def test_measure_paths(roots):
    p = paths.DatasetPaths.resolve("ds", data_root=roots.data, configs_root=roots.configs)
    assert p.runs_dir == roots.data / "runs"
    assert p.run_dir("run-a") == roots.data / "runs" / "run-a"
    assert p.measure_dir == roots.data / "measure" / "ds"
    assert p.prereg_dir == roots.configs / "datasets" / "ds" / "prereg"
    assert p.prereg_log == roots.configs / "datasets" / "ds" / "prereg.log.jsonl"
    with pytest.raises(ValidationFailed):
        p.run_dir("bad/name")


def test_artifact_paths(tmp_path):
    assert paths.artifacts_root(tmp_path) == tmp_path / "artifacts"
    assert (
        paths.artifact_dir(tmp_path, "receipt", "r1") == tmp_path / "artifacts" / "receipt" / "r1"
    )
    with pytest.raises(ValidationFailed):
        paths.artifact_dir(tmp_path, "../k", "r1")
    with pytest.raises(ValidationFailed):
        paths.artifact_dir(tmp_path, "receipt", "a/b")


@pytest.mark.parametrize("bad", ["", "/abs", "C:/x", "a\\b", "a//b", "./a", "a/../b", "a/"])
def test_check_relative_path_rejects(bad):
    with pytest.raises(ValueError):
        paths.check_relative_path(bad)


@pytest.mark.parametrize("good", ["a", "a/b.txt", "runs/r1/run.yaml", ".hidden/x"])
def test_check_relative_path_accepts(good):
    paths.check_relative_path(good)


def test_path_key_is_one_string_for_the_spellings_of_one_path(tmp_path):
    (tmp_path / "d").mkdir()
    assert paths.path_key(tmp_path / "d" / ".." / "d") == paths.path_key(tmp_path / "d")
    assert paths.path_key(tmp_path / "missing") == paths.path_key(tmp_path / "missing" / ".")
    if sys.platform == "win32":  # the platform's case: drive-letter and name case do not matter
        assert paths.path_key(tmp_path / "D") == paths.path_key(tmp_path / "d")


def test_path_key_drops_the_extended_length_prefix(monkeypatch):
    monkeypatch.setattr(paths, "_WINDOWS", True)
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: Path("\\\\?\\C:\\x"))
    assert paths.path_key(Path("anything")) == os.path.normcase("C:\\x")
    assert paths.plain_path("\\\\?\\UNC\\host\\share") == "\\\\host\\share"
    assert paths.plain_path("C:\\x") == "C:\\x"
    monkeypatch.setattr(paths, "_WINDOWS", False)
    assert paths.plain_path("\\\\?\\C:\\x") == "\\\\?\\C:\\x"  # a POSIX name is only a name


def test_path_key_of_an_ordinary_path_is_unchanged(tmp_path):
    assert paths.path_key(tmp_path) == os.path.normcase(str(tmp_path.resolve()))


def test_path_id_hashes_the_path_key(tmp_path):
    expected = hashlib.sha256(paths.path_key(tmp_path).encode("utf-8")).hexdigest()[:16]
    assert paths.path_id(tmp_path) == expected


def test_is_under_takes_the_directory_itself_and_what_is_inside(tmp_path):
    base = tmp_path / "data"
    (base / "sub").mkdir(parents=True)
    assert paths.is_under(base, base)
    assert paths.is_under(base / "sub" / "f.py", base)
    assert paths.is_under(base / "sub" / ".." / "sub", base)
    assert not paths.is_under(tmp_path / "data2" / "f.py", base)  # a name prefix is not a parent
    assert not paths.is_under(tmp_path, base)
    assert not paths.is_under(tmp_path / "other", base)


def test_key_within_compares_keys_without_touching_the_disk():
    sep = os.sep
    assert paths.key_within(f"a{sep}b", f"a{sep}b")
    assert paths.key_within(f"a{sep}b{sep}c", f"a{sep}b")
    assert not paths.key_within(f"a{sep}bc", f"a{sep}b")
    assert paths.key_within(f"{sep}x", sep)  # a filesystem root holds everything


def _set_new_env(monkeypatch, *, new, old):
    for name, value in ((NEW_DATA_ROOT_ENV, new), (OLD_DATA_ROOT_ENV, old)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def test_read_env_fails_when_only_the_old_name_is_set(monkeypatch):
    _set_new_env(monkeypatch, new=None, old="x")
    with pytest.raises(ValidationFailed) as info:
        paths.read_env(NEW_DATA_ROOT_ENV)
    message = str(info.value)
    assert message.startswith("renamed:")
    assert OLD_DATA_ROOT_ENV in message and NEW_DATA_ROOT_ENV in message


def test_read_env_treats_an_empty_new_name_as_unset(monkeypatch):
    _set_new_env(monkeypatch, new="", old="x")
    with pytest.raises(ValidationFailed, match="^renamed:"):
        paths.read_env(NEW_DATA_ROOT_ENV)


def test_read_env_prefers_the_new_name(monkeypatch):
    _set_new_env(monkeypatch, new="new", old="old")
    assert paths.read_env(NEW_DATA_ROOT_ENV) == "new"


def test_read_env_does_not_check_names_outside_the_table(monkeypatch):
    # an old name is no key of the table: it is read as it is and never against its new name
    _set_new_env(monkeypatch, new=None, old="x")
    assert paths.read_env(OLD_DATA_ROOT_ENV) == "x"
    monkeypatch.setenv(NEW_CONFIGS_ROOT_ENV, "y")
    monkeypatch.delenv(OLD_CONFIGS_ROOT_ENV, raising=False)
    assert paths.read_env(OLD_CONFIGS_ROOT_ENV) is None


def test_is_renamed_is_true_for_what_read_env_raises(monkeypatch):
    _set_new_env(monkeypatch, new=None, old="x")
    with pytest.raises(ValidationFailed) as info:
        paths.read_env(NEW_DATA_ROOT_ENV)
    assert paths.is_renamed(info.value)


@pytest.mark.parametrize(
    "error",
    [ValidationFailed("invalid: renamed: later"), RuntimeError("renamed: not ours"), OSError()],
)
def test_is_renamed_is_false_for_any_other_error(error):
    assert not paths.is_renamed(error)


def _env_read_sites(tree: ast.AST) -> list[tuple[int, str | None]]:
    """(line, the name read) for each ``os.environ.get`` / ``os.getenv`` / ``os.environ[...]``."""
    sites: list[tuple[int, str | None]] = []

    def first_name(node: ast.expr | None) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return node.id
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            func = node.func
            is_getenv = (
                func.attr == "getenv" and isinstance(func.value, ast.Name) and func.value.id == "os"
            )
            is_get = (
                func.attr == "get"
                and isinstance(func.value, ast.Attribute)
                and func.value.attr == "environ"
            )
            if (is_getenv or is_get) and node.args:
                sites.append((node.lineno, first_name(node.args[0])))
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "environ"
        ):
            sites.append((node.lineno, first_name(node.slice)))
    return sites


def _is_runtime_name(name: str | None) -> bool:
    return name is not None and (name.startswith("MLVERIFY_") or re.fullmatch(r"ENV_[A-Z_]+", name))


def test_every_runtime_reader_goes_through_read_env():
    src = Path(paths.__file__).resolve().parents[1]
    offenders = []
    for file in sorted(src.rglob("*.py")):
        tree = ast.parse(file.read_bytes())
        exempt: set[int] = set()
        if file.name == "paths.py" and file.parent.name == "core":
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "read_env":
                    exempt.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
        for line, name in _env_read_sites(tree):
            if _is_runtime_name(name) and line not in exempt:
                offenders.append(f"{file.relative_to(src)}:{line} {name}")
    assert offenders == []


def test_old_default_data_root_alone_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "default_data_root", lambda: tmp_path / NEW_DEFAULT)
    (tmp_path / OLD_DEFAULT).mkdir()
    _without_data_root_env(monkeypatch)
    with pytest.raises(ValidationFailed) as info:
        paths.resolve_data_root()
    message = str(info.value)
    assert message.startswith("renamed:")
    assert str(tmp_path / OLD_DEFAULT) in message and paths.ENV_DATA_ROOT in message


def test_new_default_data_root_wins_when_both_exist(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "default_data_root", lambda: tmp_path / NEW_DEFAULT)
    (tmp_path / OLD_DEFAULT).mkdir()
    (tmp_path / NEW_DEFAULT).mkdir()
    _without_data_root_env(monkeypatch)
    assert paths.resolve_data_root() == tmp_path / NEW_DEFAULT


def test_data_root_override_skips_the_check(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "default_data_root", lambda: tmp_path / NEW_DEFAULT)
    (tmp_path / OLD_DEFAULT).mkdir()
    assert paths.resolve_data_root(tmp_path / "x") == (tmp_path / "x").resolve()


def test_data_root_env_skips_the_default_check(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "default_data_root", lambda: tmp_path / NEW_DEFAULT)
    (tmp_path / OLD_DEFAULT).mkdir()
    monkeypatch.setattr(paths, "ENV_DATA_ROOT", NEW_DATA_ROOT_ENV)
    monkeypatch.setenv(NEW_DATA_ROOT_ENV, str(tmp_path / "env"))
    assert paths.resolve_data_root() == (tmp_path / "env").resolve()


def test_the_configs_ledger_path_says_what_it_is(tmp_path):
    dataset_paths = paths.DatasetPaths.resolve(
        "t", data_root=tmp_path / "d", configs_root=tmp_path / "c"
    )
    assert dataset_paths.configs_submissions_log == dataset_paths.config_dir / "submissions.jsonl"
    assert not hasattr(dataset_paths, "submissions_log")


@pytest.mark.parametrize(
    "name", ["a.", "x..", "CON", "nul", "Aux", "com1", "LPT9", "nul.txt", "con.tar.gz"]
)
def test_a_new_name_that_does_not_survive_windows_is_refused(name):
    with pytest.raises(ValidationFailed, match="^invalid name"):
        paths.validate_new_name(name)


@pytest.mark.parametrize("name", ["console", "com10", "nulls", "a.b", "lpt", "v1.0"])
def test_names_that_only_look_reserved_are_kept(name):
    paths.validate_new_name(name)


@pytest.mark.parametrize("name", ["aux", "NUL.txt", "v1.", "con.tar.gz", "LPT9"])
def test_an_existing_name_keeps_the_0_18_rule(name):
    # 0.18 accepted these; a record that holds one keeps loading (final review I-5)
    paths.validate_name(name)


def test_a_new_name_still_meets_the_0_18_rule():
    with pytest.raises(ValidationFailed, match="^invalid name"):
        paths.validate_new_name("a/b")
