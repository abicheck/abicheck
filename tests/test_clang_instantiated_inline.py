# SPDX-License-Identifier: Apache-2.0
"""Inline linkage belongs to a declaration, even under extern template."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot, Fact, Function, ScopeOrigin, Visibility
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.storage.snapshot_codec import decode_snapshot, snapshot_to_dict

_METHOD = "_ZN3BoxIiE3getEi"
_CTOR = "_ZN3BoxIiEC1Ei"
_OVERLOAD = "_ZN3BoxIiE3getEl"
_OTHER = "_ZN3BoxIcE3getEi"


def _snapshot(folder: Path, *, moved: bool, bias: int) -> AbiSnapshot:
    folder.mkdir()
    primary = "template<class T> struct Box { "
    body = "int get(int n) { return n + value; }"
    members = (
        "int get(int n); Box(int n);" if moved else body + " Box(int n) : value(n) {}"
    )
    (folder / "box.hpp").write_text(
        primary + members + " int get(long); int value; };\n"
        "extern template struct Box<int>;\n",
        encoding="utf-8",
    )
    # Another header, same owner stem, node kind, leaf name, signature,
    # offset of the name AND endpoints as the definition of get above.
    # An explicit specialization does not inherit its inline status.
    other = "template<> struct Box<char> { ".ljust(len(primary))
    decl = "int get(int n".ljust(len(body) - 1) + "); };"
    (folder / "other.hpp").write_text(other + decl, encoding="utf-8")
    header = folder / "api.hpp"
    header.write_text('#include "box.hpp"\n#include "other.hpp"\n', encoding="utf-8")
    definitions = (
        "template<class T> int Box<T>::get(int n) { return n + value; }\n"
        "template<class T> Box<T>::Box(int n) : value(n) {}\n"
        if moved
        else ""
    )
    src, so = folder / "lib.cpp", folder / "libbox.so"
    src.write_text(
        '#include "api.hpp"\n'
        + definitions
        + f"template<class T> int Box<T>::get(long n) {{ return n + {bias}; }}\n"
        + "int Box<char>::get(int n) { return n; }\ntemplate struct Box<int>;\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["clang++", "-std=c++17", "-shared", "-fPIC", "-O2", str(src), "-o", str(so)],
        check=True,
    )
    snap = dump(so, [header], header_backend="clang", gcc_options="-std=c++17")
    return decode_snapshot(snapshot_to_dict(snap))[0]


@pytest.mark.integration
@pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("clang++"),
    reason="Linux Itanium ELF exports and clang++ required",
)
def test_extern_template_members_keep_the_pattern_inline_status(tmp_path: Path) -> None:
    old = _snapshot(tmp_path / "old", moved=False, bias=1)
    new = _snapshot(tmp_path / "new", moved=True, bias=1)
    control = _snapshot(tmp_path / "control", moved=False, bias=2)
    assert (tmp_path / "old/libbox.so").read_bytes() != (
        tmp_path / "control/libbox.so"
    ).read_bytes()
    for snap, expected in ((old, True), (new, False), (control, True)):
        flags = {f.mangled: f.is_inline for f in snap.declarations.functions}
        assert flags[_METHOD] is expected
        assert flags[_CTOR] is expected
        assert flags[_OVERLOAD] is flags[_OTHER] is False
    moved = compare(old, new)
    assert {(c.kind.value, c.symbol) for c in moved.changes} == {
        ("func_lost_inline", _METHOD),
        ("func_lost_inline", _CTOR),
    }
    assert not compare(old, control).changes


def _stored(
    generation: int,
    producer: str,
    source: str,
    *,
    inline: bool,
    marked: bool,
) -> AbiSnapshot:
    def member(name: str, symbol: str) -> Function:
        return Function(
            name=name,
            mangled=symbol,
            return_type="int",
            visibility=Visibility.PUBLIC,
            origin=ScopeOrigin.PUBLIC_HEADER,
            is_inline=inline,
            is_inline_fact=Fact.present(inline, producer=source if marked else None),
        )

    snap = AbiSnapshot(
        library="libbox.so",
        version="1",
        functions=[member("Box<int>::get", _METHOD), member("plain", "_Z5plainv")],
        ast_producer=producer,
        from_headers=True,
        fact_provenance={f"func:{_METHOD}:visibility": source}
        if producer == "hybrid"
        else {},
    )
    snap.fact_generations = (generation, 10, 0)
    return decode_snapshot(snapshot_to_dict(snap))[0]


@pytest.mark.parametrize(
    "producer,source",
    [
        ("clang", "clang"),
        ("hybrid", "clang"),
        ("hybrid", "castxml"),
        ("castxml", "castxml"),
    ],
)
@pytest.mark.parametrize("generation,marked", [(149, False), (150, False), (150, True)])
def test_only_unverified_clang_template_negatives_are_stale(
    producer: str, source: str, generation: int, marked: bool
) -> None:
    old = _stored(generation, producer, source, inline=False, marked=marked)
    fresh = _stored(150, producer, source, inline=True, marked=True)
    expected = {"_Z5plainv"}
    if marked or source == "castxml":
        expected.add(_METHOD)
    # The migration must survive another write without silencing ordinary
    # functions from the same file or the CastXML side of a hybrid.
    again = decode_snapshot(snapshot_to_dict(old))[0]
    for baseline in (old, again):
        assert {
            c.symbol
            for c in compare(baseline, fresh).changes
            if c.kind == ChangeKind.FUNC_BECAME_INLINE
        } == expected
        assert {
            c.symbol
            for c in compare(fresh, baseline).changes
            if c.kind == ChangeKind.FUNC_LOST_INLINE
        } == expected


def test_old_positive_inline_evidence_is_still_actionable() -> None:
    old = _stored(150, "clang", "clang", inline=True, marked=False)
    new = _stored(150, "clang", "clang", inline=False, marked=True)
    assert {
        c.symbol
        for c in compare(old, new).changes
        if c.kind == ChangeKind.FUNC_LOST_INLINE
    } == {_METHOD, "_Z5plainv"}
