import importlib.metadata
import re
import tomllib
from pathlib import Path

import mlverify
from mlverify.core.build import RELEASE_PATTERN, RELEASE_VERSION

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG_HEAD = re.compile(rf"^## \[({RELEASE_PATTERN})\]", re.M)
EXPECTED_CANDIDATE_VERSION = "1.0.0rc2"


def test_version_is_semver_and_single_sourced() -> None:
    """``__version__`` is the one declaration: pyproject reads it (hatchling dynamic version) and
    the installed distribution reports the same string."""
    assert RELEASE_VERSION.match(mlverify.__version__), mlverify.__version__
    doc = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" not in doc["project"]
    assert "readme" not in doc["project"]
    assert set(doc["project"]["dynamic"]) == {"version", "readme"}
    assert doc["tool"]["hatch"]["version"]["path"] == "src/mlverify/__init__.py"
    assert importlib.metadata.version("mlverify") == mlverify.__version__


def test_the_python_floor_is_3_11_and_there_is_no_cap():
    assert importlib.metadata.metadata("mlverify")["Requires-Python"] == ">=3.11"


def test_dev_group_pins_every_optional_extra():
    pyproject = ROOT / "pyproject.toml"
    doc = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    dev = set(doc["dependency-groups"]["dev"])
    for extra, pins in doc["project"]["optional-dependencies"].items():
        missing = [p for p in pins if p not in dev]
        assert not missing, f"extra {extra!r} pins {missing} are missing from the dev group"


def test_postgres_extra_is_explicitly_available_in_dev():
    doc = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    postgres = doc["project"]["optional-dependencies"]["postgres"]
    assert postgres == ["psycopg[binary]>=3.2,<4"]
    assert set(postgres) <= set(doc["dependency-groups"]["dev"])


def test_changelog_leads_with_the_current_version() -> None:
    """A bump is three edits that must agree: ``__version__``, the newest CHANGELOG entry, and the
    tag cut from that commit. The first two are checked here; the tag is the release step."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heads = CHANGELOG_HEAD.findall(text)
    assert heads, "CHANGELOG.md has no `## [X.Y.Z]` or `## [X.Y.ZrcN]` entry"
    assert heads[0] == mlverify.__version__, (
        f"newest CHANGELOG entry {heads[0]} != {mlverify.__version__}"
    )
    assert heads[0] == EXPECTED_CANDIDATE_VERSION


def test_changelog_head_matches_release_candidates_and_releases() -> None:
    text = "## [1.0.0rc1] - 2026-12-20\n## [0.18.0] - 2026-11-09\n"
    assert CHANGELOG_HEAD.findall(text) == ["1.0.0rc1", "0.18.0"]
