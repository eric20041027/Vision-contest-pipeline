"""``--plugin``: import user modules (``projects/<contest>/...``) so they can register metrics
and converters.

This is the one extension point that lets a contest's official scorer or submission format live
outside ``src/mlverify`` (spec 2.1): the module registers itself at import time, and every command
that takes ``--plugin`` imports it before touching a registry.

A module Python cannot find is looked for once more in the current folder. ``python -m mlverify``
puts that folder on ``sys.path`` and the installed ``mlverify`` command does not, so without the
second look the same ``--plugin my_contest.metrics`` worked one way and not the other. The folder
goes after everything else on the path, so it never hides an installed module, and comes off
again when the second look fails too.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

from mlverify.core.errors import MLverifyError


def load_plugins(modules: list[str] | None) -> list[str]:
    """Import each module, returning the names actually imported."""
    loaded: list[str] = []
    for name in modules or []:
        _import(name)
        loaded.append(name)
    return loaded


def _import(name: str) -> None:
    try:
        importlib.import_module(name)
    except ModuleNotFoundError as e:
        if not _names_the_plugin(e, name) or _folder_on_path(Path.cwd()):
            raise _cannot_import(name, e) from e
        _import_from_the_current_folder(name)
    except Exception as e:  # noqa: BLE001 - surface the plugin's own error text
        raise _cannot_import(name, e) from e


def _import_from_the_current_folder(name: str) -> None:
    folder = str(Path.cwd())
    sys.path.append(folder)
    importlib.invalidate_caches()
    try:
        importlib.import_module(name)
    except Exception as e:  # noqa: BLE001 - surface the plugin's own error text
        if folder in sys.path:
            sys.path.remove(folder)
        error = _cannot_import(name, e)
        if isinstance(e, ModuleNotFoundError) and _names_the_plugin(e, name):
            note = f"also looked in the current folder, {folder}"
            taken = _taken_elsewhere(name, Path(folder).resolve())
            if taken is not None:
                note += f"; '{name.partition('.')[0]}' already comes from {taken}"
            error = MLverifyError(f"{error} ({note})")
        raise error from e


def _names_the_plugin(error: ModuleNotFoundError, name: str) -> bool:
    """The missing module is the plugin or a package it sits in, not something the plugin
    imports: a missing dependency is the plugin's own error and is reported as such."""
    missing = error.name
    return missing is not None and (name == missing or name.startswith(missing + "."))


def _taken_elsewhere(name: str, folder: Path) -> str | None:
    """Where the plugin's top package was already imported from, when that is not the current
    folder: the second look comes after it on ``sys.path``, so the folder's copy is never read
    (``python -m mlverify`` puts the folder first and would read it)."""
    top, dot, _ = name.partition(".")
    module = sys.modules.get(top) if dot else None
    origin = getattr(module, "__file__", None) or next(iter(getattr(module, "__path__", ())), None)
    if origin is None:
        return None
    where = Path(origin).resolve()
    where = where.parent if where.is_file() else where
    if where == folder or folder in where.parents:
        return None
    return str(where)


def _folder_on_path(folder: Path) -> bool:
    here = folder.resolve()
    return any(_is_folder(entry, here) for entry in sys.path)


def _is_folder(entry: object, folder: Path) -> bool:
    """Whether a ``sys.path`` entry names ``folder``; entries that are not folder names (bytes, a
    name the OS refuses) never do, and Python's import skips them too."""
    try:
        return Path(entry or ".").resolve() == folder  # type: ignore[arg-type]
    except (OSError, TypeError, ValueError):
        return False


def _cannot_import(name: str, error: BaseException) -> MLverifyError:
    return MLverifyError(f"cannot import plugin {name!r}: {type(error).__name__}: {error}")
