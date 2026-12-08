"""The code must parse on the oldest Python the package claims to support."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import mlverify
from mlverify.train import env

FLOOR = (3, 11)
SRC = Path(mlverify.__file__).parent
PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def test_every_source_file_parses_on_the_floor():
    broken = []
    for path in sorted(SRC.rglob("*.py")):
        try:
            ast.parse(path.read_text(encoding="utf-8"), feature_version=FLOOR)
        except SyntaxError as e:
            broken.append(f"{path.relative_to(SRC).as_posix()}:{e.lineno}")
    assert broken == []


# ast.parse(feature_version=...) cannot see PEP 701 quote reuse inside f-strings, and ruff does
# not look inside string constants. tests/unit/train/test_env.py really runs the probe (3.11 in CI).
def test_the_env_probe_parses_on_3_11():
    assert ast.parse(env.PROBE, feature_version=FLOOR).body


def test_the_linter_targets_the_floor():
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    assert config["tool"]["ruff"]["target-version"] == "py311"
