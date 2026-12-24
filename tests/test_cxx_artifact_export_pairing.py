# SPDX-License-Identifier: Apache-2.0
"""An export both libraries list is neither added nor removed.

A snapshot may describe a C++ artifact on one side only: a constructor under
one of its two symbols, class metadata not at all. The oracle here is binutils:
``nm -D`` on the two files, never a snapshot.
"""

from __future__ import annotations

import itertools
import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.compare.structor_variants import (
    admit_exported_metadata,
    admit_exported_variants,
)
from abicheck.model import Function, Variable, Visibility

_ELF_HOST = pytest.mark.skipif(
    platform.system() != "Linux"
    or shutil.which("nm") is None
    or shutil.which("readelf") is None,
    reason="needs Linux with binutils",
)
_VARIANTS = ("_ZN1n1DC1Ei", "_ZN1n1DC2Ei")
_OTHER = ("_ZN1n1EC1Ei", "_ZN1n1DC1El", "_ZN1n1DD1Ev", "_ZN1n1D3C1EEi")


def _fn(symbol: str) -> Function:
    return Function(name="n::D::D", mangled=symbol, return_type="void")


def _described(symbols: tuple[str, ...]) -> dict[str, Function]:
    return {s: _fn(s) for s in symbols}


def _subsets(items: tuple[str, ...]) -> list[tuple[str, ...]]:
    return [
        c for n in range(1, len(items) + 1) for c in itertools.combinations(items, n)
    ]


def test_every_assignment_of_described_and_exported_variants() -> None:
    """Exhaustive over which variants each side exports and which it describes."""
    cases = 0
    for old_table, new_table in itertools.product(_subsets(_VARIANTS), repeat=2):
        for old_named, new_named in itertools.product(
            _subsets(old_table), _subsets(new_table)
        ):
            old, new = admit_exported_variants(
                _described(old_named),
                _described(new_named),
                set(old_table),
                set(new_table),
            )
            # A difference may name only a symbol one table really lacks.
            assert old.keys() - new.keys() == set(old.keys()) - set(new_table)
            assert new.keys() - old.keys() == set(new.keys()) - set(old_table)
            assert all(f.mangled == key for key, f in (old | new).items())
            cases += 1
    assert cases == 25


@pytest.mark.parametrize("other", _OTHER)
def test_an_unrelated_structor_is_never_borrowed(other: str) -> None:
    """Another class, overload, destructor or a method named like a variant."""
    old, new = admit_exported_variants(
        _described((other,)),
        _described((_VARIANTS[0],)),
        {other, _VARIANTS[0]},
        {_VARIANTS[0]},
    )
    assert _VARIANTS[0] not in old
    assert other not in new


@pytest.mark.parametrize("symbol", ["_ZTV1S", "_ZTI1S", "_ZTS1S", "_ZTT1S"])
@pytest.mark.parametrize("exported", [True, False])
def test_metadata_is_paired_only_when_the_other_table_lists_it(
    symbol: str, exported: bool
) -> None:
    record = Variable(
        name=symbol, mangled=symbol, type="?", visibility=Visibility.ELF_ONLY
    )
    old, new = admit_exported_metadata(
        {symbol: record}, {}, {symbol}, {symbol} if exported else set()
    )
    assert (symbol in new) is exported
    assert symbol in old


def test_plain_data_is_not_metadata() -> None:
    """An ordinary object missing from a snapshot is not explained away here."""
    record = Variable(name="v", mangled="v", type="?", visibility=Visibility.ELF_ONLY)
    _, new = admit_exported_metadata({"v": record}, {}, {"v"}, {"v"})
    assert new == {}


def _library(work: Path, compiler: str, source: str, *flags: str) -> Path:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} is not installed")
    work.mkdir()
    (work / "api.cpp").write_text(source, encoding="utf-8")
    out = work / "libapi.so"
    subprocess.run(
        [compiler, "-g", "-shared", "-fPIC", *flags, "api.cpp", "-o", str(out)],
        check=True,
        cwd=work,
    )
    return out


