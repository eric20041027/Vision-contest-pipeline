"""The CI matrix is a decision (spec 4.1); trimming it should fail a test, not pass silently."""

from __future__ import annotations

from pathlib import Path

import yaml

CI = Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"


def _test_job() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["test"]


def test_the_matrix_covers_3_11_to_3_14_and_windows_on_3_11():
    job = _test_job()
    pairs = {(row["os"], str(row["python"])) for row in job["strategy"]["matrix"]["include"]}
    assert pairs == {
        ("ubuntu-latest", "3.11"),
        ("ubuntu-latest", "3.12"),
        ("ubuntu-latest", "3.13"),
        ("ubuntu-latest", "3.14"),
        ("windows-latest", "3.11"),
        ("windows-latest", "3.12"),
        ("windows-latest", "3.14"),
    }


def test_the_test_job_selects_python_in_one_place():
    job = _test_job()
    assert job["env"]["UV_PYTHON"] == "${{ matrix.python }}"
    runs = [step["run"] for step in job["steps"] if "run" in step]
    assert not any("--python" in run for run in runs)
    assert sum(run.startswith("uv ") for run in runs) >= 3
