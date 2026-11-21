"""The old-name / new-name table (W4 plan, task 2)."""

from __future__ import annotations

import ast
import importlib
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


def test_every_pair_maps_a_new_name_to_an_old_one() -> None:
    # Act / Assert
    for table in (
        legacy.ENV_RENAMED,
        legacy.DATA_ROOT_RENAMED,
        legacy.DISTRIBUTION_RENAMED,
        legacy.PG_SCHEMA_RENAMED,
    ):
        for new, old in table.items():
            assert "mlverify" in new.lower()
            assert "vcp" in old.lower()
    for key, twin in legacy.ROOT_LABEL_TWINS.items():
        assert legacy.ROOT_LABEL_TWINS[twin] == key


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
