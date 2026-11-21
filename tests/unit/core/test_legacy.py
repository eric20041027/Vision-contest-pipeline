"""The old-name / new-name table (W4 plan, task 2)."""

from __future__ import annotations

import ast
import fnmatch
import importlib
import logging
from pathlib import Path

from vcp.core import legacy

SRC = Path(__file__).resolve().parents[3] / "src" / "vcp"

VERSIONED_CLASSES = {
    ("vcp.artifact.schema", "ArtifactManifest"),
    ("vcp.artifact.schema", "SpecRecord"),
    ("vcp.backup.schema", "Manifest"),
    ("vcp.data.access.schema", "AccessReceipt"),
    ("vcp.fuse.schema", "FuseRecord"),
    ("vcp.code.schema", "TraceDoc"),
    ("vcp.data.source_audit", "SourceAudit"),
    ("vcp.train.schema", "EnvSnapshot"),
    ("vcp.submit.schema", "Staged"),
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
                    and stmt.target.id == "vcp_version"
                ):
                    found[(_module_name(path), node.name)] = stmt.value
    return found


def test_legacy_imports_nothing_from_vcp() -> None:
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
    assert not [name for name in imported if name == "vcp" or name.startswith("vcp.")]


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


def test_each_current_name_is_in_its_legacy_table(tmp_path) -> None:
    """Every legacy check looks the code's own name up in a table; a key that does not match the
    constant (a typo, or a rename that spelled it differently) would leave the check inert. So each
    constant is in its table, before the rename as the old name and after it as the new one."""
    # Arrange
    from vcp.code import bundle, trace
    from vcp.code.roots import canonical_name
    from vcp.core import log, paths
    from vcp.measure import runs
    from vcp.provenance import postgres_schema, render_mermaid
    from vcp.train import env, session

    # Act: the one command log file the writer opens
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

    # Assert
    for name in (
        paths.ENV_DATA_ROOT,
        paths.ENV_CONFIGS_ROOT,
        session.ENV_RUN_ID,
        session.ENV_ATTEMPT,
        trace.ENV_CODE_TRACE,
    ):
        assert name in _names(legacy.ENV_RENAMED), name
    assert env.TOOL_DISTRIBUTION in _names(legacy.DISTRIBUTION_RENAMED)
    assert postgres_schema.SCHEMA_NAME in _names(legacy.PG_SCHEMA_RENAMED)
    assert paths.default_data_root().name in _names(legacy.DATA_ROOT_RENAMED)
    assert runs.FUSE_FRAMEWORK in legacy.FUSE_FRAMEWORKS
    assert render_mermaid.MARKER in legacy.GRAPH_MARKERS
    assert bundle.VCP_CODE_DIR in legacy.CODE_EXPORT_DIRS
    assert any(fnmatch.fnmatchcase(log_file, glob) for glob in legacy.COMMAND_LOG_GLOBS), log_file
    assert f"dist-{canonical_name(env.TOOL_DISTRIBUTION)}" in legacy.ROOT_LABEL_TWINS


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
        assert model.model_fields["vcp_version"].validation_alias is legacy.VERSION_FIELD_ALIASES
