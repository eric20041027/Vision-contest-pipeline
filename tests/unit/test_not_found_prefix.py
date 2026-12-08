"""Every FAIL-class "... not found" refusal starts with ``not_found:``.

The VERDICT's ``reason=`` is what a caller branches on, so a missing file or record has to say
so with the word, not with prose that differs per call site. This reads the source instead of
triggering each site: a new message that forgets the word fails here, wherever it is added.
"""

import ast
from pathlib import Path

import pytest

import mlverify
from mlverify.core.errors import ValidationFailed
from mlverify.core.paths import DatasetPaths
from mlverify.fuse.build import load_record as load_fuse_record
from mlverify.fuse.recipes import load_recipe
from mlverify.measure.predictions import read_predictions
from mlverify.train.records import load_record as load_train_record

SRC = Path(mlverify.__file__).parent

# Not a missing mlverify file or record: the executable `train run` was asked to start. The 1.0 spec
# keeps this message as it is (appendix A, plan5:115).
KEPT = ("command not found:",)


def _literal(node: ast.expr) -> str | None:
    """The fixed text of a message: a string, or an f-string with its fields blanked."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}"
            for v in node.values
        )
    return None


def _unprefixed() -> list[str]:
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            call = node.exc
            name = call.func.id if isinstance(call.func, ast.Name) else ""
            if name != "ValidationFailed" or not call.args:
                continue
            text = _literal(call.args[0])
            if text is None or "not found" not in text:
                continue
            if text.startswith(("not_found:", *KEPT)):
                continue
            found.append(f"{path.relative_to(SRC).as_posix()}:{node.lineno}: {text[:50]}")
    return found


def test_every_not_found_failure_starts_with_the_reason_word():
    assert _unprefixed() == []


def test_the_scan_sees_a_message_without_the_word(tmp_path, monkeypatch):
    """The guard above is only worth something if it can fail."""
    (tmp_path / "bad.py").write_text(
        'def f(p):\n    raise ValidationFailed(f"thing not found: {p}")\n', encoding="utf-8"
    )
    monkeypatch.setattr("test_not_found_prefix.SRC", tmp_path)
    assert _unprefixed() == ["bad.py:2: thing not found: {}"]


def test_missing_records_fail_with_the_reason_word(roots, tmp_path):
    paths = DatasetPaths.resolve("tiny", data_root=roots.data, configs_root=roots.configs)
    with pytest.raises(ValidationFailed, match="^not_found: recipe not found") as seen:
        load_recipe(paths, "ghost")
    assert seen.value.fields == {"recipe": "ghost"}
    with pytest.raises(ValidationFailed, match="^not_found: fusion record not found") as seen:
        load_fuse_record(roots.data, "ghost")
    assert seen.value.fields == {"run": "ghost"}
    with pytest.raises(ValidationFailed, match="^not_found: training record not found") as seen:
        load_train_record(roots.data, "ghost")
    assert seen.value.fields == {"run": "ghost"}
    with pytest.raises(ValidationFailed, match="^not_found: prediction file not found"):
        read_predictions(tmp_path / "nope.jsonl")
