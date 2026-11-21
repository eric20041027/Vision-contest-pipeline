"""Check built distributions against the checkout before publishing them."""

import argparse
import configparser
import os
import re
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from email.parser import Parser
from functools import partial
from pathlib import Path, PurePosixPath

SDIST_MAX_BYTES = 5 * 1024 * 1024
SDIST_TOP_LEVEL = {
    "PKG-INFO",
    "pyproject.toml",
    ".gitignore",
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "src",
}
ALLOWED_TARGET_PREFIXES = ("https://", "http://", "#", "mailto:")
# The lookahead lets a linked image contribute both its own URL and the outer link URL.
MARKDOWN_LINK = re.compile(
    r"(?=(?:(?P<image>!)|(?<!!))\[(?:[^\[\]\r\n]|\[[^\[\]\r\n]*\])*\]\("
    r"[ \t]*(?P<target>[^\s)]*)(?=\s|\)))"
)
MARKDOWN_REFERENCE = re.compile(r"^\[[^\]\r\n]+\]:[ \t]*(\S+)", re.MULTILINE)
HTML_TAG = re.compile(r"""<([a-z][\w:-]*)(\s+(?:[^<>'"]|"[^"]*"|'[^']*')*)>""", re.IGNORECASE)
HTML_ATTRIBUTE = re.compile(r"""\s+([^\s=/"']+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|[^\s"']+))?""")


@dataclass(frozen=True)
class Project:
    """The project metadata and tracked package files a build must match."""

    name: str
    version: str
    requires_python: str
    package: str
    package_dir: str
    scripts: tuple[str, ...]
    package_files: frozenset[str]


