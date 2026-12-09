"""One reason word, one status.

A failure's ``reason=`` often starts with ``<word>:``, and scripts branch on that word. 1.0 promises
a word always maps to the same VERDICT status, so this test scans the source for every constructor
call of an error class from ``mlverify.core.errors`` (in a ``raise`` or returned from a helper) and
fails when one word appears under classes of different status.

What counts as a word, in the call's first argument:

- a string or f-string that starts ``word:``;
- an f-string that starts ``{CONSTANT}:``, the constant being a module-level string in the same
  module or imported from another ``mlverify`` module;
- ``a + b`` is read by its left side; ``x or y`` (the ``newer_format(...) or "bad ...: ..."``
  shape) is read by its last operand, and the word ``newer_format`` also counts when the enclosing
  function calls ``newer_format``.

Calls whose class is not a plain name from the errors module, or whose first argument is built some
other way, have no word and are skipped (counted in ``Scan.skipped``).
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import mlverify
import mlverify.core.errors as errors_module

SRC = Path(mlverify.__file__).resolve().parent
WORD = re.compile(r"^([a-z][a-z0-9_]*):")
ERROR_STATUS = {
    name: cls.status
    for name, cls in vars(errors_module).items()
    if isinstance(cls, type) and issubclass(cls, errors_module.MLverifyError)
}


@dataclass
class Scan:
    words: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    sites: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    calls: int = 0
    with_word: int = 0
    via_constant: set[str] = field(default_factory=set)
    skipped: int = 0


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _string_constants(tree: ast.Module) -> dict[str, str]:
    out = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            out[node.targets[0].id] = node.value.value
    return out


def _imports(tree: ast.Module, module: str, is_package: bool) -> dict[str, tuple[str, str]]:
    """Local name -> (module, name) for every ``from X import name`` in the file."""
    out = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        base = node.module or ""
        if node.level:
            pkg = module.split(".")
            pkg = pkg if is_package else pkg[:-1]
            pkg = pkg[: len(pkg) - (node.level - 1)]
            base = ".".join([*pkg, *([base] if base else [])])
        for alias in node.names:
            out[alias.asname or alias.name] = (base, alias.name)
    return out


def _enclosing_functions(tree: ast.Module) -> dict[int, ast.AST | None]:
    """id(call node) -> the innermost function that contains it (None at module level)."""
    out: dict[int, ast.AST | None] = {}

    def walk(node: ast.AST, fn: ast.AST | None) -> None:
        for child in ast.iter_child_nodes(node):
            inner = child if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else fn
            if isinstance(child, ast.Call):
                out[id(child)] = fn
            walk(child, inner)

    walk(tree, None)
    return out


def _calls_newer_format(fn: ast.AST | None) -> bool:
    if fn is None:
        return False
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Name) and f.id == "newer_format") or (
                isinstance(f, ast.Attribute) and f.attr == "newer_format"
            ):
                return True
    return False


class _Resolver:
    def __init__(self) -> None:
        self.constants: dict[str, dict[str, str]] = {}
        self.imports: dict[str, dict[str, tuple[str, str]]] = {}

    def constant(self, module: str, name: str) -> str | None:
        local = self.constants[module].get(name)
        if local is not None:
            return local
        origin = self.imports[module].get(name)
        if origin and origin[0] in self.constants:
            return self.constants[origin[0]].get(origin[1])
        return None

    def head(self, module: str, node: ast.expr) -> tuple[str | None, bool]:
        """(leading text, True when it came through a constant)."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, False
        if isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            if isinstance(first, ast.Constant):
                return str(first.value), False
            if (
                isinstance(first, ast.FormattedValue)
                and isinstance(first.value, ast.Name)
                and len(node.values) > 1
                and isinstance(node.values[1], ast.Constant)
                and str(node.values[1].value).startswith(":")
            ):
                value = self.constant(module, first.value.id)
                if value is not None:
                    return value + str(node.values[1].value), True
            return None, False
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.head(module, node.left)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            return self.head(module, node.values[-1])
        return None, False


