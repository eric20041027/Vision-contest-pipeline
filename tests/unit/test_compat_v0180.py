"""The records 0.18.0 wrote still load (W4 plan, task 1; design spec §9 item 3).

The fixtures are literals in ``tests/compat_v0180.py``, which the rename leaves as they are. Every
test here holds on both sides of the rename and spells no old name: the version key a record was
written with is read from the record, the key the code dumps it under from the model, a record's
other values from the fixture text, and the other spelling of a name from the legacy table. Nothing
here writes an old record back.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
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
from legacy_names import VERSION_KEYS, as_written, version_field, written_version_key
from mlverify.artifact.authorization import AuthorizationDoc
from mlverify.artifact.schema import ArtifactManifest, SpecRecord
from mlverify.backup.schema import Manifest
from mlverify.code.roots import twin_name
from mlverify.code.schema import TraceDoc
from mlverify.core.legacy import ROOT_LABEL_TWINS
from mlverify.data.access.schema import AccessReceipt
from mlverify.data.source_audit import SourceAudit
from mlverify.fuse.schema import FuseRecord
from mlverify.measure.runs import is_fused, load_run
from mlverify.submit.schema import LedgerRow, Staged
from mlverify.train.schema import EnvSnapshot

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

# New names are spelled out (the rename leaves them as they are).
NEW_VERSION_KEY = "mlverify_version"
NEW_LABEL = "dist-mlverify"


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_load_as_written(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)

    # Act: a JSONL row is one line; every other record is a whole document
    loaded = model.model_validate(written)
    dump = loaded.model_dump(mode="json", by_alias=True)  # ``by_alias`` for the backup ``for``

    # Assert: 0.18.0 wrote the old version key, and a dump differs from the record in nothing but
    # the name of that key (none before the rename); the dump reads back as the same record
    assert written_version_key(written) != NEW_VERSION_KEY
    assert as_written(dump, model, written) == written
    assert model.model_validate(dump) == loaded
    assert model.model_validate_json(text) == loaded


def _renamed(written: dict[str, object]) -> dict[str, object]:
    old = written_version_key(written)
    return {(NEW_VERSION_KEY if k == old else k): v for k, v in written.items()}


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_load_under_the_new_name(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)
    renamed = _renamed(written)
    assert renamed != written

    # Act
    loaded = model.model_validate(renamed)

    # Assert
    version = written[written_version_key(written)]
    assert loaded.model_dump(mode="json")[version_field(model)] == version


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_with_both_names_are_refused(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = json.loads(text)
    both = {**written, NEW_VERSION_KEY: written[written_version_key(written)]}
    assert len(both) == len(written) + 1

    # Act
    with pytest.raises(ValidationError) as excinfo:
        model.model_validate(both)

    # Assert
    assert "extra_forbidden" in {e["type"] for e in excinfo.value.errors()}


@pytest.mark.parametrize("name", sorted(VERSIONED_0180))
def test_versioned_records_with_no_version_are_refused(name: str) -> None:
    # Arrange
    model, text = VERSIONED_0180[name]
    written = {k: v for k, v in json.loads(text).items() if k not in VERSION_KEYS}
    assert len(written) == len(json.loads(text)) - 1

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

    # Assert: the framework as 0.18.0 wrote it, read as a fused run, and the card left as it was
    assert card.source.framework == yaml.safe_load(FUSED_RUN_YAML_0180)["source"]["framework"]
    assert is_fused(card)
    assert card.predictions["valA"].format_in == "fuse:wbf"
    assert (card_dir / "run.yaml").read_bytes() == FUSED_RUN_YAML_0180.encode("utf-8")


def test_uploaded_row_loads() -> None:
    # Arrange
    assert UPLOADED_ROW_0180.count("\n") == 1

    # Act
    row = LedgerRow.model_validate_json(UPLOADED_ROW_0180)

    # Assert: the source as 0.18.0 wrote it
    assert row.event == "uploaded"
    assert row.source == json.loads(UPLOADED_ROW_0180)["source"]


def test_authorization_loads() -> None:
    # Act
    doc = AuthorizationDoc.model_validate_json(AUTHORIZATION_0180)

    # Assert: one claim names the editable root by the label 0.18.0 gave it, and the reader
    # matches that label to its other name
    (claim,) = (name for name in doc.claims if twin_name(name) is not None)
    assert claim.endswith(f".{ROOT_LABEL_TWINS[NEW_LABEL]}")
    twin = twin_name(claim)
    assert twin == claim.removesuffix(ROOT_LABEL_TWINS[NEW_LABEL]) + NEW_LABEL
    assert twin_name(twin) == claim
    assert doc.model_dump(mode="json") == json.loads(AUTHORIZATION_0180)
