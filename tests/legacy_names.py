"""Old and new names as a test that must hold on both sides of the rename spells them.

The rename script (W6) rewrites the old project name to the new one in every test file but never
edits the legacy table (``core/legacy.py``). So a test never spells an old name: the code's own
name comes from the module constant that holds it, and the other name of the pair from the legacy
table. Before the rename the own name is the old one and the other is the new one; after it, the
reverse, and the same test still reads both.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel

from vcp.core.legacy import VERSION_FIELD_ALIASES

VERSION_KEYS: tuple[str, ...] = tuple(str(key) for key in VERSION_FIELD_ALIASES.choices)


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