def scan() -> Scan:
    result = Scan()
    parsed = {}
    for path in sorted(SRC.rglob("*.py")):
        module = _module_name(path)
        tree = ast.parse(path.read_bytes())
        parsed[module] = (path, tree)
    resolver = _Resolver()
    for module, (path, tree) in parsed.items():
        resolver.constants[module] = _string_constants(tree)
        resolver.imports[module] = _imports(tree, module, path.name == "__init__.py")
    for module, (path, tree) in parsed.items():
        enclosing = _enclosing_functions(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            status = ERROR_STATUS.get(node.func.id)
            if status is None:
                continue
            result.calls += 1
            site = f"{path.relative_to(SRC.parent).as_posix()}:{node.lineno} {node.func.id}"
            found: list[tuple[str, bool]] = []
            if node.args:
                text, via_constant = resolver.head(module, node.args[0])
                match = WORD.match(text) if text else None
                if match:
                    found.append((match.group(1), via_constant))
                is_or = isinstance(node.args[0], ast.BoolOp)
                if is_or and _calls_newer_format(enclosing.get(id(node))):
                    found.append(("newer_format", False))
            if not found:
                result.skipped += 1
                continue
            result.with_word += 1
            for word, via_constant in found:
                result.words[word].add(status)
                result.sites[word].append(f"{site} ({status})")
                if via_constant:
                    result.via_constant.add(word)
    return result


# -- reasons a command returns in its result ---------------------------------------------------
#
# A command that reports a FAIL as its own result (``artifact verify``, ``code verify``,
# ``backup verify``, a failed ``train run`` attempt) or the usage line puts a reason in its fields
# instead of raising. Such a word has no error class, so its status comes from this table, read
# from the command code that sets the status. A new returned word fails the test until it is here.
RETURNED_STATUS = {
    "bad_stamps": "FAIL",  # backup verify (cli_backup.py: OK if res.ok else FAIL)
    "child_disk_full": "FAIL",  # train run, a failed attempt (cli_train.py: failed -> FAIL)
    "child_low_disk": "FAIL",  # train run, a failed attempt
    "drift": "FAIL",  # backup verify
    "extra": "FAIL",  # artifact verify (cli_artifact.py: FAIL if res.failed)
    "manifest_incomplete": "FAIL",  # backup verify
    "mismatch": "FAIL",  # artifact verify, code verify, backup verify
    "missing": "FAIL",  # artifact verify, code verify, backup verify
    "usage": "ABORT",  # the usage line (cli.py: Verdict(cmd="usage", status="ABORT"))
}
REASON_WORDS_MODULE = "mlverify.backup.verify"  # its REASONS tuple holds bare words


def _module_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _returned_heads(
    resolver: _Resolver, module: str, functions: dict[str, ast.FunctionDef], node: ast.expr
) -> list[str]:
    """Leading texts of a reason value: the value itself, or what a module-level function of the
    same module returns when the value is a call to it."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in functions:
        out = []
        for ret in ast.walk(functions[node.func.id]):
            if isinstance(ret, ast.Return) and ret.value is not None:
                text, _ = resolver.head(module, ret.value)
                if text is not None:
                    out.append(text)
        return out
    text, _ = resolver.head(module, node)
    return [] if text is None else [text]


def _reason_values(tree: ast.Module) -> list[ast.expr]:
    """Values given to a ``reason`` key (``x["reason"] = v``, ``{"reason": v}``) or passed as
    ``reason=v`` to anything that is not an error class."""
    out: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.slice, ast.Constant)
                    and target.slice.value == "reason"
                ):
                    out.append(node.value)
        elif isinstance(node, ast.Dict):
            out += [
                v
                for k, v in zip(node.keys, node.values, strict=True)
                if isinstance(k, ast.Constant) and k.value == "reason"
            ]
        elif isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if name in ERROR_STATUS:
                continue
            out += [kw.value for kw in node.keywords if kw.arg == "reason"]
    return out


def _bare_reasons(tree: ast.Module) -> list[str]:
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "REASONS" for t in node.targets)
            and isinstance(node.value, ast.Tuple)
        ):
            return [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
    return []


def scan_returned() -> dict[str, list[str]]:
    """Returned reason word -> the sites that return it."""
    resolver = _Resolver()
    parsed = {}
    for path in sorted(SRC.rglob("*.py")):
        module = _module_name(path)
        tree = ast.parse(path.read_bytes())
        parsed[module] = (path, tree)
        resolver.constants[module] = _string_constants(tree)
        resolver.imports[module] = _imports(tree, module, path.name == "__init__.py")
    out: dict[str, list[str]] = defaultdict(list)
    for module, (path, tree) in parsed.items():
        rel = path.relative_to(SRC.parent).as_posix()
        functions = _module_functions(tree)
        for value in _reason_values(tree):
            for text in _returned_heads(resolver, module, functions, value):
                match = WORD.match(text)
                if match:
                    out[match.group(1)].append(f"{rel}:{value.lineno}")
        if module == REASON_WORDS_MODULE:
            for word in _bare_reasons(tree):
                out[word].append(f"{rel} REASONS")
    return out


def test_every_returned_reason_word_is_in_the_table():
    found = scan_returned()
    unknown = {w: sites for w, sites in found.items() if w not in RETURNED_STATUS}
    assert not unknown, f"a returned reason word needs its status in RETURNED_STATUS: {unknown}"


def test_every_table_entry_is_still_returned():
    found = scan_returned()
    stale = sorted(set(RETURNED_STATUS) - set(found))
    assert not stale, f"RETURNED_STATUS names words no command returns any more: {stale}"


def test_a_returned_word_has_the_status_it_is_raised_with():
    raised = scan().words
    clashes = {
        word: (sorted(raised[word]), status)
        for word, status in RETURNED_STATUS.items()
        if word in raised and raised[word] != {status}
    }
    assert not clashes, f"raised statuses vs returned status: {clashes}"


def test_the_disk_words_say_who_stopped():
    """``low_disk`` / ``disk_full`` are mlverify stopping itself (raised, ABORT); what a failed
    training command says about the disk is ``child_low_disk`` / ``child_disk_full`` (returned,
    FAIL)."""
    raised, returned = scan().words, scan_returned()
    assert raised["low_disk"] == {"ABORT"} and raised["disk_full"] == {"ABORT"}
    assert "low_disk" not in returned and "disk_full" not in returned
    assert {"child_low_disk", "child_disk_full"} <= set(returned)
    assert "child_low_disk" not in raised and "child_disk_full" not in raised


def test_every_reason_word_has_one_status():
    found = scan()
    clashes = {w: s for w, s in found.words.items() if len(s) > 1}
    report = "\n".join(
        f"{word}: {sorted(statuses)}\n  " + "\n  ".join(found.sites[word])
        for word, statuses in sorted(clashes.items())
    )
    assert not clashes, f"a reason word must keep one status:\n{report}"


def test_the_scan_resolves_words_built_from_a_constant():
    found = scan()
    assert found.calls > 500 and found.with_word > 300
    assert found.via_constant, "no word was resolved through a constant: the scan is blind to them"


def test_the_two_split_words():
    words = scan().words
    assert words["locked"] == {"ABORT"}
    assert words["ledger_locked"] == {"FAIL"}
    assert words["manifest_incomplete"] == {"FAIL"}
    assert words["walk_incomplete"] == {"ABORT"}
    assert words["newer_format"] == {"FAIL"}
