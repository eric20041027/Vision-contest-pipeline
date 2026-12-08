"""The public Python API that 1.0 promises, held against its listing in
``docs/reference/python-api.md``.

The listing records every promised name with its parameters (name, kind, whether required,
default), its fields and its Protocol members, but not type annotations, which read differently
across Python versions and are not promised. When this test fails, the public API changed: decide
in CHANGELOG whether the change is MAJOR or MINOR by the rules in the listing's own page, then
rewrite the listing with ``uv run python tests/unit/test_public_api.py --write``. What the test
cannot see (a parameter that is optional only together with another, what a callback is called
with) is written in that page's prose and stays a reviewer's job.
"""

from __future__ import annotations

import dataclasses
import difflib
import enum
import functools
import importlib
import inspect
import re
import sys
from pathlib import Path

from pydantic import BaseModel

LISTING = Path(__file__).resolve().parents[2] / "docs" / "reference" / "python-api.md"
BEGIN = "<!-- public-api:begin -->"
END = "<!-- public-api:end -->"
FENCE = "```"
REGENERATE = "uv run python tests/unit/test_public_api.py --write"

# The promised import paths, in the order the listing shows them. A name is promised at the path
# written here; the module that defines it is internal.
PUBLIC: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mlverify", ("__version__",)),
    (
        "mlverify.core.errors",
        (
            "MLverifyError",
            "ValidationFailed",
            "IntegrityError",
            "RegistryError",
            "PlanMismatchError",
            "SealedSubsetError",
            "InvariantError",
            "GuardrailError",
            "PlatformError",
            "PlatformTimeout",
            "AccessDeniedError",
        ),
    ),
    ("mlverify.core.time", ("utc_now", "stamp")),
    ("mlverify.train", ("Session", "MaterializedReader", "Record")),
    ("mlverify.train.schema", ("CheckpointRecord",)),
    ("mlverify.data.access.access", ("DatasetAccess",)),
    ("mlverify.data.evidence_ref", ("EvidenceRef",)),
    ("mlverify.data.materialize.manifest", ("ManifestRow",)),
    ("mlverify.artifact.writer", ("ArtifactWriter",)),
    ("mlverify.artifact.store", ("reuse",)),
    ("mlverify.artifact.schema", ("ArtifactSpec", "InputRef", "FileEntry", "ArtifactManifest")),
    ("mlverify.code.process", ("snapshot_inputs",)),
    ("mlverify.artifact.authorization", ("authorization_input",)),
    (
        "mlverify.data.schema",
        (
            "View",
            "Box",
            "Mask",
            "Labels",
            "Sample",
            "Category",
            "SourceInfo",
            "DatasetCard",
        ),
    ),
    ("mlverify.data.dataset", ("Dataset",)),
    ("mlverify.data.split", ("SubsetSpec", "SplitPlan")),
    ("mlverify.core.paths", ("DatasetPaths",)),
    # The six registries a `--plugin` module reaches. Tasks, importers, exporters, decoders,
    # audit checks and platforms are registered only by mlverify itself in 1.x.
    ("mlverify.measure.schema", ("PredBox", "PredMask", "Prediction", "MetricResult")),
    (
        "mlverify.measure.converters.base",
        (
            "Converter",
            "ConvertContext",
            "register_converter",
            "get_converter",
        ),
    ),
    ("mlverify.measure.metrics.base", ("Metric", "register_metric", "get_metric")),
    ("mlverify.measure.sigma", ("SigmaSpec", "SigmaContext", "register_sigma_method")),
    (
        "mlverify.fuse.fusers.base",
        (
            "Fuser",
            "FuseContext",
            "MemberPredictions",
            "register_fuser",
            "get_fuser",
        ),
    ),
    (
        "mlverify.submit.writers.base",
        (
            "Writer",
            "WriteContext",
            "WriteResult",
            "register_writer",
            "get_writer",
        ),
    ),
    ("mlverify.provenance.policy", ("ImpactPolicy", "register_impact_policy", "get_impact_policy")),
    ("mlverify.provenance.schema", ("SemanticEffect",)),
)

