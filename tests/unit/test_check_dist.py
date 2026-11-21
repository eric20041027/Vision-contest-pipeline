"""Exercise the distribution checker with small archives and a fake smoke runner."""

import importlib.metadata
import importlib.util
import io
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

import vcp
from vcp.core.build import RELEASE_VERSION

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_dist", ROOT / "scripts" / "check_dist.py")
assert SPEC is not None and SPEC.loader is not None
check_dist = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check_dist
SPEC.loader.exec_module(check_dist)


@pytest.fixture
def project() -> check_dist.Project:
    """Use a distribution, package, and console script with distinct names."""
    return check_dist.Project(
        name="example-tool",
        version="0.18.0",
        requires_python=">=3.11",
        package="example_pkg",
        package_dir="src/example_pkg",
        scripts=("example",),
        package_files=frozenset({"example_pkg/__init__.py", "example_pkg/py.typed"}),
    )


def _write_wheel(
    tmp_path: Path,
    *,
    missing: str | None = None,
    extra: str | None = None,
    version: str = "0.18.0",
    requires_python: str = ">=3.11",
    script: str = "example",
) -> Path:
    """Write the wheel members that the checker inspects."""
    wheel = tmp_path / "example_tool-0.18.0-py3-none-any.whl"
    info = "example_tool-0.18.0.dist-info"
    files = {
        "example_pkg/__init__.py": "",
        "example_pkg/py.typed": "",
        f"{info}/METADATA": (
            "Metadata-Version: 2.4\n"
            "Name: example-tool\n"
            f"Version: {version}\n"
            f"Requires-Python: {requires_python}\n"
            "Description-Content-Type: text/markdown\n\n"
            "[Read more](https://example.com/docs)\n"
        ),
        f"{info}/entry_points.txt": f"[console_scripts]\n{script} = example_pkg:main\n",
    }
    if missing is not None:
        del files[missing]
    if extra is not None:
        files[extra] = ""
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content.encode("utf-8"))
    return wheel


