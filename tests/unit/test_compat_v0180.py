"""The records vcp 0.18.0 wrote still load as written (W4 plan, task 1).

The fixtures are in ``tests/compat_v0180.py``; later tasks reuse them to show that the readers
accept the old names next to the new ones. That file holds literals only, so the models that read
the records are named here.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from compat_v0180 import (
    ACCESS_RECEIPT_0180,
    ARTIFACT_MANIFEST_0180,
    ARTIFACT_SPEC_0180,
    AUTHORIZATION_0180,
    BACKUP_MANIFEST_0180,
    CODE_TRACE_0180,
    ENV_SNAPSHOT_0180,
    FUSE_RECORD_0180,
    FUSED_RUN_YAML_0180,
    SOURCE_AUDIT_0180,
    STAGE_JSON_0180,
    UPLOADED_ROW_0180,
)
from vcp.artifact.authorization import AuthorizationDoc
from vcp.artifact.schema import ArtifactManifest, SpecRecord
from vcp.backup.schema import Manifest
from vcp.code.schema import TraceDoc
from vcp.data.access.schema import AccessReceipt
from vcp.data.source_audit import SourceAudit
from vcp.fuse.schema import FuseRecord
from vcp.measure.runs import load_run
from vcp.submit.schema import LedgerRow, Staged
from vcp.train.schema import EnvSnapshot

# the nine records that carry a version field, each with the model that reads it
VERSIONED_0180: dict[str, tuple[type[BaseModel], str]] = {
    "ARTIFACT_MANIFEST_0180": (ArtifactManifest, ARTIFACT_MANIFEST_0180),
    "ARTIFACT_SPEC_0180": (SpecRecord, ARTIFACT_SPEC_0180),
    "BACKUP_MANIFEST_0180": (Manifest, BACKUP_MANIFEST_0180),
    "ACCESS_RECEIPT_0180": (AccessReceipt, ACCESS_RECEIPT_0180),
    "FUSE_RECORD_0180": (FuseRecord, FUSE_RECORD_0180),
    "CODE_TRACE_0180": (TraceDoc, CODE_TRACE_0180),
    "SOURCE_AUDIT_0180": (SourceAudit, SOURCE_AUDIT_0180),
    "ENV_SNAPSHOT_0180": (EnvSnapshot, ENV_SNAPSHOT_0180),
    "STAGE_JSON_0180": (Staged, STAGE_JSON_0180),
}


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_load_as_written(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)

    # Act: a JSONL row is one line; every other record is a whole document
    loaded = model.model_validate(written)

    # Assert: reading and dumping it again changes nothing (``by_alias`` for the backup ``for``)
    assert loaded.model_dump(mode="json", by_alias=True) == written
    assert "vcp_version" in written
    assert model.model_validate_json(text) == loaded


def _renamed(written: dict[str, object]) -> dict[str, object]:
    return {("mlverify_version" if k == "vcp_version" else k): v for k, v in written.items()}


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_load_under_the_new_name(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)

    # Act
    loaded = model.model_validate(_renamed(written))

    # Assert
    assert loaded.model_dump(mode="json")["vcp_version"] == written["vcp_version"]


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_with_both_names_are_refused(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)
    both = {**written, "mlverify_version": written["vcp_version"]}

    # Act
    with pytest.raises(ValidationError) as excinfo:
        model.model_validate(both)

    # Assert
    assert "extra_forbidden" in {e["type"] for e in excinfo.value.errors()}


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_with_no_version_are_refused(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = {k: v for k, v in json.loads(text).items() if k != "vcp_version"}

    # Act
    with pytest.raises(ValidationError) as excinfo:
        model.model_validate(written)

    # Assert
    assert "missing" in {e["type"] for e in excinfo.value.errors()}


def test_fused_run_card_loads(tmp_path: Path) -> None:
    # Arrange
    card_dir = tmp_path / "runs" / "fused1"
    card_dir.mkdir(parents=True)
    (card_dir / "run.yaml").write_bytes(FUSED_RUN_YAML_0180.encode("utf-8"))

    # Act
    card = load_run(tmp_path, "fused1")

    # Assert
    assert card.source.framework == "vcp.fuse"
    assert card.predictions["valA"].format_in == "fuse:wbf"


def test_uploaded_row_loads() -> None:
    # Arrange
    assert UPLOADED_ROW_0180.count("\n") == 1

    # Act
    row = LedgerRow.model_validate_json(UPLOADED_ROW_0180)

    # Assert
    assert row.event == "uploaded"
    assert row.source == "vcp"


def test_authorization_loads() -> None:
    # Act
    doc = AuthorizationDoc.model_validate_json(AUTHORIZATION_0180)

    # Assert
    assert any(name.endswith(".dist-vcp") for name in doc.claims)
    assert doc.model_dump(mode="json") == json.loads(AUTHORIZATION_0180)
