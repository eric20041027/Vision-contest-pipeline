"""Old and new names as a test that must hold on both sides of the rename spells them.

The rename script (W6) rewrites the old project name to the new one in every test file but never
edits the legacy table (``core/legacy.py``). So a test never spells an old name: the code's own
name comes from the module constant that holds it, and the other name of the pair from the legacy
table, through ``other_name``. Before the rename the own name is the old one and the other is the
new one; after it, the reverse, and the same test still reads both.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path

from pydantic import BaseModel

from mlverify.core.legacy import FUSE_FRAMEWORKS, VERSION_FIELD_ALIASES
from mlverify.measure.runs import FUSE_FRAMEWORK

VERSION_KEYS: tuple[str, ...] = tuple(str(key) for key in VERSION_FIELD_ALIASES.choices)


def other_name(table: Mapping[str, str] | Collection[str], own: str) -> str:
    """The name ``own`` is paired with in a legacy table: in a mapping (``{new: old}``, or a
    symmetric one) the other side of ``own``'s pair, in a collection of the two spellings the one
    that is not ``own``. Fails when ``own`` is in no pair of the table."""
    if isinstance(table, Mapping):
        found = [table[own]] if own in table else [new for new, old in table.items() if old == own]
    else:
        assert own in table, f"{own!r} is not in {table!r}"
        found = [name for name in table if name != own]
    assert len(found) == 1, f"{own!r} has no single other name in {table!r}"
    return found[0]


def fuse_under_the_other_name(card_path: Path) -> None:
    """Rewrite the ``run.yaml`` ``fuse build`` wrote at ``card_path`` so its framework is the other
    spelling of ``FUSE_FRAMEWORK`` (as a card written on the other side of the rename has it)."""
    raw = card_path.read_bytes()
    own = FUSE_FRAMEWORK.encode("utf-8")
    other = other_name(FUSE_FRAMEWORKS, FUSE_FRAMEWORK).encode("utf-8")
    assert raw.count(b"framework: " + own) == 1, raw
    card_path.write_bytes(raw.replace(b"framework: " + own, b"framework: " + other))


def version_field(model: type[BaseModel]) -> str:
    """The name of ``model``'s version field: the key it dumps the version under."""
    (name,) = (
        name
        for name, field in model.model_fields.items()
        if field.validation_alias is VERSION_FIELD_ALIASES
    )
    return name


def written_version_key(record: Mapping[str, object]) -> str:
    """The version key ``record`` was written with, under either spelling."""
    (key,) = (key for key in record if key in VERSION_KEYS)
    return key


def as_written(
    dump: Mapping[str, object], model: type[BaseModel], written: Mapping[str, object]
) -> dict[str, object]:
    """``dump`` (of ``model``) with its version key spelled the way ``written`` spells it, keys in
    the dump's order: the one difference a dump of an old record may have from the record."""
    own, theirs = version_field(model), written_version_key(written)
    return {(theirs if key == own else key): value for key, value in dump.items()}