def _exports(library: Path) -> set[str]:
    out = subprocess.run(
        ["nm", "-D", "--defined-only", str(library)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {line.split()[-1] for line in out.splitlines()}


def _report(old: Path, new: Path, *args: str) -> tuple[int, dict]:
    out = new.parent / "report.json"
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), *args, "-o", f"json={out}"]
    )
    assert out.is_file(), result.output
    return result.exit_code, json.loads(out.read_text(encoding="utf-8"))


_EXISTENCE = {
    "func_added": "added",
    "func_added_elf_only": "added",
    "var_added": "added",
    "var_added_elf_only": "added",
    "func_removed": "removed",
    "func_removed_elf_only": "removed",
    "var_removed": "removed",
    "var_removed_elf_only": "removed",
}


def _false_existence(report: dict, old: Path, new: Path) -> list[tuple[str, str]]:
    before, after = _exports(old), _exports(new)
    truth = {"added": after - before, "removed": before - after}
    return [
        (c["kind"], c["symbol"])
        for c in report["changes"]
        if (way := _EXISTENCE.get(c["kind"])) and c["symbol"] not in truth[way]
    ]


_SPLIT = """
struct B {{ int b; virtual void f(); }}; void B::f() {{}}
struct D : {base} {{ int d; void own(); }}; void D::own() {{}}
D made;
"""


@pytest.mark.integration
@_ELF_HOST
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize("reverse", [False, True])
def test_a_split_constructor_is_not_an_addition(
    tmp_path: Path, compiler: str, reverse: bool
) -> None:
    """A virtual base gives C1 its own debug entry, though both sides export it."""
    old = _library(tmp_path / "a", compiler, _SPLIT.format(base="B"))
    new = _library(tmp_path / "b", compiler, _SPLIT.format(base="virtual B"))
    if reverse:
        old, new = new, old
    code, report = _report(old, new)
    assert code == 4  # the layout break itself stays
    assert _false_existence(report, old, new) == []


@pytest.mark.integration
@_ELF_HOST
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize("reverse", [False, True])
def test_a_stripped_copy_loses_no_export(
    tmp_path: Path, compiler: str, reverse: bool
) -> None:
    if shutil.which("strip") is None:
        pytest.skip("strip is not installed")
    debug = _library(tmp_path / "a", compiler, _SPLIT.format(base="B"))
    (tmp_path / "b").mkdir()
    bare = tmp_path / "b" / debug.name
    subprocess.run(["strip", "--strip-debug", "-o", bare, debug], check=True)
    old, new = (bare, debug) if reverse else (debug, bare)
    assert _exports(old) == _exports(new)
    _, report = _report(old, new)
    assert _false_existence(report, old, new) == []
    assert report["verdict"] != "BREAKING"


_INLINE_H = """
#pragma once
struct D {{ {ctor}; ~D() {{ v = 0; }} int v; }};
int f(D *);
"""
_INLINE = """
#include "api.hpp"
{definition}
int f(D *d) {{ D x; return d ? d->v : x.v; }}
"""


def _structor_pair(tmp_path: Path, inline: bool) -> tuple[Path, Path, Path]:
    """The old library exports ``D::D()``. The new one keeps it local."""
    if shutil.which("g++") is None:
        pytest.skip("g++ is not installed")
    header = tmp_path / "api.hpp"
    header.write_text(
        _INLINE_H.format(ctor="D() : v(1) {}" if inline else "D()"), encoding="utf-8"
    )
    source = _INLINE.format(definition="" if inline else "D::D() : v(1) {}")
    include = f"-I{tmp_path}"
    old = _library(tmp_path / "old", "g++", source, "-O0", include)
    script = tmp_path / "v.map"
    script.write_text("{ global: _Z1fP1D; local: *; };\n", encoding="utf-8")
    new = _library(
        tmp_path / "new", "g++", source, include, f"-Wl,--version-script={script}"
    )
    assert "_ZN1DC1Ev" in _exports(old) - _exports(new)
    return old, new, header


