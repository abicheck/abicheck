"""A lost trivial copy is a break exactly where a value crosses a call.

Oracle: a client built against the old header and library runs with the new
library. abicheck's grade of ``trivially_copyable_lost`` is never consulted
for what should break; the process exit and its output are. Three edits of a
class (an assignment operator, a copy constructor, a destructor) meet six ways
a library uses the class, each on a class of its own.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_types import Verdict
from abicheck.compare.trivial_copy_use import grade_trivially_copyable_lost
from abicheck.diff_helpers import make_change
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
)
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact

# -- the rule on stated facts


def _record(trivial: bool | None, *, name: str = "T") -> RecordType:
    return RecordType(name=name, kind="struct", trivial_for_calls=trivial)


def _side(*functions: Function, **declarations: object) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        platform="elf",
        from_headers=True,
        functions=list(functions),
        **declarations,  # type: ignore[arg-type]
    )


def _taking(spelling: str, depth: int = 0, identities: tuple[str, ...] = ("T",)):
    return Function(
        name="f",
        mangled="_Z1fv",
        return_type="int",
        params=[
            Param(
                name="p",
                type=spelling,
                pointer_depth=depth,
                type_identities_fact=Fact.present(identities),
            )
        ],
    )


def _returning(spelling: str, depth: int = 0) -> Function:
    return Function(
        name="f",
        mangled="_Z1fv",
        return_type=spelling,
        return_pointer_depth=depth,
        return_type_identities_fact=Fact.present(("T",)),
    )


def _graded(side: AbiSnapshot, was: bool | None, now: bool | None) -> Verdict | None:
    change = make_change(ChangeKind.TRIVIALLY_COPYABLE_LOST, symbol="T", name="T")
    records = (_record(was), _record(now))
    grade_trivially_copyable_lost(change, records, (side, side))
    return change.effective_verdict


@pytest.mark.parametrize(
    "function",
    [
        _taking("T"),
        _taking("const T"),
        _taking("Handle"),  # a typedef: only the identity names the class
        _taking("std::optional<T>"),
        _taking("const std::vector<T> &"),
        _taking("void (*)(T)", 1),
        _taking("T **", 2),
        _returning("T"),
        _returning("T *", 1),
    ],
    ids=lambda f: f.return_type + "/" + "".join(p.type for p in f.params),
)
def test_a_crossing_value_stays_a_break(function: Function) -> None:
    side = _side(function)
    assert _graded(side, True, False) is None
    # Only assignment became non-trivial: the convention is the old one.
    assert _graded(side, True, True) is Verdict.COMPATIBLE_WITH_RISK


@pytest.mark.parametrize(
    "function",
    [
        _taking("const T &"),
        _taking("T &&"),
        _taking("T *", 1),
        _taking("const T *", 1),
        _taking("std::vector<T *> &"),
        _taking("Other", 0, ("ns::Other",)),
        _taking("TT", 0, ("TT",)),
        _returning("const T &"),
    ],
    ids=lambda f: f.return_type + "/" + "".join(p.type for p in f.params),
)
def test_an_address_does_not_cross(function: Function) -> None:
    assert _graded(_side(function), True, False) is Verdict.COMPATIBLE_WITH_RISK


def test_a_callback_field_or_typedef_crosses() -> None:
    holder = RecordType(
        name="Table", kind="struct", fields=[TypeField("on", "void (*)(T)")]
    )
    assert _graded(_side(types=[holder]), True, False) is None
    assert _graded(_side(typedefs_qualified={"Cb": "void (*)(T)"}), True, False) is None
    by_address = {"Cb": "void (*)(const T &)"}
    assert _graded(_side(typedefs_qualified=by_address), True, False) is not None


def test_missing_evidence_keeps_the_break() -> None:
    function = _taking("const T &")
    assert _graded(_side(function), True, None) is None
    binary_only = _side(function)
    binary_only.from_headers = False
    assert _graded(binary_only, True, False) is None
    windows = _side(function)
    windows.platform = "pe"
    assert _graded(windows, True, True) is None


# -- the rule against a running client

_USES = {
    "value": ("int take(value v);", "int take(value v) { return v.n; }", "take(v)"),
    "constref": (
        "int look(const constref &v);",
        "int look(const constref &v) { return v.n; }",
        "look(v)",
    ),
    "pointer": (
        "int peek(const pointer *v);",
        "int peek(const pointer *v) { return v->n; }",
        "peek(&v)",
    ),
    "result": (
        "result make(int n);",
        "result make(int n) { result r = {n}; return r; }",
        "make(v.n).n",
    ),
    "callback": (
        "int each(int (*f)(callback));",
        "int each(int (*f)(callback)) { callback c = {4}; return f(c); }",
        "each([](callback c) { return c.n; })",
    ),
    "unused": ("", "", "v.n"),
}
_EDITS = {
    "assignment": (
        "{0} &operator=(const {0} &o);",
        "{0} &{0}::operator=(const {0} &o) {{ n = o.n; return *this; }}",
        "",
    ),
    "copy": (
        "{0}() = default; {0}(int n) : n(n) {{}} {0}(const {0} &o);",
        "{0}::{0}(const {0} &o) : n(o.n) {{}}",
        "{0}() = default; {0}(int n) : n(n) {{}}",
    ),
    "destructor": ("~{0}();", "{0}::~{0}() {{ n = -1; }}", ""),
}


def _write(root: Path, members: str, bodies: str) -> tuple[Path, Path]:
    root.mkdir()
    header, source = [], []
    for name, (declaration, definition, _) in _USES.items():
        header.append(f"struct {name} {{ {members.format(name)} int n; }};")
        header.append(declaration)
        source += [bodies.format(name), definition]
    (root / "api.h").write_text("#pragma once\n" + "\n".join(header) + "\n")
    (root / "api.cpp").write_text('#include "api.h"\n' + "\n".join(source) + "\n")
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-O1", "-o", "liba.so", "api.cpp"],
        cwd=root,
        check=True,
    )
    return root / "liba.so", root / "api.h"


def _survives(old: Path, new: Path, name: str) -> bool:
    expression = _USES[name][2]
    client = old / f"{name}.cpp"
    client.write_text(
        '#include "api.h"\n#include <stdio.h>\n'
        f'int main() {{ {name} v = {{4}}; printf("%d", {expression}); }}\n'
    )
    exe = old / name
    subprocess.run(
        ["g++", "-O1", "-I", str(old), "-o", str(exe), str(client)]
        + ["-L", str(old), "-la"],
        check=True,
    )

    def run(library: Path) -> tuple[int, bytes]:
        done = subprocess.run(
            [str(exe)], env={"LD_LIBRARY_PATH": str(library)}, capture_output=True
        )
        return done.returncode, done.stdout

    assert run(old) == (0, b"4")
    return run(new) == (0, b"4")


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", sorted(_EDITS))
def test_the_grade_agrees_with_a_running_old_client(
    tmp_path: Path, edit: str, backend: str
) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    added, body, already = _EDITS[edit]
    old = _write(tmp_path / "old", already, "")
    new = _write(tmp_path / "new", added, body)
    sides = [
        dump(
            so,
            headers=[h],
            public_headers=[h],
            version=h.parent.name,
            header_backend=backend,
        )
        for so, h in (old, new)
    ]
    lost = {
        change.symbol: change.effective_verdict is None
        for change in compare(*sides).changes
        if change.kind is ChangeKind.TRIVIALLY_COPYABLE_LOST
    }
    assert set(lost) == set(_USES)
    breaks = {name: not _survives(old[0].parent, new[0].parent, name) for name in _USES}
    assert lost == breaks
