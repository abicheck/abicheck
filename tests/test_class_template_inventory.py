"""A public class template added to or removed from the headers is reported on
every header backend.

CastXML emits no element for an uninstantiated class template, so on that
backend the template-default table is its only record. Without the inventory
detector an added template read as no change and a removed one, which breaks
every consumer that names it, read clean (exit 0) while clang reported it.
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.template_default_table import (
    detect_class_template_inventory_changes,
)
from abicheck.model import AbiSnapshot, RecordType
from abicheck.model.castxml_source_contract import PATTERN_INVENTORY
from abicheck.model.template_default_table import template_default_key


def _snap(
    table: dict[str, tuple[str | None, ...] | None] | None,
    records: tuple[RecordType, ...] = (),
) -> AbiSnapshot:
    snap = AbiSnapshot(library="libx.so", version="1")
    snap.ast_producer = "castxml"
    snap.cxx_template_defaults = table
    snap.declarations.types.extend(records)
    return snap


def _pattern(name: str) -> RecordType:
    leaf = name.rpartition("::")[2]
    return RecordType(
        name=leaf, kind="struct", qualified_name=name, is_template_pattern=True
    )


def _record(name: str) -> RecordType:
    return RecordType(name=name.rpartition("::")[2], kind="struct", qualified_name=name)


_T = "ns::Tp"
_KEY = template_default_key("class", _T)


# Every combination of: on which sides the template is in the table, whether
# a side carries it as a pattern record (the clang backend), and the family.
@pytest.mark.parametrize(
    ("in_old", "in_new", "old_pattern", "new_pattern", "family"),
    list(
        itertools.product(
            (False, True),
            (False, True),
            (False, True),
            (False, True),
            ("class", "alias", "variable", "function"),
        )
    ),
)
def test_reports_only_a_table_only_class_template_on_one_side(
    in_old: bool, in_new: bool, old_pattern: bool, new_pattern: bool, family: str
) -> None:
    name = "ns::f(void ())" if family == "function" else _T
    key = template_default_key(family, name)
    old = _snap(
        {key: (None,)} if in_old else {}, (_pattern(_T),) if old_pattern else ()
    )
    new = _snap(
        {key: (None,)} if in_new else {}, (_pattern(_T),) if new_pattern else ()
    )
    found = [
        (c.kind.name, c.symbol)
        for c in detect_class_template_inventory_changes(old, new)
    ]

    # Oracle, from the rules: one side only, a class template, and no pattern
    # record anywhere (the type diff owns a pattern record).
    expected: list[tuple[str, str]] = []
    if family == "class" and in_old != in_new and not (old_pattern or new_pattern):
        expected = [("TYPE_REMOVED" if in_old else "TYPE_ADDED", _T)]
    assert found == expected


@pytest.mark.parametrize(
    ("old_table", "new_table"), [(None, {_KEY: (None,)}), ({_KEY: (None,)}, None)]
)
def test_an_unknown_table_reports_nothing(
    old_table: dict[str, tuple[str | None, ...]] | None,
    new_table: dict[str, tuple[str | None, ...]] | None,
) -> None:
    """Absent is not removed: a side whose table was not read proves nothing."""
    assert (
        detect_class_template_inventory_changes(_snap(old_table), _snap(new_table))
        == []
    )


@pytest.mark.parametrize(
    ("legacy_has_template", "native_first", "expected"),
    [
        (False, True, [("TYPE_REMOVED", _T)]),
        (False, False, [("TYPE_ADDED", _T)]),
        (True, True, []),
        (True, False, []),
    ],
)
def test_class_template_inventory_across_castxml_versions(
    legacy_has_template: bool, native_first: bool, expected: list[tuple[str, str]]
) -> None:
    native = _snap({_KEY: (None,)}, (_pattern(_T),))
    native.castxml_source_contracts = {PATTERN_INVENTORY: "1"}
    legacy = _snap({_KEY: (None,)} if legacy_has_template else {})
    old, new = (native, legacy) if native_first else (legacy, native)
    assert [(c.kind.name, c.symbol) for c in compare(old, new).changes] == expected


@pytest.mark.parametrize("outer_as", ["record", "template"])
@pytest.mark.parametrize("removed", [True, False])
def test_a_member_template_goes_with_its_one_sided_class(
    outer_as: str, removed: bool
) -> None:
    member = template_default_key("class", "ns::Outer::Inner")
    outer_key = template_default_key("class", "ns::Outer")
    side_table: dict[str, tuple[str | None, ...] | None] = {member: (None,)}
    side_records: tuple[RecordType, ...] = ()
    if outer_as == "record":
        side_records = (_record("ns::Outer"),)
    else:
        side_table[outer_key] = (None,)
    full, empty = _snap(side_table, side_records), _snap({})
    old, new = (full, empty) if removed else (empty, full)
    found = {c.symbol for c in detect_class_template_inventory_changes(old, new)}
    assert "ns::Outer::Inner" not in found
    assert found == ({"ns::Outer"} if outer_as == "template" else set())


def test_a_member_template_of_a_kept_class_is_reported() -> None:
    member = template_default_key("class", "ns::Outer::Inner")
    old = _snap({member: (None,)}, (_record("ns::Outer"),))
    new = _snap({}, (_record("ns::Outer"),))
    assert [
        (c.kind.name, c.symbol)
        for c in detect_class_template_inventory_changes(old, new)
    ] == [("TYPE_REMOVED", "ns::Outer::Inner")]


_needs_toolchain = pytest.mark.skipif(
    sys.platform != "linux"
    or shutil.which("g++") is None
    or shutil.which("castxml") is None
    or shutil.which("clang++") is None,
    reason="needs Linux, g++, clang++ and castxml",
)

_BASE = "struct S { int a; };\nint f(S*);\n"


def _build(root: Path, header: str) -> Path:
    root.mkdir(parents=True)
    (root / "lib.h").write_text(header)
    (root / "lib.cpp").write_text('#include "lib.h"\nint f(S* s) { return s->a; }\n')
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-o", str(root / "lib.so"), str(root / "lib.cpp")],
        check=True,
    )
    return root


def _compiles(root: Path, use: str) -> bool:
    (root / "use.cpp").write_text(f'#include "lib.h"\n{use}\n')
    done = subprocess.run(
        ["g++", "-fsyntax-only", f"-I{root}", str(root / "use.cpp")],
        capture_output=True,
        check=False,
    )
    return done.returncode == 0


@pytest.mark.integration
@_needs_toolchain
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("old_extra", "new_extra", "use"),
    [
        ("template <class T> struct Tp { T v; };\n", "", "Tp<int> x;"),
        ("", "template <class T> struct Tp { T v; };\n", "S x;"),
        (
            "namespace ns { template <class T, class U = int> class Tp {}; }\n",
            "",
            "ns::Tp<long> x;",
        ),
        (
            "",
            "namespace ns { template <class T, class U = int> class Tp {}; }\n",
            "S x;",
        ),
    ],
    ids=["removed", "added", "ns-removed", "ns-added"],
)
def test_verdict_matches_the_compiler_oracle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    old_extra: str,
    new_extra: str,
    use: str,
) -> None:
    from abicheck.checker import compare
    from abicheck.dumper import dump

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    old_root = _build(tmp_path / "old", _BASE + old_extra)
    new_root = _build(tmp_path / "new", _BASE + new_extra)
    assert _compiles(old_root, use)
    source_break = not _compiles(new_root, use)
    snaps = [
        dump(
            root / "lib.so",
            headers=[root / "lib.h"],
            extra_includes=[root],
            header_backend=backend,
            compiler="c++",
            lang="c++",
            public_headers=[root / "lib.h"],
        )
        for root in (old_root, new_root)
    ]
    result = compare(*snaps)
    kinds = {c.kind.name for c in result.changes}
    expected = "TYPE_REMOVED" if old_extra else "TYPE_ADDED"
    assert expected in kinds, (
        backend,
        sorted(kinds),
        [s.cxx_template_defaults for s in snaps],
    )
    assert (result.verdict.name in ("API_BREAK", "BREAKING")) is source_break, (
        backend,
        result.verdict.name,
        sorted(kinds),
    )