def load_project(root: Path) -> Project:
    """Read the build inputs without importing the package."""
    doc = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    package_dir = PurePosixPath(doc["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"][0])
    init = root / package_dir / "__init__.py"
    version = re.search(
        r'^__version__[ \t]*=[ \t]*"([^"\r\n]+)"[ \t]*$',
        init.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if version is None:
        raise ValueError(f"no __version__ assignment in {init}")
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", package_dir.as_posix()],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    metadata = doc["project"]
    return Project(
        name=metadata["name"],
        version=version[1],
        requires_python=metadata["requires-python"],
        package=package_dir.name,
        package_dir=package_dir.as_posix(),
        scripts=tuple(metadata["scripts"]),
        package_files=frozenset(
            PurePosixPath(os.fsdecode(path)).relative_to(package_dir.parent).as_posix()
            for path in tracked.split(b"\0")
            if path
        ),
    )


def _description_targets(text: str) -> Iterator[tuple[str, str, bool]]:
    """Yield each target with its markup kind and whether it needs to render as an image."""
    for link in MARKDOWN_LINK.finditer(text):
        image = link["image"] is not None
        yield link["target"], "Markdown image" if image else "Markdown link", image
    for target in MARKDOWN_REFERENCE.findall(text):
        yield target, "Markdown reference", False
    for tag, attributes in HTML_TAG.findall(text):
        for attribute in HTML_ATTRIBUTE.finditer(attributes):
            name, double, single = attribute.groups()
            name = name.lower()
            value = double if double is not None else single
            if value is None or name not in {"src", "href", "srcset"}:
                continue
            if name == "srcset":
                for candidate in value.split(","):
                    parts = candidate.split(maxsplit=1)
                    if parts:
                        yield parts[0], "HTML srcset candidate", True
            else:
                yield value, f"HTML {name}", name == "src" and tag.lower() == "img"


def long_description_problems(text: str) -> list[str]:
    """List unsupported URL targets and GitHub blob pages used as images."""
    problems = []
    for target, kind, image in _description_targets(text):
        normalized = target.lower()
        if not normalized.startswith(ALLOWED_TARGET_PREFIXES):
            problems.append(f"unsupported {kind} target {target!r}")
        elif image and "github.com/" in normalized and "/blob/" in normalized:
            problems.append(f"{kind} target points to a GitHub blob page: {target!r}")
    return problems


def _distribution_stem(project: Project) -> str:
    """Return the normalized name and version used in distribution paths."""
    return f"{project.name.lower().replace('-', '_')}-{project.version}"


def _metadata_problems(text: str, project: Project) -> list[str]:
    """Compare the wheel metadata and inspect its rendered description."""
    metadata = Parser().parsestr(text)
    expected = {
        "Name": project.name,
        "Version": project.version,
        "Requires-Python": project.requires_python,
    }
    problems = [
        f"wheel METADATA {field}: expected {value!r}, got {metadata[field]!r}"
        for field, value in expected.items()
        if metadata[field] != value
    ]
    if not metadata.get("Description-Content-Type", "").startswith("text/markdown"):
        problems.append("wheel METADATA Description-Content-Type must start with text/markdown")
    description = metadata.get_payload()
    if isinstance(description, str) and description.strip():
        problems.extend(long_description_problems(description))
    else:
        problems.append("wheel METADATA has an empty long description")
    return problems


def _entry_point_problems(text: str, project: Project) -> list[str]:
    """Compare console-script names without folding case or expanding values."""
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",), default_section="")
    parser.optionxform = str
    parser.read_string(text, source="entry_points.txt")
    actual = set(parser["console_scripts"]) if parser.has_section("console_scripts") else set()
    if actual != set(project.scripts):
        return [f"wheel console_scripts: expected {sorted(project.scripts)}, got {sorted(actual)}"]
    return []


def wheel_problems(wheel: Path, project: Project) -> list[str]:
    """Check the wheel name, contents, metadata, and console scripts."""
    stem = _distribution_stem(project)
    info_prefix = f"{stem}.dist-info/"
    package_prefix = f"{project.package}/"
    filename_prefix = f"{stem}-"
    problems = []
    if not wheel.name.startswith(filename_prefix):
        problems.append(f"wheel filename {wheel.name!r} must start with {filename_prefix!r}")
    try:
        with zipfile.ZipFile(wheel) as archive:
            members = archive.namelist()
            package_files = {
                path
                for path in members
                if path.startswith(package_prefix) and not path.endswith("/")
            }
            missing = project.package_files - package_files
            extra = package_files - project.package_files
            problems.extend(f"wheel missing package file {path}" for path in sorted(missing))
            problems.extend(f"wheel unexpected package file {path}" for path in sorted(extra))
            problems.extend(
                f"wheel unexpected member {path}"
                for path in sorted(members)
                if not path.startswith((package_prefix, info_prefix))
            )
            for filename, inspect in (
                ("METADATA", _metadata_problems),
                ("entry_points.txt", _entry_point_problems),
            ):
                try:
                    text = archive.read(f"{info_prefix}{filename}").decode("utf-8")
                    problems.extend(inspect(text, project))
                except KeyError:
                    problems.append(f"wheel missing {info_prefix}{filename}")
                except (UnicodeError, configparser.Error) as exc:
                    problems.append(f"wheel invalid {filename}: {exc}")
    except (OSError, zipfile.BadZipFile) as exc:
        problems.append(f"could not read wheel {wheel.name}: {exc}")
    return problems


def sdist_problems(sdist: Path, project: Project) -> list[str]:
    """Check the sdist name, byte cap, and archive member paths."""
    stem = _distribution_stem(project)
    prefix = f"{stem}/"
    expected_filename = f"{stem}.tar.gz"
    problems = []
    if sdist.name != expected_filename:
        problems.append(f"sdist filename {sdist.name!r} must be {expected_filename!r}")
    files = set()
    try:
        size = sdist.stat().st_size
        if size > SDIST_MAX_BYTES:
            problems.append(f"sdist size {size} bytes exceeds the {SDIST_MAX_BYTES}-byte cap")
        with tarfile.open(sdist, "r:gz") as archive:
            for member in archive:
                if member.isdir() and member.name.rstrip("/") == stem:
                    continue
                if not member.name.startswith(prefix):
                    problems.append(f"sdist member {member.name!r} is outside {prefix}")
                    continue
                relative = member.name.removeprefix(prefix)
                if relative.partition("/")[0] not in SDIST_TOP_LEVEL:
                    problems.append(f"sdist unexpected member {relative}")
                if member.isfile():
                    files.add(relative)
    except (EOFError, OSError, tarfile.TarError) as exc:
        return [*problems, f"could not read sdist {sdist.name}: {exc}"]
    required = {
        "PKG-INFO",
        "pyproject.toml",
        "README.md",
        "LICENSE",
        f"{project.package_dir}/__init__.py",
    }
    problems.extend(f"sdist missing {path}" for path in sorted(required - files))
    return problems


def release_problems(project: Project, *, name: str | None, tag: str | None) -> list[str]:
    """Check the optional distribution name and tag required for publication."""
    problems = []
    if name is not None and project.name != name:
        problems.append(f"refusing to publish: the distribution is {project.name}, not {name}")
    expected_tag = f"v{project.version}"
    if tag is not None and tag != expected_tag:
        problems.append(f"release tag {tag!r} must be {expected_tag!r}")
    return problems


def smoke_problems(
    wheel: Path,
    project: Project,
    python: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    """Install into a temporary venv and run every console script from outside the checkout."""
    verdict = re.compile(
        rf"^VERDICT cmd=version status=OK(?=\s|$).* build={re.escape(project.version)}(?=\s|$)"
    )
    problems = []
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            workdir = Path(directory)
            venv = workdir / "venv"
            bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
            suffix = ".exe" if os.name == "nt" else ""
            interpreter = str(bin_dir / f"python{suffix}")
            wheel_path = str(wheel.resolve())
            invoke = partial(run, cwd=workdir, capture_output=True, text=True, check=False)
            setup = (
                ("uv venv", ["uv", "venv", "--python", python, str(venv)]),
                ("uv pip install", ["uv", "pip", "install", "--python", interpreter, wheel_path]),
            )
            for label, args in setup:
                result = invoke(args)
                if result.returncode:
                    detail = (result.stderr or result.stdout or "").strip()
                    message = f"Python {python}: {label} exited {result.returncode}"
                    return [f"{message}: {detail}" if detail else message]
            for script in project.scripts:
                command = str(bin_dir / f"{script}{suffix}")
                help_result = invoke([command, "--help"])
                if help_result.returncode:
                    problems.append(
                        f"Python {python}: {script} --help exited {help_result.returncode}"
                    )
                result = invoke([command, "version", "--data-root", str(workdir / "data")])
                if result.returncode:
                    problems.append(f"Python {python}: {script} version exited {result.returncode}")
                    continue
                output = f"{result.stdout or ''}\n{result.stderr or ''}"
                if not any(verdict.match(line) for line in output.splitlines()):
                    problems.append(
                        f"Python {python}: {script} version did not report an OK VERDICT "
                        f"with build={project.version}"
                    )
    except OSError as exc:
        problems.append(f"Python {python}: smoke check could not run: {exc}")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Check one wheel and one sdist, then report the result for CI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", metavar="DIST", type=Path)
    parser.add_argument("--name", help="distribution name required for publishing")
    parser.add_argument("--tag", help="release tag required for publishing")
    parser.add_argument("--smoke", metavar="PYTHON", action="append", default=[])
    args = parser.parse_args(argv)

    try:
        project = load_project(Path(__file__).resolve().parents[1])
    except (OSError, ValueError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        print(f"FAIL: could not read project: {' '.join(str(exc).splitlines())}")
        return 1

    wheels = sorted(path for path in args.dist.glob("*.whl") if path.is_file())
    sdists = sorted(path for path in args.dist.glob("*.tar.gz") if path.is_file())
    problems = []
    if len(wheels) == 1:
        problems.extend(wheel_problems(wheels[0], project))
    else:
        problems.append(f"expected one *.whl in {args.dist}, found {len(wheels)}")
    if len(sdists) == 1:
        problems.extend(sdist_problems(sdists[0], project))
    else:
        problems.append(f"expected one *.tar.gz in {args.dist}, found {len(sdists)}")
    problems.extend(release_problems(project, name=args.name, tag=args.tag))
    if not problems:
        for python in args.smoke:
            problems.extend(smoke_problems(wheels[0], project, python))
    if problems:
        for problem in problems:
            print(f"FAIL: {' '.join(problem.splitlines())}")
        return 1
    print(f"OK: {wheels[0].name} and {sdists[0].name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
