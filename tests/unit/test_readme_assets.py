"""The images under docs/assets/readme.

The README shows no images. These six files stay because the 1.0.0rc1 description on PyPI loads
them from the main branch (the substitutions in pyproject.toml rewrite relative image paths to
``raw.githubusercontent.com/.../main/``): deleting one breaks that published page. They can go once
1.0.0 is on PyPI and its description no longer refers to them.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docs" / "assets" / "readme"
LOADED_BY_THE_RC1_PYPI_PAGE = (
    "hero.svg",
    "section-01-see-it.svg",
    "section-02-agent.svg",
    "section-03-why.svg",
    "section-04-how.svg",
    "section-05-use.svg",
)
DRAWN_WITH = {"svg", "title", "text", "path"}


def test_the_images_the_rc1_pypi_page_loads_still_exist() -> None:
    for name in LOADED_BY_THE_RC1_PYPI_PAGE:
        assert (ASSETS / name).is_file(), name


def test_the_kept_images_draw_text_and_rules_only() -> None:
    """No background, box, gradient or filter: a rule is a stroked path with no fill."""
    assert sorted(path.name for path in ASSETS.rglob("*.svg")) == sorted(
        LOADED_BY_THE_RC1_PYPI_PAGE
    )
    for name in LOADED_BY_THE_RC1_PYPI_PAGE:
        elements = list(ET.parse(ASSETS / name).getroot().iter())
        assert {element.tag.rpartition("}")[2] for element in elements} <= DRAWN_WITH, name
        for element in elements:
            if element.tag.endswith("}path"):
                assert element.get("stroke") and element.get("fill") is None, name