# Attributes that plain classes set on the instance and promise; the listing can only see them
# through this table, so the test checks the class source assigns each one.
INSTANCE_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "mlverify.core.errors.MLverifyError": ("location", "fields", "cli_warnings"),
    "mlverify.train.Session": ("run_id", "data_root"),
    "mlverify.train.MaterializedReader": ("card", "ids", "access"),
    "mlverify.data.access.access.DatasetAccess": ("card", "plan", "allowed", "roles", "purpose"),
    "mlverify.data.dataset.Dataset": ("card", "samples"),
    "mlverify.artifact.writer.ArtifactWriter": ("spec", "dir", "manifest"),
}
# Classes obtained through a classmethod; their ``__init__`` is internal.
CONSTRUCTED_BY: dict[str, str] = {
    "mlverify.train.Session": "current",
    "mlverify.data.access.access.DatasetAccess": "open",
    "mlverify.artifact.writer.ArtifactWriter": "create",
}
# Dunder methods that are part of how a class is used (``with``, ``for``, ``len``, ``[]``).
USED_DUNDERS = frozenset(
    {
        "__init__",
        "__enter__",
        "__exit__",
        "__iter__",
        "__len__",
        "__getitem__",
        "__contains__",
        "__call__",
    }
)
LITERAL_TYPES = (type(None), bool, int, float, str)


