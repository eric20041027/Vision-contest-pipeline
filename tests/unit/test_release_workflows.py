"""Keep the package checks and trusted-publishing gates in place."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).parents[2] / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"
PUBLISH = WORKFLOWS / "publish.yml"


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _run_steps(job: dict) -> list[str]:
    return [step["run"] for step in job["steps"] if "run" in step]


def test_publish_runs_only_for_version_tags() -> None:
    # PyYAML's safe loader treats the unquoted workflow key `on` as True.
    assert _workflow(PUBLISH)[True] == {"push": {"tags": ["v*"]}}


def test_publish_grants_the_oidc_token_only_to_the_upload_job() -> None:
    publish = _workflow(PUBLISH)
    ci = _workflow(CI)
    assert publish["permissions"] == {"contents": "read"}
    assert publish["jobs"]["publish"]["permissions"] == {"id-token": "write"}

    other_jobs = [job for name, job in publish["jobs"].items() if name != "publish"]
    for scope in [ci, *ci["jobs"].values(), *other_jobs]:
        permissions = scope.get("permissions", {})
        assert permissions != "write-all"
        assert "id-token" not in permissions


def test_publish_waits_for_the_pypi_environment() -> None:
    job = _workflow(PUBLISH)["jobs"]["publish"]
    assert job["needs"] == "build"
    assert job["environment"]["name"] == "pypi"


def test_the_upload_action_is_pinned_to_a_commit() -> None:
    steps = _workflow(PUBLISH)["jobs"]["publish"]["steps"]
    (upload,) = [step for step in steps if step.get("uses", "").startswith("pypa/")]
    assert re.fullmatch(r"pypa/gh-action-pypi-publish@[0-9a-f]{40}", upload["uses"])
    assert "with" not in upload


def _steps(path: Path) -> list[dict]:
    return [step for job in _workflow(path)["jobs"].values() for step in job["steps"]]


def test_every_workflow_action_is_pinned_to_a_commit() -> None:
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        for step in _steps(workflow):
            if "uses" in step:
                assert re.search(r"@[0-9a-f]{40}$", step["uses"]), (workflow.name, step["uses"])


def test_no_checkout_leaves_its_token_in_the_workspace() -> None:
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        checkouts = [
            step
            for step in _steps(workflow)
            if step.get("uses", "").startswith("actions/checkout@")
        ]
        assert checkouts, workflow.name
        for step in checkouts:
            assert step.get("with", {}).get("persist-credentials") is False, workflow.name


def test_publish_build_disables_the_uv_cache() -> None:
    steps = _workflow(PUBLISH)["jobs"]["build"]["steps"]
    (setup_uv,) = [step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert setup_uv["with"]["enable-cache"] is False


def test_publish_jobs_have_timeouts() -> None:
    jobs = _workflow(PUBLISH)["jobs"]
    assert jobs["build"]["timeout-minutes"] == 20
    assert jobs["publish"]["timeout-minutes"] == 10


def test_publish_downloads_dist_into_the_upload_directory() -> None:
    steps = _workflow(PUBLISH)["jobs"]["publish"]["steps"]
    (download,) = [
        step for step in steps if step.get("uses", "").startswith("actions/download-artifact@")
    ]
    assert download["with"]["name"] == "dist"
    assert download["with"]["path"] == "dist/"


def test_no_workflow_reads_a_secret() -> None:
    for workflow in WORKFLOWS.glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        assert "secrets." not in text and "secrets[" not in text, workflow


def test_publish_refuses_before_the_rename_and_on_a_wrong_tag() -> None:
    runs = _run_steps(_workflow(PUBLISH)["jobs"]["build"])
    (check,) = [run for run in runs if "scripts/check_dist.py" in run]
    assert "--name mlverify" in check
    assert '--tag "$GITHUB_REF_NAME"' in check


def test_ci_installs_the_wheel_on_every_supported_python() -> None:
    job = _workflow(CI)["jobs"]["package"]
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}

    runs = _run_steps(job)
    assert any("uv build" in run for run in runs)
    (check,) = [run for run in runs if "scripts/check_dist.py dist" in run]
    assert sorted(re.findall(r"(?:^|\s)--smoke\s+(\S+)", check)) == ["3.11", "3.12", "3.13", "3.14"]
    assert any("twine@7.0.0 check --strict" in run for run in runs)
