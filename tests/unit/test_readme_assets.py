"""The README images.

They have no background of their own, so each one exists twice: the light file, and a ``-dark``
file that GitHub shows on a dark page. The dark file is the light one with four colours swapped;
these tests fail when the two drift apart, when a README names only one of them, or when an image
draws anything but text and rules.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docs" / "assets" / "readme"
DARK_COLOURS = {
    "#14213D": "#E6EDF3",
    "#52607A": "#9AA4B2",
    "#1F5FBF": "#6EA8FE",
    "#D5DBE5": "#30363D",
}
THEMED_IMAGE = re.compile(
    r'<picture>\s*<source media="\(prefers-color-scheme: dark\)" srcset="(?P<dark>[^"]+)">\s*'
    r'<img src="(?P<light>[^"]+)"[^>]*>\s*</picture>'
)
DRAWN_WITH = {"svg", "title", "desc", "g", "text", "tspan", "path"}


def _light_files() -> list[Path]:
    return sorted(path for path in ASSETS.rglob("*.svg") if not path.stem.endswith("-dark"))


def test_every_image_has_a_dark_file_that_differs_only_in_colour() -> None:
    lights = _light_files()
    assert lights
    for light in lights:
        expected = light.read_text(encoding="utf-8")
        for colour, dark_colour in DARK_COLOURS.items():
            expected = expected.replace(colour, dark_colour)
        dark = light.with_name(f"{light.stem}-dark.svg")
        assert dark.read_text(encoding="utf-8") == expected, dark.relative_to(ROOT).as_posix()
    assert len(list(ASSETS.rglob("*-dark.svg"))) == len(lights)


@pytest.mark.parametrize("readme", ["README.md", "README.zh-TW.md"])
def test_a_readme_names_both_files_of_every_image(readme: str) -> None:
    text = (ROOT / readme).read_text(encoding="utf-8")
    images = list(THEMED_IMAGE.finditer(text))
    assert images
    assert len(images) == text.count("<img ")
    for image in images:
        light, dark = image["light"], image["dark"]
        assert dark == f"{light.removesuffix('.svg')}-dark.svg"
        assert (ROOT / light).is_file(), light
        assert (ROOT / dark).is_file(), dark


def test_the_images_draw_text_and_rules_only() -> None:
    """No background, box, gradient or filter: a rule is a stroked path with no fill."""
    for svg in sorted(ASSETS.rglob("*.svg")):
        name = svg.relative_to(ROOT).as_posix()
        elements = list(ET.parse(svg).getroot().iter())
        assert {element.tag.rpartition("}")[2] for element in elements} <= DRAWN_WITH, name
        for element in elements:
            if element.tag.endswith("}path"):
                assert element.get("stroke") and element.get("fill") is None, name