class _Shown:
    """Stands in for a default value so ``inspect.Signature`` prints our rendering of it."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


def _default(value: object) -> str:
    """A default as the listing shows it: literals and containers of literals in full (sets
    sorted, so the text does not depend on hash order), anything else as ``...``."""
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}"
    if isinstance(value, LITERAL_TYPES):
        return repr(value)
    if isinstance(value, (list, tuple)):
        items = ", ".join(_default(v) for v in value)
        if isinstance(value, list):
            return f"[{items}]"
        return f"({items},)" if len(value) == 1 else f"({items})"
    if isinstance(value, (set, frozenset)):
        items = ", ".join(sorted(_default(v) for v in value))
        return f"{type(value).__name__}({{{items}}})" if value else f"{type(value).__name__}()"
    if isinstance(value, dict):
        pairs = sorted(f"{_default(k)}: {_default(v)}" for k, v in value.items())
        return "{" + ", ".join(pairs) + "}"
    return "..."


def _factory_default(factory: object) -> str:
    """What a ``default_factory`` produces, rendered like any other default."""
    try:
        return _default(factory())  # type: ignore[operator]
    except TypeError:  # a pydantic factory that wants the validated data
        return "..."


def _signature(fn: object) -> str:
    sig = inspect.signature(fn)  # type: ignore[arg-type]
    empty = inspect.Parameter.empty
    params = [
        p.replace(
            annotation=empty,
            default=empty if p.default is empty else _Shown(_default(p.default)),
        )
        for p in sig.parameters.values()
    ]
    return str(sig.replace(parameters=params, return_annotation=inspect.Signature.empty))


def _kind(cls: type) -> str:
    if getattr(cls, "_is_protocol", False):
        return "protocol"
    if issubclass(cls, BaseModel):
        return "model"
    if dataclasses.is_dataclass(cls):
        return "frozen dataclass" if cls.__dataclass_params__.frozen else "dataclass"  # type: ignore[attr-defined]
    if issubclass(cls, enum.Enum):
        return "enum"
    if issubclass(cls, BaseException):
        return "exception"
    return "class"


def _fields(cls: type, kind: str) -> list[str]:
    if kind == "model":
        lines = []
        for name, info in cls.model_fields.items():  # type: ignore[attr-defined]
            if info.is_required():
                lines.append(f".{name}")
            elif info.default_factory is not None:
                lines.append(f".{name} = {_factory_default(info.default_factory)}")
            else:
                lines.append(f".{name} = {_default(info.default)}")
        return lines
    if kind.endswith("dataclass"):
        lines = []
        for f in dataclasses.fields(cls):  # type: ignore[arg-type]
            keyword = " [keyword-only]" if f.kw_only else ""
            if f.default is not dataclasses.MISSING:
                lines.append(f".{f.name} = {_default(f.default)}{keyword}")
            elif f.default_factory is not dataclasses.MISSING:
                lines.append(f".{f.name} = {_factory_default(f.default_factory)}{keyword}")
            else:
                lines.append(f".{f.name}{keyword}")
        return lines
    if kind == "enum":
        return [f".{m.name} = {m.value!r}" for m in cls]  # type: ignore[attr-defined]
    own = cls.__dict__
    annotated = [name for name in inspect.get_annotations(cls) if not name.startswith("_")]
    if kind == "protocol":
        # A class-level value on a Protocol never reaches a plugin that does not inherit from
        # it, so every Protocol attribute is one the plugin has to set itself.
        return [f".{name}" for name in annotated]
    lines = [
        f".{name} = {_default(own[name])}" if name in own else f".{name}" for name in annotated
    ]
    if kind == "exception" and "status" in own and "status" not in annotated:
        lines.append(f".status = {own['status']!r}")
    return lines


def _instance_attributes(path: str, cls: type) -> list[str]:
    names = INSTANCE_ATTRIBUTES.get(path, ())
    source = inspect.getsource(cls)
    for name in names:
        assert re.search(rf"self\.{name}\s*(:[^=\n]*)?=", source), f"{path} never sets .{name}"
    return [f".{name} [attribute]" for name in names]


def _methods(path: str, cls: type, kind: str) -> list[str]:
    lines = []
    for name, value in cls.__dict__.items():
        if name.startswith("_") and name not in USED_DUNDERS:
            continue
        if name == "__init__" and kind in {"model", "dataclass", "frozen dataclass", "protocol"}:
            continue
        if name == "__init__" and path in CONSTRUCTED_BY:
            lines.append(f".__init__ [internal: use .{CONSTRUCTED_BY[path]}()]")
            continue
        if isinstance(value, (property, functools.cached_property)):
            lines.append(f".{name} [property]")
        elif isinstance(value, classmethod):
            lines.append(f".{name}{_signature(value.__func__)} [classmethod]")
        elif isinstance(value, staticmethod):
            lines.append(f".{name}{_signature(value.__func__)} [staticmethod]")
        elif inspect.isfunction(value):
            lines.append(f".{name}{_signature(value)}")
    return lines


def _class(path: str, cls: type) -> list[str]:
    kind = _kind(cls)
    bases = [
        b.__name__
        for b in cls.__bases__
        if b.__module__.startswith("mlverify") and not b.__name__.startswith("_")
    ]
    head = f"class {path}" + (f"({', '.join(bases)})" if bases else "") + f"  [{kind}]"
    members = _fields(cls, kind) + _instance_attributes(path, cls) + _methods(path, cls, kind)
    return [head, *(f"    {line}" for line in members)]


def render() -> list[str]:
    """The listing as the code stands now."""
    lines: list[str] = []
    for module_name, names in PUBLIC:
        module = importlib.import_module(module_name)
        lines.append(f"# {module_name}")
        for name in names:
            obj = getattr(module, name)
            path = f"{module_name}.{name}"
            if inspect.isclass(obj):
                lines.extend(_class(path, obj))
            elif callable(obj):
                lines.append(f"def {path}{_signature(obj)}")
            else:
                lines.append(f"{path}: {type(obj).__name__}")
        lines.append("")
    return lines[:-1]


def listed() -> list[str]:
    """The listing as ``docs/reference/python-api.md`` promises it."""
    text = LISTING.read_text(encoding="utf-8")
    block = text.split(BEGIN, 1)[1].split(END, 1)[0].strip("\n")
    body = block.removeprefix(f"{FENCE}text\n").removesuffix(FENCE).rstrip("\n")
    return body.split("\n")


def write_listing() -> None:
    text = LISTING.read_text(encoding="utf-8")
    head, rest = text.split(BEGIN, 1)
    tail = rest.split(END, 1)[1]
    block = "\n".join([BEGIN, f"{FENCE}text", *render(), FENCE, END])
    LISTING.write_bytes((head + block + tail).encode("utf-8"))


def test_the_public_api_matches_its_listing() -> None:
    current, promised = render(), listed()
    diff = "\n".join(difflib.unified_diff(promised, current, "listing", "code", lineterm=""))
    assert current == promised, (
        "the public Python API changed. Decide in CHANGELOG whether this is MAJOR or MINOR by the"
        f" rules in {LISTING.name}, then rewrite the listing with `{REGENERATE}`:\n{diff}"
    )


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        raise SystemExit(f"usage: {REGENERATE}")
    write_listing()
    print(f"wrote {LISTING}")
