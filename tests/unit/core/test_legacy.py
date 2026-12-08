"""The old-name / new-name table (W4 plan, task 2)."""

from __future__ import annotations

import ast
import fnmatch
import importlib
import logging
import os
from pathlib import Path

from helpers import clear_tool_env
from legacy_names import other_name
from mlverify.core import legacy

SRC = Path(__file__).resolve().parents[3] / "src" / "mlverify"

VERSIONED_CLASSES = {
    ("mlverify.artifact.schema", "ArtifactManifest"),
    ("mlverify.artifact.schema", "SpecRecord"),
    ("mlverify.backup.schema", "Manifest"),
    ("mlverify.data.access.schema", "AccessReceipt"),
    ("mlverify.fuse.schema", "FuseRecord"),
    ("mlverify.code.schema", "TraceDoc"),
    ("mlverify.data.source_audit", "SourceAudit"),
    ("mlverify.train.schema", "EnvSnapshot"),
    ("mlverify.submit.schema", "Staged"),
}


def _module_name(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    return ".".join(parts)


def _versioned_classes() -> dict[tuple[str, str], ast.expr | None]:
    found: dict[tuple[str, str], ast.expr | None] = {}
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "mlverify_version"
                ):
                    found[(_module_name(path), node.name)] = stmt.value
    return found


def test_legacy_imports_nothing_from_mlverify() -> None:
    # Arrange
    tree = ast.parse((SRC / "core" / "legacy.py").read_text(encoding="utf-8"))

    # Act
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")

    # Assert
    assert not [name for name in imported if name == "mlverify" or name.startswith("mlverify.")]


def _spelled_the_old_way(new: str) -> str:
    """``new`` with the new project name swapped for the old one (the new name is spelled out
    here, the old one is the legacy table's: the rename leaves both as they are)."""
    return new.replace("mlverify", legacy.DISTRIBUTION_RENAMED["mlverify"])


def test_every_pair_maps_a_new_name_to_an_old_one() -> None:
    # Act / Assert: each {new: old} pair differs in the project name and nothing else
    for table in (
        legacy.ENV_RENAMED,
        legacy.DATA_ROOT_RENAMED,
        legacy.DISTRIBUTION_RENAMED,
        legacy.PG_SCHEMA_RENAMED,
    ):
        for new, old in table.items():
            assert "mlverify" in new.lower() and "mlverify" not in old.lower()
            assert old.lower() == _spelled_the_old_way(new.lower())
    for key, twin in legacy.ROOT_LABEL_TWINS.items():
        assert legacy.ROOT_LABEL_TWINS[twin] == key
    # and each pair of spellings readers take is one old name and its new name
    for pair in (
        legacy.VERSION_FIELD_ALIASES.choices,
        legacy.ROOT_LABEL_TWINS,
        legacy.CODE_EXPORT_DIRS,
        legacy.FUSE_FRAMEWORKS,
        legacy.COMMAND_LOG_GLOBS,
        legacy.GRAPH_MARKERS,
    ):
        (new,) = (name for name in pair if "mlverify" in name)
        assert set(pair) == {new, _spelled_the_old_way(new)}, pair


def _names(table: dict[str, str]) -> set[str]:
    return {*table, *table.values()}


def _command_log_name(tmp_path: Path) -> str:
    """The name of the one command log file the writer opens."""
    from mlverify.core import log

    logger = logging.getLogger(log.__name__.split(".")[0])
    saved = (logger.level, logger.propagate, list(logger.handlers))
    try:
        log.setup_logging(tmp_path / "logs")
        (log_file,) = (p.name for p in (tmp_path / "logs").iterdir())
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        logger.setLevel(saved[0])
        logger.propagate = saved[1]
        for handler in saved[2]:
            logger.addHandler(handler)
    return log_file