@pytest.mark.integration
@_ELF_HOST
@pytest.mark.parametrize("inline", [True, False])
def test_a_lost_constructor_export_breaks_exactly_when_a_client_fails_to_load(
    tmp_path: Path, inline: bool
) -> None:
    """The loader decides: a client built on OLD runs against NEW or does not."""
    old, new, header = _structor_pair(tmp_path, inline)
    client = tmp_path / "client.cpp"
    client.write_text(
        '#include "api.hpp"\nint main() { D d; return f(&d) - 1; }\n', encoding="utf-8"
    )
    run = tmp_path / "client"
    subprocess.run(
        ["g++", "-O0", f"-I{tmp_path}", str(client), str(old), "-o", str(run)],
        check=True,
    )
    assert subprocess.run([str(run)], check=False).returncode == 0
    # Same path, new library: the load the client performs after an upgrade.
    kept = old.read_bytes()
    shutil.copyfile(new, old)
    works = subprocess.run([str(run)], capture_output=True, check=False).returncode == 0
    old.write_bytes(kept)
    assert works is inline

    code, report = _report(old, new, "-H", str(header))
    lost = {c["symbol"] for c in report["changes"] if "removed" in c["kind"]}
    assert ("_ZN1DC1Ev" in lost) is (not works)
    assert (code == 4) is (not works)
    assert (report["verdict"] == "BREAKING") is (not works)


@pytest.mark.integration
@_ELF_HOST
def test_the_verdict_does_not_depend_on_the_binary_still_being_there(
    tmp_path: Path,
) -> None:
    """Live operands and stored snapshots of deleted files get one answer."""
    old, new, header = _structor_pair(tmp_path, inline=True)
    live, _ = _report(old, new, "-H", str(header))
    stored = []
    for library in (old, new):
        out = library.with_suffix(".json")
        done = CliRunner().invoke(
            main, ["dump", str(library), "-H", str(header), "-o", str(out)]
        )
        assert done.exit_code == 0, done.output
        library.unlink()
        stored.append(out)
    assert _report(*stored)[0] == live == 0


_HIDDEN_H = """
#pragma once
struct D {{
    D(int n) : v(n) {{}}
#ifdef BUILDING_LIBRARY
    {hidden};
#endif
    int v;
}};
D *make(); D *remake(int); int f(D *);
"""
_HIDDEN = """
#include "api.hpp"
D::{definition} : v(1) {{}}
D *make() {{ return new D{call}; }}
D *remake(int n) {{ return new D(n); }}
int f(D *d) {{ return d->v; }}
"""


@pytest.mark.integration
@_ELF_HOST
@pytest.mark.parametrize(
    ("hidden", "call", "lost"),
    [
        ("D()", "()", "_ZN1DC1Ev"),
        ("D(long)", "(1L)", "_ZN1DC1El"),  # as many parameters as the declared one
        ("D(int, int)", "(1, 2)", "_ZN1DC1Eii"),
    ],
)
def test_a_declared_constructor_does_not_answer_for_a_hidden_one(
    tmp_path: Path, hidden: str, call: str, lost: str
) -> None:
    """The header shows ``D(int)`` only. The other export is lost for good."""
    if shutil.which("g++") is None:
        pytest.skip("g++ is not installed")
    header = tmp_path / "api.hpp"
    header.write_text(_HIDDEN_H.format(hidden=hidden), encoding="utf-8")
    source = _HIDDEN.format(definition=hidden, call=call)
    flags = (f"-I{tmp_path}", "-DBUILDING_LIBRARY", "-O0")
    old = _library(tmp_path / "old", "g++", source, *flags)
    script = tmp_path / "v.map"
    script.write_text("{ global: _Z4*; _Z6*; _Z1*; local: *; };\n", encoding="utf-8")
    new = _library(
        tmp_path / "new", "g++", source, *flags, f"-Wl,--version-script={script}"
    )
    gone = _exports(old) - _exports(new)
    assert {lost, "_ZN1DC1Ei"} <= gone
    code, report = _report(old, new, "-H", str(header))
    assert code == 4
    reported = {c["symbol"] for c in report["changes"] if "removed" in c["kind"]}
    assert lost in reported
    if hidden != "D(long)":
        # The header defines this one, and nothing hides behind its arity.
        assert "_ZN1DC1Ei" not in reported
