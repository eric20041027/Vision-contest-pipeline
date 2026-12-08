"""Wave 1c compatibility goldens (spec §8, §10.6): what 0.17 wrote still loads under 0.18, and a
record with no new content is written back byte for byte. The literals are in
``tests/compat_v0170.py``; later tasks add theirs there."""

import json

import pytest

from compat_v0170 import (
    ENV_JSON_0100,
    ENV_JSON_0170,
    RUN_YAML_0170,
    STAGE_JSON_0170_FILE,
    STAGE_JSON_0170_KERNEL,
    SUBMIT_YAML_0170,
    TRAIN_YAML_0170,
)
from legacy_names import as_written
from mlverify.core.config import dump_yaml_model, load_yaml_model
from mlverify.measure.schema import RunCard
from mlverify.submit.schema import PlatformProfile, Staged
from mlverify.train.schema import EnvSnapshot, TrainRecord


@pytest.mark.parametrize(
    ("name", "text", "model"),
    [("train.yaml", TRAIN_YAML_0170, TrainRecord), ("run.yaml", RUN_YAML_0170, RunCard)],
)
def test_a_0170_train_yaml_and_run_yaml_keep_their_bytes(tmp_path, name, text, model):
    source = tmp_path / "in" / name
    source.parent.mkdir()
    source.write_bytes(text.encode("utf-8"))  # bytes, not write_text: no CRLF on Windows
    loaded = load_yaml_model(source, model)
    written = tmp_path / "out" / name
    written.parent.mkdir()
    dump_yaml_model(loaded, written)
    assert written.read_bytes() == text.encode("utf-8")


@pytest.mark.parametrize("text", [ENV_JSON_0170, ENV_JSON_0100], ids=["0.17", "0.10"])
def test_old_env_json_still_loads(text):
    snap = EnvSnapshot.model_validate_json(text)
    assert snap.git is not None and snap.git.commit.startswith("6f867fe")


def test_a_0170_submit_yaml_keeps_its_bytes(tmp_path):
    """A profile without ``require_code`` loads and is written back as it was: the default is
    never written (spec §4.7), so ``mlverify submit init`` still writes what 0.17 reads."""
    source = tmp_path / "in" / "submit.yaml"
    source.parent.mkdir()
    source.write_bytes(SUBMIT_YAML_0170.encode("utf-8"))
    profile = load_yaml_model(source, PlatformProfile)
    written = tmp_path / "out" / "submit.yaml"
    written.parent.mkdir()
    dump_yaml_model(profile, written)
    assert written.read_bytes() == SUBMIT_YAML_0170.encode("utf-8")


@pytest.mark.parametrize(
    "text", [STAGE_JSON_0170_FILE, STAGE_JSON_0170_KERNEL], ids=["file", "kernel"]
)
def test_a_0170_stage_json_keeps_its_bytes(text):
    """A ``stage.json`` without ``code`` / ``code_snapshot`` loads, and the serializer ``stage``
    writes it with (the two keys are left out when they are None) gives the same text back but for
    the name of the version key: the current one, which after the rename is not the one 0.17
    wrote. Renamed back, the bytes are the record's; the dump reads back as the same record."""
    staged = Staged.model_validate_json(text)
    dump = staged.model_dump(mode="json")
    as_0170 = as_written(dump, Staged, json.loads(text))
    assert json.dumps(as_0170, ensure_ascii=False, indent=2) + "\n" == text
    assert Staged.model_validate(dump) == staged
