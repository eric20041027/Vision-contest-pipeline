import pytest
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

import mlverify
from mlverify.core.records import newer_format, newer_format_message, supported_schema


class Rec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: int
    schema_version: int = 1

    @field_validator("schema_version")
    @classmethod
    def _schema(cls, value: int) -> int:
        return supported_schema(value)


def _error(data: dict) -> ValidationError:
    with pytest.raises(ValidationError) as info:
        Rec.model_validate(data)
    return info.value


def test_a_reader_without_a_model_says_the_same_sentence():
    msg = newer_format_message("history row", ["event 'x'"])
    assert msg.startswith("newer_format: history row has event 'x' that mlverify ")
    assert msg.endswith("a newer mlverify wrote it (upgrade this one), or it was edited by hand")


def test_an_unknown_field_is_newer_format():
    msg = newer_format(_error({"a": 1, "b": 2}), "ledger row")
    assert msg is not None
    assert msg.startswith("newer_format: ")
    assert "b" in msg
    assert mlverify.__version__ in msg


def test_a_higher_schema_version_is_newer_format():
    msg = newer_format(_error({"a": 1, "schema_version": 2}), "ledger row")
    assert msg is not None
    assert msg.startswith("newer_format: ")
    assert "schema_version 2" in msg


def test_a_lower_schema_version_is_not():
    assert newer_format(_error({"a": 1, "schema_version": 0}), "ledger row") is None


def test_a_missing_or_mistyped_field_is_not():
    assert newer_format(_error({}), "ledger row") is None
    assert newer_format(_error({"a": "x"}), "ledger row") is None


def test_an_unknown_field_wins_over_other_problems():
    msg = newer_format(_error({"b": 2}), "ledger row")
    assert msg is not None
    assert "b" in msg
    assert "(1 other problem(s))" in msg
