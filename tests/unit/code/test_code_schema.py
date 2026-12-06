import json
import subprocess
import sys
from typing import get_args

import pytest
from pydantic import ValidationError

from compat_v0180 import CODE_TRACE_0180
from mlverify.code import schema
from mlverify.code.scan import RootKind as ScanRootKind
from mlverify.code.scan import ScanReason
from mlverify.code.snapshot import WriteReason
from mlverify.core.records import newer_format

# R8: the modules `mlverify.train.schema` / `mlverify.train.env` import must never import the
# training layer.
_LOW_LAYER = ["schema", "rules", "scan", "roots", "generated"]


@pytest.mark.parametrize("module", _LOW_LAYER)
def test_the_low_code_layer_never_imports_the_training_layer(module):
    src = (
        "import sys\n"
        f"import mlverify.code.{module}\n"
        "bad = sorted(m for m in sys.modules if (m + '.').startswith('mlverify.train.'))\n"
        "print(bad)\n"
        "sys.exit(1 if bad else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_the_schema_imports_nothing_of_mlverify_but_two_core_leaves():
    src = (
        "import sys\n"
        "before = set(sys.modules)\n"
        "import mlverify.code.schema\n"
        "new = sorted(m for m in set(sys.modules) - before if m.startswith('mlverify.'))\n"
        "print(new)\n"
        "ok = ['mlverify.code', 'mlverify.code.schema', 'mlverify.core', 'mlverify.core.legacy',"
        " 'mlverify.core.records']\n"
        "sys.exit(0 if new == ok else 1)\n"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_root_reason_is_a_scan_reason_or_a_write_reason():
    assert set(get_args(schema.RootReason)) == set(get_args(ScanReason)) | set(
        get_args(WriteReason)
    )


def test_the_root_kind_is_the_one_scan_uses():
    assert ScanRootKind is schema.RootKind
    assert set(get_args(schema.RootKind)) == {"git", "dir"}


def test_code_grades_rank_from_declared_up_to_traced():
    assert get_args(schema.CodeGrade) == ("declared", "commit", "snapshot", "traced")
    assert schema.CODE_RANK == {"declared": 0, "commit": 1, "snapshot": 2, "traced": 3}
    assert sorted(schema.CODE_RANK, key=schema.CODE_RANK.__getitem__) == list(
        get_args(schema.CodeGrade)
    )


def test_a_code_trace_with_schema_version_2_is_newer_format():
    doc = json.loads(CODE_TRACE_0180) | {"schema_version": 2}
    with pytest.raises(ValidationError) as ei:
        schema.TraceDoc.model_validate(doc)
    assert (newer_format(ei.value, "trace") or "").startswith(
        "newer_format: trace has schema_version 2"
    )