def _writer_names(tmp_path: Path) -> dict[str, str]:
    """Every name the code writes under that has another spelling in the legacy table."""
    from mlverify.code import bundle, trace
    from mlverify.code.roots import canonical_name
    from mlverify.core import paths
    from mlverify.measure import runs
    from mlverify.provenance import postgres_schema, render_mermaid
    from mlverify.train import env, run, session

    return {
        "env data root": paths.ENV_DATA_ROOT,
        "env configs root": paths.ENV_CONFIGS_ROOT,
        "env run id": session.ENV_RUN_ID,
        "env attempt": session.ENV_ATTEMPT,
        "env code trace": trace.ENV_CODE_TRACE,
        "env seed": run.ENV_SEED,
        "distribution": env.TOOL_DISTRIBUTION,
        "pg schema": postgres_schema.SCHEMA_NAME,
        "data root": paths.default_data_root().name,
        "fuse framework": runs.FUSE_FRAMEWORK,
        "graph marker": render_mermaid.MARKER,
        "code export dir": bundle.MLVERIFY_CODE_DIR,
        "command log": _command_log_name(tmp_path),
        "root label": f"dist-{canonical_name(env.TOOL_DISTRIBUTION)}",
    }


def test_each_current_name_is_in_its_legacy_table(tmp_path) -> None:
    """Every legacy check looks the code's own name up in a table; a key that does not match the
    constant (a typo, or a rename that spelled it differently) would leave the check inert. So each
    constant is in its table, before the rename as the old name and after it as the new one."""
    # Act
    names = _writer_names(tmp_path)

    # Assert
    for label in (
        "env data root",
        "env configs root",
        "env run id",
        "env attempt",
        "env code trace",
        "env seed",
    ):
        assert names[label] in _names(legacy.ENV_RENAMED), label
    assert names["distribution"] in _names(legacy.DISTRIBUTION_RENAMED)
    assert names["pg schema"] in _names(legacy.PG_SCHEMA_RENAMED)
    assert names["data root"] in _names(legacy.DATA_ROOT_RENAMED)
    assert names["fuse framework"] in legacy.FUSE_FRAMEWORKS
    assert names["graph marker"] in legacy.GRAPH_MARKERS
    assert names["code export dir"] in legacy.CODE_EXPORT_DIRS
    assert any(
        fnmatch.fnmatchcase(names["command log"], glob) for glob in legacy.COMMAND_LOG_GLOBS
    ), names["command log"]
    assert names["root label"] in legacy.ROOT_LABEL_TWINS


def test_every_writer_name_carries_the_package_name_and_not_the_other(tmp_path) -> None:
    """A writer is on the side of the package it lives in: before the rename every name it writes
    under is the old one, after it every one is the new one. The test above takes either side, so
    it cannot tell that the rename script left a writer behind (a constant the substitution does
    not reach, such as the PostgreSQL lock key, which is a number); this one can."""
    # Arrange
    from mlverify.provenance import postgres_schema

    own = legacy.__name__.split(".")[0]
    other = other_name(legacy.DISTRIBUTION_RENAMED, own)
    lock = postgres_schema.WRITER_LOCK_KEY.to_bytes(8, "big").decode("ascii")

    # Act
    names = {**_writer_names(tmp_path), "pg writer lock": lock}

    # Assert
    for label, name in names.items():
        assert own in name.lower() and other not in name.lower(), (label, name)


def test_clear_tool_env_removes_both_spellings_of_a_tool_variable(monkeypatch) -> None:
    # Arrange: the machine sets a run id under both spellings
    from mlverify.core.paths import read_env
    from mlverify.train import session

    own = session.ENV_RUN_ID
    other = other_name(legacy.ENV_RENAMED, own)
    monkeypatch.setenv(own, "r1")
    monkeypatch.setenv(other, "r1")

    # Act
    clear_tool_env(monkeypatch)

    # Assert
    assert own not in os.environ and other not in os.environ
    assert read_env(own) is None


def test_every_version_field_takes_both_names() -> None:
    # Arrange
    declared = _versioned_classes()

    # Assert: exactly the nine records, each declared with the shared alias choices
    assert set(declared) == VERSIONED_CLASSES
    for (module, name), value in declared.items():
        assert value is not None, (module, name)
        assert ast.unparse(value) == "Field(validation_alias=VERSION_FIELD_ALIASES)", (
            module,
            name,
        )
        model = getattr(importlib.import_module(module), name)
        assert (
            model.model_fields["mlverify_version"].validation_alias is legacy.VERSION_FIELD_ALIASES
        )
