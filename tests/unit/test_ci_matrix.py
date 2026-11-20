"""The CI matrix is a decision (spec 4.1); trimming it should fail a test, not pass silently."""

from __future__ import annotations

from pathlib import Path

import yaml

CI = Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"


def test_the_matrix_covers_the_floor_the_newest_and_windows_on_the_floor():
    job = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["test"]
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
