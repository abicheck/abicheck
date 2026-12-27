"""A lost trivial copy is a break exactly where a value crosses a call.

Oracle: a client built against the old header and library runs with the new
library. abicheck's grade of ``trivially_copyable_lost`` is never consulted
for what should break; the process exit and its output are. Three edits of a
class (an assignment operator, a copy constructor, a destructor) meet the ways
a library uses the class, each on a class of its own. A plain pointer is the
one use whose harm the headers cannot decide: it may lead to an array, whose
element count comes with the destructor.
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
    Variable,
)
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from tests._integration_platform import LINUX_ONLY

# -- the rule on stated facts


def _record(trivial: bool | None, *, name: str = "T", **facts: object) -> RecordType:
    return RecordType(
        name=name,
        kind="struct",
        trivial_for_calls=trivial,
        bases=[],
        virtual_bases=[],
        **facts,  # type: ignore[arg-type]
    )


def _side(*functions: Function, **declarations: object) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        platform="elf",
        from_headers=True,
        ast_producer="clang",
        functions=list(functions),
        **declarations,  # type: ignore[arg-type]
    )


#: ``T`` declares a destructor; without it, the implicit one is trivial.
_DESTRUCTOR = Function(name="~T", mangled="_ZN1TD1Ev", return_type="void")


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
        _returning("T"),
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
        _taking("Other", 0, ("ns::Other",)),
        _taking("TT", 0, ("TT",)),
        _returning("const T &"),
    ],
    ids=lambda f: f.return_type + "/" + "".join(p.type for p in f.params),
)
def test_a_reference_does_not_cross(function: Function) -> None:
    for side in (_side(function), _side(function, _DESTRUCTOR)):
        assert _graded(side, True, False) is Verdict.COMPATIBLE_WITH_RISK


@pytest.mark.parametrize(
    "side",
    [
        ([_taking("T *", 1)], {}),
        ([_taking("const T *", 1)], {}),
        ([_taking("T **", 2)], {}),
        ([_taking("T *&")], {}),
        ([_taking("std::vector<T *> &")], {}),
        ([_returning("T *", 1)], {}),
        # A typedef: the text never shows the pointer, its target does.
        ([_taking("Ptr &")], {"typedefs_qualified": {"ns::Ptr": "T *"}}),
        (
            [_taking("Again &", 0, ())],
            {"typedefs_qualified": {"Again": "Ptr", "Ptr": "T *"}},
        ),
        # Only the resolved identity names the class.
        ([_taking("Unresolved &")], {}),
        ([], {"types": [RecordType("H", "struct", fields=[TypeField("p", "T *")])]}),
        ([], {"variables": [Variable(name="v", mangled="v", type="const T *")]}),
        ([], {"typedefs_qualified": {"Free": "void (*)(T *)"}}),
    ],
    ids=str,
)
def test_a_pointer_crosses_once_arrays_are_counted(
    side: tuple[list[Function], dict[str, object]],
) -> None:
    functions, declared = side
    assert _graded(_side(*functions, _DESTRUCTOR, **declared), True, False) is None
    # Passed as before, yet destroyed otherwise: Clang's trivial_abi.
    assert _graded(_side(*functions, _DESTRUCTOR, **declared), True, True) is None
    untouched = _graded(_side(*functions, **declared), True, True)
    assert untouched is Verdict.COMPATIBLE_WITH_RISK


def test_a_destructor_is_proved_trivial_through_every_part() -> None:
    """``T`` declares none itself; what it contains decides."""

    def graded(record: RecordType, *types: RecordType, **side: object):
        change = make_change(ChangeKind.TRIVIALLY_COPYABLE_LOST, symbol="T", name="T")
        new = _side(_taking("T *", 1), types=[record, *types])
        for name, value in side.items():
            setattr(new, name, value)
        grade_trivially_copyable_lost(change, (_record(True), record), (new, new))
        return change.effective_verdict is not None

    def holding(spelling: str) -> RecordType:
        return _record(True, fields=[TypeField("m", spelling)])

    plain = _record(True, name="Part", is_trivially_copyable=False)
    counted = _record(None, name="Part", fields=[TypeField("x", "Lost")])
    assert graded(_record(True))
    assert not graded(_record(True), ast_producer="castxml")
    for spelling in ("int", "Part *", "int[4]", "const Part *const[2]"):
        assert graded(holding(spelling)), spelling
    for spelling in ("Part", "const Part", "Part[2]"):
        assert graded(holding(spelling), plain), spelling
        assert not graded(holding(spelling), counted), spelling
        assert not graded(holding(spelling)), spelling
    derived = _record(True)
    derived.bases_fact = Fact.present(["ns::Part"])
    assert graded(derived, plain)
    assert not graded(derived, counted)
    assert not graded(derived)


def test_a_callback_field_or_typedef_crosses() -> None:
    holder = RecordType(
        name="Table", kind="struct", fields=[TypeField("on", "void (*)(T)")]
    )
    assert _graded(_side(types=[holder]), True, False) is None
    assert _graded(_side(typedefs_qualified={"Cb": "void (*)(T)"}), True, False) is None
    by_address = {"Cb": "void (*)(const T &)"}
    assert _graded(_side(typedefs_qualified=by_address), True, False) is not None


def test_a_class_that_holds_it_is_passed_and_destroyed_with_it() -> None:
    def holder(name: str, held: str, **facts: object) -> RecordType:
        facts.setdefault("size_bits", 32)
        return RecordType(name, "struct", fields=[TypeField("m", held)], **facts)

    def of(spelling: str, depth: int = 0) -> Function:
        return _taking(spelling, depth, (spelling.strip(" *"),))

    value, pointer = of("H"), of("H *", 1)
    for held in ("T", "T[2]", "n::Alias", "Mid"):
        types = [holder("H", held), holder("Mid", "T")]
        declared = {"types": types, "typedefs_qualified": {"n::Alias": "T"}}
        assert _graded(_side(value, **declared), True, False) is None, held
        side = _side(pointer, _DESTRUCTOR, **declared)
        assert _graded(side, True, False) is None, held
        assert _graded(_side(pointer, **declared), True, False) is not None, held
    # It was no trivial copy before, or was counted before.
    known = [holder("H", "T", trivial_for_calls=False)]
    assert _graded(_side(value, types=known), True, False) is not None
    own = Function(name="~H", mangled="_ZN1HD1Ev", return_type="void")
    counted = _side(pointer, _DESTRUCTOR, own, types=[holder("H", "T")])
    assert _graded(counted, True, False) is not None
    # Only a measured layout says that nothing moved into its tail padding.
    unmeasured = _side(types=[holder("H", "T", size_bits=None)])
    assert _graded(unmeasured, True, True) is None
    assert _graded(_side(types=[holder("H", "T *")]), True, True) is not None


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
    "freed": (
        "int drop(freed *v);",
        "int drop(freed *v) { int n = v[1].n; delete[] v; return n; }",
        "drop(new freed[2]{{4}, {4}})",
    ),
    "held": (
        "struct held_list { held *items; }; held_list hold();",
        "held_list hold() { return {new held[2]{{4}, {4}}}; }",
        "([] { held *p = hold().items; int n = p[1].n; delete[] p; return n; }())",
    ),
    "filled": (
        "typedef filled *filled_ptr; void fill(filled_ptr &out);",
        "void fill(filled_ptr &out) { out = new filled[2]{{4}, {4}}; }",
        "([] { filled_ptr p; fill(p); int n = p[1].n; delete[] p; return n; }())",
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


@LINUX_ONLY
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
    assert lost.pop("pointer") is (edit == "destructor")
    assert not breaks.pop("pointer")
    assert lost == breaks
    assert breaks["freed"] is breaks["held"] is breaks["filled"] is lost["freed"]
    assert breaks["freed"] is (edit == "destructor")


#: case -> (the edited class, its new member, that member's body, the class
#: that holds it and its use, the library's body, the client's output)
_HOLDERS = {
    "derived_array": (
        "struct T {{ {} int n; }};",
        "~T();",
        "T::~T() {}",
        "struct H : T { H(); H(const H &); }; void drop(H *p);",
        "H::H() {} H::H(const H &) {} void drop(H *p) { delete[] p; }",
        "H *p = new H[3]; drop(p); return 4;",
    ),
    "member_array": (
        "struct T {{ {} int n; }};",
        "~T();",
        "T::~T() {}",
        "struct H { T t[2]; H(); H(const H &); }; void drop(H *p);",
        "H::H() {} H::H(const H &) {} void drop(H *p) { delete[] p; }",
        "H *p = new H[3]; drop(p); return 4;",
    ),
    "unnamed_member": (
        "struct T {{ {} int n; }};",
        "~T();",
        "T::~T() {}",
        "struct H { struct { T t; } in; H(); H(const H &); }; void drop(H *p);",
        "H::H() {} H::H(const H &) {} void drop(H *p) { delete[] p; }",
        "H *p = new H[3]; drop(p); return 4;",
    ),
    "unnamed_array": (
        "struct T {{ {} int n; }};",
        "~T();",
        "T::~T() {}",
        "struct H { struct { T *t; } in[2]; }; int fill(H &h);",
        "int fill(H &h) { h.in[0].t = new T[2]{{4}, {4}}; return 0; }",
        "H h; fill(h); int n = h.in[0].t[1].n; delete[] h.in[0].t; return n;",
    ),
    "returned": (
        "struct T {{ T() = default; {} int n; }};",
        "T(const T &);",
        "T::T(const T &o) : n(o.n) {}",
        "struct H { T t; H &operator=(const H &); }; H make(int n);",
        "H &H::operator=(const H &) { return *this; }"
        " H make(int n) { H h; h.t.n = n; return h; }",
        "return make(4).t.n;",
    ),
    "tail_padding": (
        "struct T {{ {} int n; char c; }};",
        "T &operator=(const T &);",
        "T &T::operator=(const T &o) { n = o.n; return *this; }",
        "struct H : T { char d; }; int get(const H *h);",
        "int get(const H *h) { return h->d; }",
        "H h; h.n = 1; h.c = 2; h.d = 4; return get(&h);",
    ),
}


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", sorted(_HOLDERS))
def test_a_client_broken_through_a_holder_is_reported(
    tmp_path: Path, case: str, backend: str
) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    record, member, body, holder, library, client = _HOLDERS[case]
    sides = []
    for side, added, extra in (("old", "", ""), ("new", member, body)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f"{record.format(added)}\n{holder}\n")
        (root / "api.cpp").write_text(f'#include "api.h"\n{extra}\n{library}\n')
        command = ["g++", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(command, cwd=root, check=True)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=side,
                header_backend=backend,
            )
        )
    old = tmp_path / "old"
    (old / "app.cpp").write_text(f'#include "api.h"\nint main() {{ {client} }}\n')
    command = ["g++", "-o", "app", "app.cpp", "-L.", "-la"]
    subprocess.run(command, cwd=old, check=True)
    codes = [
        subprocess.run(
            [str(old / "app")],
            env={"LD_LIBRARY_PATH": str(tmp_path / side)},
            capture_output=True,
        ).returncode
        for side in ("old", "new")
    ]
    assert codes[0] == 4 != codes[1]
    assert compare(*sides).verdict is Verdict.BREAKING
