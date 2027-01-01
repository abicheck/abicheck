"""One constructor across two releases: respelled, retyped, or replaced.

CastXML names no constructor's symbol, so its key holds the written parameter
types. Two invariants, for both header backends:

* a parameter respelled through a typedef of the same type is no change;
* the sole constructor of a class whose parameters changed is one
  ``func_params_changed``, and any other removal stays a removal.

Oracle: the compiler. A class's ``C1`` symbols, read with ``nm``, say whether
its constructor is the same function; whether it is the sole one is stated by
each case.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.constructor_replacement import pair_constructor_replacements
from abicheck.diff_helpers import make_change
from abicheck.model import AbiSnapshot, Function, Param, RecordType
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from tests._elf_capability import freestanding_dso_driver

_REMOVED = ChangeKind.FUNC_REMOVED
_ADDED = ChangeKind.FUNC_ADDED
_CHANGED = ChangeKind.FUNC_PARAMS_CHANGED

# -- against the compiler

_PRELUDE = """#pragma once
namespace one { typedef int V; }
namespace two { typedef double V; }
namespace a { struct T { int x; }; }
namespace b { struct T { int x; }; }
typedef int Ms;
typedef long Wide;
typedef const char *Str;
typedef a::T Alias;
using Unsigned = unsigned int;
"""
#: class -> (old members, new members, whether each side has one constructor)
_CLASSES = {
    "Plain": ("Plain(int);", "Plain(Ms);", True),
    "Back": ("Back(Ms);", "Back(int);", True),
    "Nested": ("Nested(int);", "typedef int N; Nested(N);", True),
    "Text": ("Text(const char *);", "Text(Str);", True),
    "Tail": ("Tail(double, unsigned);", "Tail(double, Unsigned);", True),
    "Record": ("Record(const a::T &);", "Record(const Alias &);", True),
    "Set": ("Set(int); Set(double);", "Set(Ms); Set(double);", False),
    "Both": ("Both(int); Both(const char *);", "Both(Ms); Both(Str);", False),
    "Scoped": ("Scoped(int);", "Scoped(one::V);", True),
    "Pointer": ("Pointer(int *, a::T *);", "Pointer(Ms *, Alias *);", True),
    "Callback": ("Callback(int (*)(int));", "Callback(Ms (*)(Ms));", True),
    "Several": (
        "Several(int, a::T); Several(double);",
        "Several(Ms, Alias); Several(two::V);",
        False,
    ),
    "Rescoped": ("Rescoped(one::V);", "Rescoped(two::V);", True),
    "Widened": ("Widened(int);", "Widened(Wide);", True),
    "Moved": ("Moved(a::T);", "Moved(b::T);", True),
    "Longer": ("Longer(int);", "Longer(int, int = 0);", True),
    "Shorter": ("Shorter(int, Ms);", "Shorter(Ms);", True),
    "Swapped": (
        "Swapped(int); Swapped(double);",
        "Swapped(long); Swapped(double);",
        False,
    ),
}


def _release(root: Path, side: int, driver: list[str]) -> tuple[Path, Path]:
    root.mkdir()
    header, source = [_PRELUDE], ['#include "api.h"']
    for name, texts in _CLASSES.items():
        members = texts[side]
        header.append(f"class {name} {{ public: {members} int kept; }};")
        for params in re.findall(rf"\b{name}\(([^;]*)\);", members):
            spelled = params.replace(" = 0", "")
            spelled = f"{name}::N" if spelled == "N" else spelled
            source.append(f"{name}::{name}({spelled}) : kept(0) {{}}")
    (root / "api.h").write_text("\n".join(header) + "\n")
    (root / "api.cpp").write_text("\n".join(source) + "\n")
    subprocess.run(
        [*driver, "-shared", "-fPIC", "-o", "liba.so", "api.cpp"], cwd=root, check=True
    )
    return root / "liba.so", root / "api.h"


def _constructors(library: Path) -> dict[str, set[str]]:
    if sys.platform == "darwin":
        # Apple nm reads Mach-O. Read the cross-linked ELF directly.
        from elftools.elf.elffile import ELFFile

        with library.open("rb") as stream:
            table = ELFFile(stream).get_section_by_name(".dynsym")
            assert table is not None
            symbols = [
                s.name for s in table.iter_symbols() if s["st_shndx"] != "SHN_UNDEF"
            ]
    else:
        text = subprocess.run(
            ["nm", "-g", "--defined-only", str(library)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        symbols = [line.split()[-1] for line in text.splitlines() if line.strip()]
    found: dict[str, set[str]] = {name: set() for name in _CLASSES}
    for symbol in symbols:
        if match := re.match(r"_ZN\d+([A-Za-z]+)C1", symbol):
            found[match[1]].add(symbol)
    assert all(found.values()), f"missing C1 constructor symbols in {library}"
    return found


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_the_library_decides_whether_a_constructor_changed(
    tmp_path: Path, backend: str
) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    # The one-row oracle is for ELF. A PE export directory also reports
    # the concrete C1/C2 entries independently of the changed declaration.
    driver = freestanding_dso_driver()
    target = tuple(flag for flag in driver if flag.startswith("--target="))
    built = [
        _release(tmp_path / side, i, driver) for i, side in enumerate(("old", "new"))
    ]
    before, after = (_constructors(so) for so, _ in built)
    result = compare(
        *(
            dump(
                so,
                headers=[h],
                public_headers=[h],
                version="1",
                header_backend=backend,
                gcc_path=driver[0] if target else None,
                gcc_option_tokens=target,
            )
            for so, h in built
        )
    )
    reported: dict[str, set[ChangeKind]] = {name: set() for name in _CLASSES}
    for change in result.changes:
        for name in _CLASSES:
            if re.search(rf"(?<![A-Za-z]){name}(?![a-z])", change.symbol):
                reported[name].add(change.kind)
    judged = {_REMOVED, _ADDED, _CHANGED, ChangeKind.OVERLOAD_SET_REROUTED}
    for name, (_, _, sole) in _CLASSES.items():
        if before[name] == after[name]:
            assert not reported[name] & judged, name
        elif sole:
            assert reported[name] & judged == {_CHANGED}, name
        else:
            assert {_REMOVED, _ADDED} <= reported[name], name
            assert _CHANGED not in reported[name], name

    if sys.platform == "win32":
        _check_native_pe_exports(tmp_path, backend)


def _check_native_pe_exports(tmp_path: Path, backend: str) -> None:
    """MinGW exports both variants of these constructors. A changed
    declaration must remain visible beside the table-only export changes."""
    from abicheck.dumper import dump

    built = [
        _release(tmp_path / side, i, ["g++"])
        for i, side in enumerate(("pe-old", "pe-new"))
    ]
    old, new = (
        dump(so, headers=[h], public_headers=[h], version="1", header_backend=backend)
        for so, h in built
    )
    assert old.pe and new.pe
    result = compare(old, new)
    for name in ("Rescoped", "Moved", "Longer", "Shorter", "Widened"):
        changes = [c for c in result.changes if name in c.symbol]
        assert [c.kind for c in changes].count(_CHANGED) == 1, name
        for snap, kind in ((old, _REMOVED), (new, _ADDED)):
            aliases = {e.name for e in snap.pe.exports if e.name and name in e.name}
            assert len(aliases) == 2, name
            # Clang binds the primary C1 to the declaration itself.
            if backend == "clang":
                aliases = {symbol for symbol in aliases if "C2" in symbol}
            assert {c.symbol for c in changes if c.kind is kind} == aliases
    assert not any(
        "Plain" in c.symbol and c.kind in {_REMOVED, _ADDED, _CHANGED}
        for c in result.changes
    )


# -- what keeps a removal a removal


def _ctor(params: str, *, header: str = "api.h", owner: str = "C", **over: object):
    types = [p for p in params.split(",") if p]
    return Function(
        name=owner,
        mangled=f"__abicheck_ctor__{owner}({params})",
        return_type="void",
        params=[
            Param(name="p", type=t, type_identities_fact=Fact.present(()))
            for t in types
        ],
        source_location=f"/src/{header}:3",
        **over,  # type: ignore[arg-type]
    )


def _snap(functions: list[Function], *types: str, headers: bool = True) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=headers,
        functions=functions,
        types=[RecordType(name=n, kind="struct") for n in ("C", *types)],
    )


def _paired(old: AbiSnapshot, new: AbiSnapshot) -> list[ChangeKind]:
    before = {f.mangled: f for f in old.declarations.functions}
    after = {f.mangled: f for f in new.declarations.functions}
    changes = [
        make_change(_REMOVED, symbol=k, name=f.name, description=k)
        for k, f in before.items()
        if k not in after
    ] + [
        make_change(_ADDED, symbol=k, name=f.name, description=k)
        for k, f in after.items()
        if k not in before
    ]
    return [c.kind for c in pair_constructor_replacements(changes, old, new)]


def test_a_sole_constructor_pairs_beside_copies_and_implicit_members() -> None:
    copy, move = _ctor("const C&"), _ctor("C&&")
    implicit = _ctor("", is_compiler_generated=True)
    old = _snap([_ctor("int"), copy, implicit])
    assert _paired(old, _snap([_ctor("long"), copy, implicit])) == [_CHANGED]
    assert _paired(old, _snap([_ctor("int,int"), copy, move, implicit])) == [
        _CHANGED,
        _ADDED,
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param([_ctor("int"), _ctor("char")], [_ctor("long")], id="two-before"),
        pytest.param([_ctor("int")], [_ctor("long"), _ctor("char")], id="two-after"),
        pytest.param([_ctor("int")], [_ctor("long", is_deleted=True)], id="deleted"),
        pytest.param([_ctor("int")], [_ctor("long", header="b.h")], id="other-header"),
        pytest.param([_ctor("int")], [_ctor("long", owner="D")], id="other-class"),
        pytest.param(
            [_ctor("int", owner="V<int>")],
            [_ctor("long", owner="V<int>")],
            id="template",
        ),
        pytest.param([_ctor("const C&")], [_ctor("C&&")], id="copy-for-move"),
    ],
)
def test_no_pair_without_one_constructor_on_each_side(
    old: list[Function], new: list[Function]
) -> None:
    kinds = _paired(_snap(old), _snap(new))
    assert _CHANGED not in kinds
    assert kinds.count(_REMOVED) == len(old)


def test_no_pair_for_a_type_the_old_release_had_not_or_without_headers() -> None:
    new_type = _ctor("Options")
    new_type.params[0].type_identities_fact = Fact.present(("Options",))
    old = _snap([_ctor("int")])
    assert _CHANGED not in _paired(old, _snap([new_type], "Options"))
    assert _CHANGED in _paired(_snap([_ctor("int")], "Options"), _snap([new_type]))
    bare = _snap([_ctor("long")], headers=False)
    assert _CHANGED not in _paired(old, bare)