def _write_sdist(tmp_path: Path, *, extra: str | None = None) -> Path:
    """Write an sdist with the minimum required members."""
    base = "example_tool-0.18.0"
    sdist = tmp_path / f"{base}.tar.gz"
    files = ["PKG-INFO", "pyproject.toml", "README.md", "LICENSE", "src/example_pkg/__init__.py"]
    if extra is not None:
        files.append(extra)
    with tarfile.open(sdist, "w:gz") as archive:
        for name in files:
            data = b"placeholder\n"
            member = tarfile.TarInfo(f"{base}/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return sdist


def test_relative_links_and_images_are_reported() -> None:
    """Report each relative target and accept absolute URLs and anchors."""
    problems = check_dist.long_description_problems('[a](docs/a.md) <img src="docs/h.svg">')
    assert len(problems) == 2
    assert any("docs/a.md" in problem for problem in problems)
    assert any("docs/h.svg" in problem for problem in problems)
    absolute = '[a](https://x/y) [b](#top) [c](mailto:x@y) <img src="https://x/h.svg">'
    assert check_dist.long_description_problems(absolute) == []


def test_a_matching_wheel_passes(tmp_path: Path, project: check_dist.Project) -> None:
    """Accept a normalized wheel name, matching metadata, and exact file set."""
    assert check_dist.wheel_problems(_write_wheel(tmp_path), project) == []


def test_a_wheel_missing_a_package_file_is_reported(
    tmp_path: Path, project: check_dist.Project
) -> None:
    """Identify a tracked package file that the wheel omitted."""
    missing = "example_pkg/py.typed"
    problems = check_dist.wheel_problems(_write_wheel(tmp_path, missing=missing), project)
    assert len(problems) == 1
    assert missing in problems[0]


@pytest.mark.parametrize("extra", ["example_pkg/untracked.py", "docs/x.md"])
def test_a_wheel_with_an_extra_file_is_reported(
    tmp_path: Path, project: check_dist.Project, extra: str
) -> None:
    """Identify unexpected files both inside and outside the package."""
    problems = check_dist.wheel_problems(_write_wheel(tmp_path, extra=extra), project)
    assert len(problems) == 1
    assert extra in problems[0]


@pytest.mark.parametrize(
    ("version", "requires_python", "field"),
    [("0.18.1", ">=3.11", "Version"), ("0.18.0", ">=3.12", "Requires-Python")],
)
def test_wheel_metadata_must_match_the_project(
    tmp_path: Path, project: check_dist.Project, version: str, requires_python: str, field: str
) -> None:
    """Report a mismatch in either the version or Python requirement."""
    wheel = _write_wheel(tmp_path, version=version, requires_python=requires_python)
    problems = check_dist.wheel_problems(wheel, project)
    assert len(problems) == 1
    assert field in problems[0]


def test_console_scripts_must_match_the_project(
    tmp_path: Path, project: check_dist.Project
) -> None:
    """Reject an entry point declared under a different console-script name."""
    wheel = _write_wheel(tmp_path, script="other")
    problems = check_dist.wheel_problems(wheel, project)
    assert any("console_scripts" in problem for problem in problems)


def test_an_sdist_with_docs_is_rejected(tmp_path: Path, project: check_dist.Project) -> None:
    """Reject an sdist member under a top-level directory outside the allow-list."""
    sdist = _write_sdist(tmp_path, extra="docs/x.md")
    problems = check_dist.sdist_problems(sdist, project)
    assert len(problems) == 1
    assert "docs/x.md" in problems[0]


def test_an_sdist_over_the_size_cap_is_rejected(
    tmp_path: Path, project: check_dist.Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce the byte cap on the compressed archive."""
    sdist = _write_sdist(tmp_path)
    monkeypatch.setattr(check_dist, "SDIST_MAX_BYTES", sdist.stat().st_size - 1)
    problems = check_dist.sdist_problems(sdist, project)
    assert len(problems) == 1
    assert "size" in problems[0]


def test_a_minimal_sdist_passes(tmp_path: Path, project: check_dist.Project) -> None:
    """Accept an sdist containing only the required members."""
    assert check_dist.sdist_problems(_write_sdist(tmp_path), project) == []


def test_publishing_refuses_another_distribution_name(project: check_dist.Project) -> None:
    """Require the requested publish name to match the configured name."""
    assert check_dist.release_problems(project, name=project.name, tag=None) == []
    assert check_dist.release_problems(project, name="mlverify", tag=None) == [
        "refusing to publish: the distribution is example-tool, not mlverify"
    ]


def test_the_tag_must_be_v_plus_the_version(project: check_dist.Project) -> None:
    """Accept the exact release tag and report both values for a mismatch."""
    assert check_dist.release_problems(project, name=None, tag="v0.18.0") == []
    for tag in ("0.18.0", "v0.18.1"):
        problems = check_dist.release_problems(project, name=None, tag=tag)
        assert len(problems) == 1
        assert repr(tag) in problems[0] and "v0.18.0" in problems[0]


def test_smoke_runs_help_and_version_outside_any_checkout(
    tmp_path: Path, project: check_dist.Project
) -> None:
    """Install the wheel and run both CLI probes from a fresh directory."""
    calls: list[tuple[list[str], Path]] = []

    def run(args: list[str], *, cwd: Path, **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record each command and return the release VERDICT on stderr."""
        calls.append((args, cwd))
        verdict = "VERDICT cmd=version status=OK version=0.18.0 build=0.18.0\n"
        return subprocess.CompletedProcess(args, 0, "", verdict if args[1] == "version" else "")

    wheel = _write_wheel(tmp_path)
    assert check_dist.smoke_problems(wheel, project, "3.11", run=run) == []
    venv, install, help_call, version = calls
    workdir = version[1]
    assert not workdir.is_relative_to(ROOT)
    bin_dir = workdir / "venv" / ("Scripts" if sys.platform == "win32" else "bin")
    suffix = ".exe" if sys.platform == "win32" else ""
    cli = str(bin_dir / f"example{suffix}")
    interpreter = str(bin_dir / f"python{suffix}")
    assert venv[0] == ["uv", "venv", "--python", "3.11", str(workdir / "venv")]
    assert install[0] == ["uv", "pip", "install", "--python", interpreter, str(wheel.resolve())]
    assert help_call[0] == [cli, "--help"]
    assert version[0] == [cli, "version", "--data-root", str(workdir / "data")]


def test_smoke_rejects_a_checkout_build_string(tmp_path: Path, project: check_dist.Project) -> None:
    """Reject a version VERDICT whose build carries a checkout commit."""

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Return a checkout build string for the version command."""
        verdict = f"VERDICT cmd=version status=OK version=0.18.0 build=0.18.0+g{'a' * 40}\n"
        return subprocess.CompletedProcess(args, 0, verdict if args[1] == "version" else "", "")

    problems = check_dist.smoke_problems(_write_wheel(tmp_path), project, "3.14", run=run)
    assert len(problems) == 1
    assert "build=0.18.0" in problems[0]


def test_the_real_project_is_read_from_pyproject() -> None:
    """Read the same name and version as the installed project, and include its marker."""
    doc = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    name = doc["project"]["name"]
    project = check_dist.load_project(ROOT)
    assert project.name == importlib.metadata.metadata(name)["Name"] == name
    assert project.version == importlib.metadata.version(name) == vcp.__version__
    assert RELEASE_VERSION.fullmatch(project.version)
    assert project.scripts == tuple(doc["project"]["scripts"])
    assert f"{project.package}/__init__.py" in project.package_files
    assert f"{project.package}/py.typed" in project.package_files


def test_the_pypi_readme_has_no_relative_targets() -> None:
    """Apply the configured substitutions and preserve the original anchors."""
    doc = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    hook = doc["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    rendered = readme
    for substitution in hook["substitutions"]:
        rendered = re.sub(substitution["pattern"], substitution["replacement"], rendered)
    anchors = re.compile(r"\]\(#[^)]+\)")
    assert check_dist.long_description_problems(rendered) == []
    assert anchors.findall(rendered) == anchors.findall(readme)
