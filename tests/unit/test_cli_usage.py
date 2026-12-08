"""A command line Click refuses still ends with a VERDICT line (iron rule 2), exit 2 as before."""

from __future__ import annotations

import subprocess
import sys

import pytest

import mlverify
from mlverify.cli import main

USAGE = 'VERDICT cmd=usage status=ABORT reason="usage: '


def _main(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[object, str, str]:
    with pytest.raises(SystemExit) as stop:
        main(list(args))
    out, err = capsys.readouterr()
    return stop.value.code, out, err


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def test_an_unknown_option_ends_with_a_usage_verdict_and_exit_2(capsys):
    code, out, err = _main(capsys, "eval", "status", "--datset", "x")
    assert code == 2
    assert _last_line(out).startswith(USAGE) and "--datset" in _last_line(out), out
    assert "No such option" in err
    assert out.count("VERDICT ") == 1 and "VERDICT " not in err


def test_a_missing_required_option_ends_with_a_usage_verdict(capsys):
    code, out, _ = _main(capsys, "eval", "status")
    assert code == 2
    assert _last_line(out).startswith(USAGE) and "--dataset" in _last_line(out), out


def test_an_unknown_command_ends_with_a_usage_verdict(capsys):
    code, out, _ = _main(capsys, "nosuch")
    assert code == 2
    assert _last_line(out).startswith(USAGE) and "nosuch" in _last_line(out), out


def test_a_value_of_the_wrong_type_ends_with_a_usage_verdict(capsys):
    code, out, _ = _main(capsys, "gc", "scan", "--min-mib", "many")
    assert code == 2
    assert _last_line(out).startswith(USAGE) and "--min-mib" in _last_line(out), out


def test_with_json_the_usage_verdict_goes_to_stderr(capsys):
    code, out, err = _main(capsys, "eval", "status", "--json", "--datset", "x")
    assert code == 2
    assert out.strip() == ""
    assert _last_line(err).startswith(USAGE), err


@pytest.mark.parametrize("args", [["--help"], ["eval", "--help"], ["eval"], []])
def test_help_and_bare_groups_print_no_verdict(capsys, args):
    code, out, err = _main(capsys, *args)
    assert "VERDICT" not in out + err
    assert "Usage:" in out + err
    assert code == (0 if "--help" in args else 2)


def test_an_ordinary_command_is_unchanged(capsys):
    code, out, _ = _main(capsys, "version")
    assert code == 0
    assert _last_line(out).startswith("VERDICT cmd=version status=OK"), out
    assert out.count("VERDICT ") == 1


def test_a_command_that_aborts_itself_prints_only_its_own_verdict(capsys, tmp_path):
    """Exit 2 from a command that ran (ABORT) is not a refused command line."""
    code, out, _ = _main(
        capsys, "eval", "status", "--dataset", "no such", "--data-root", str(tmp_path)
    )
    verdicts = [line for line in out.splitlines() if line.startswith("VERDICT ")]
    assert len(verdicts) == 1 and "cmd=eval.status" in verdicts[0], out
    assert code in (1, 2)


def test_the_module_entry_point_is_the_same_main():
    """``python -m <package>``: the real exit code and the two streams of a refused line."""
    r = subprocess.run(
        [sys.executable, "-m", mlverify.__name__, "eval", "status", "--datset", "x"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert r.returncode == 2, r
    assert _last_line(r.stdout).startswith(USAGE), r.stdout
    assert "No such option" in r.stderr and "VERDICT" not in r.stderr


def test_json_among_the_childs_own_arguments_does_not_move_the_usage_verdict(capsys):
    """After ``--`` the arguments are the training command's, not this command's."""
    code, out, err = _main(capsys, "train", "run", "--rnu", "x", "--", "python", "t.py", "--json")
    assert code == 2
    assert _last_line(out).startswith(USAGE) and "VERDICT " not in err


def test_a_data_root_that_cannot_be_resolved_prints_no_traceback(tmp_path):
    """The command log lives under the data root. When that cannot be resolved the command
    still fails with its VERDICT, and logging must not print the traceback through the logging
    module's last-resort handler."""
    code = (
        "import sys\n"
        f"import {mlverify.__name__}.cli_common as common\n"
        f"from {mlverify.__name__}.core.errors import ValidationFailed\n"
        "def refuse(override=None):\n"
        "    raise ValidationFailed('renamed: the data root moved')\n"
        "def body():\n"
        "    raise ValidationFailed('renamed: the data root moved')\n"
        "common.resolve_data_root = refuse\n"
        "try:\n"
        "    common.run_command('probe', False, None, body)\n"
        "except BaseException as stop:\n"
        "    sys.exit(getattr(stop, 'exit_code', 3))\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert r.returncode == 1, r
    assert _last_line(r.stdout).startswith("VERDICT cmd=probe status=FAIL"), r.stdout
    assert "Traceback" not in r.stderr and r.stderr.strip() == "", r.stderr
