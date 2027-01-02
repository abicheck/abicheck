# SPDX-License-Identifier: Apache-2.0
"""An ABI-equal enumeration retype: the C++ compiler says which client breaks."""

from __future__ import annotations

import itertools
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.enum_conversion import (
    enum_conversion_lost,
    enum_conversion_verdict,
)
from abicheck.model import AbiSnapshot, Function
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.entities import EnumType, RecordType, TypeField
from abicheck.model.vocabulary import AccessLevel

TYPES = {
    "n::Plain": "namespace n { enum Plain : int {}; }",
    "n::Scoped": "namespace n { enum class Scoped : int {}; }",
    "Other": "enum class Other : int {};",
    "Loose": "enum Loose : int {};",
    "int": "",
}
PRELUDE = "\n".join(TYPES.values())


def _snapshot(profile: str = "cpp") -> AbiSnapshot:
    snapshot = AbiSnapshot(library="l", version="1", language_profile=profile)
    snapshot.declarations.enums = [
        EnumType("Plain", qualified_name="n::Plain", is_scoped=False),
        EnumType("Scoped", qualified_name="n::Scoped", is_scoped=True),
        EnumType("Other", is_scoped=True),
        EnumType("Loose", is_scoped=False),
    ]
    return snapshot


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not found")
def test_every_ordered_pair_agrees_with_the_compiler(tmp_path: Path) -> None:
    snapshot = _snapshot()
    for old, new in itertools.permutations(TYPES, 2):
        for written in (False, True):
            store = f"void w({old} v) {{ slot = v; }}" if written else ""
            source = tmp_path / "client.cpp"
            source.write_text(
                f"{PRELUDE}\nextern {new} slot;\n{old} r() {{ return slot; }}\n{store}\n"
            )
            compiled = subprocess.run(
                ["g++", "-std=c++17", "-fsyntax-only", str(source)],
                capture_output=True,
                check=False,
            )
            lost = enum_conversion_lost(snapshot, snapshot, old, new, written=written)
            assert lost == (compiled.returncode != 0), (old, new, written)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Plain", "n::Plain"),  # one enumeration spelled twice
        ("n::Plain", "plain_alias"),  # an alias may name the same one
        ("n::Plain *", "Other *"),  # an address, not a value
    ],
)
def test_an_unproved_conversion_makes_no_claim(before: str, after: str) -> None:
    snapshot = _snapshot()
    assert not enum_conversion_lost(snapshot, snapshot, before, after, written=True)


def test_c_converts_freely() -> None:
    snapshot = _snapshot("c")
    assert not enum_conversion_lost(snapshot, snapshot, "n::Plain", "int", written=True)


@pytest.mark.parametrize("cxx", [None, "scoped", "namespace", "export"])
def test_an_interface_without_cxx_only_names_has_c_clients(cxx: str | None) -> None:
    """A C header is read as C++ unless the run says otherwise."""
    snapshot = AbiSnapshot(library="l", version="1", language_profile="cpp")
    snapshot.declarations.enums = [
        EnumType("Mode", is_scoped=cxx == "scoped"),
        EnumType("Kind", qualified_name="n::Kind" if cxx == "namespace" else None),
    ]
    symbol = "_Z4openv" if cxx == "export" else "open"
    snapshot.declarations.functions = [Function("open", symbol, "void")]
    lost = enum_conversion_lost(snapshot, snapshot, "Mode", "int", written=True)
    assert lost is (cxx is not None)


@pytest.mark.parametrize("reverse", [False, True])
def test_an_alias_is_read_in_every_scope(reverse: bool) -> None:
    """Two namespaces have an alias ``mode``. One of them names the old type."""
    snapshot = _snapshot()
    aliases = [("n::mode", "Scoped"), ("m::mode", "Other"), ("n::twice", "mode")]
    aliases = aliases[::-1] if reverse else aliases
    snapshot.declarations.typedefs_qualified = dict(aliases)
    snapshot.declarations.typedefs = {
        name.rpartition("::")[2]: target for name, target in aliases
    }
    for alias in ("mode", "twice"):
        assert not enum_conversion_lost(
            snapshot, snapshot, "n::Scoped", alias, written=True
        )
        assert enum_conversion_lost(snapshot, snapshot, "Loose", alias, written=True)


@pytest.mark.parametrize(
    ("kind", "symbol"),
    [
        (ChangeKind.TYPE_FIELD_TYPE_CHANGED, "S"),
        (ChangeKind.UNION_FIELD_TYPE_CHANGED, "S"),
        (ChangeKind.STRUCT_FIELD_TYPE_CHANGED, "S::x"),  # as DWARF names it
    ],
)
@pytest.mark.parametrize("access", list(AccessLevel))
@pytest.mark.parametrize(
    ("before", "after", "broken"),
    [
        ("int", "Loose", True),
        ("const int", "const Loose", False),
        ("int", "Other", True),
    ],
)
def test_a_field_breaks_only_the_clients_that_can_use_it(
    kind: ChangeKind,
    symbol: str,
    access: AccessLevel,
    before: str,
    after: str,
    broken: bool,
) -> None:
    snapshot = _snapshot()
    snapshot.declarations.types = [
        RecordType("S", "class", fields=[TypeField("x", before, access=access)])
    ]
    change = Change(
        kind,
        symbol,
        "",
        old_value=before,
        new_value=after,
        field_name="x",
    )
    verdict = enum_conversion_verdict(change, snapshot, snapshot)
    expected = broken and access is not AccessLevel.PRIVATE
    assert verdict is (Verdict.API_BREAK if expected else None)


@pytest.mark.parametrize("profile", ["cpp", "c"])
def test_enum_retyped_to_an_alias_of_a_builtin(profile: str) -> None:
    old, new = _snapshot(profile), _snapshot(profile)
    old.declarations.typedefs = {"Mode": "n::Scoped"}
    new.declarations.typedefs = {"Mode": "Number", "Number": "unsigned char"}
    assert enum_conversion_lost(old, new, "Mode", "Mode", written=True) is (
        profile == "cpp"
    )
    assert enum_conversion_lost(new, old, "Mode", "Mode", written=False) is (
        profile == "cpp"
    )


@pytest.mark.parametrize("other", ["Scoped", "Missing", "int *"])
def test_a_builtin_alias_must_be_unambiguous(other: str) -> None:
    snapshot = _snapshot()
    snapshot.declarations.typedefs_qualified = {"n::A": "int", "m::A": other}
    assert not enum_conversion_lost(snapshot, snapshot, "Loose", "A", written=True)
    assert enum_conversion_lost(snapshot, snapshot, "Loose", "n::A", written=True)


def test_an_alias_of_a_const_builtin_never_allowed_a_store() -> None:
    snapshot = _snapshot()
    snapshot.declarations.typedefs = {"Value": "Alias", "Alias": "const int"}
    assert not enum_conversion_lost(snapshot, snapshot, "Value", "Loose", written=True)
    assert enum_conversion_lost(snapshot, snapshot, "Value", "Other", written=True)


@pytest.mark.parametrize(
    "options, lost",
    [
        ((), False),
        (("-std=c++2b",), True),
        (("-std=c++2b", "-std=c23"), False),
        (("-std=c++17",), False),
    ],
)
def test_explicit_cpp_client_of_c_linkage(options, lost):
    def make(args):
        snap = AbiSnapshot(
            library="l",
            version="1",
            language_profile="cpp",
            ast_compile_args=args,
            ast_resolved_standard="c++2b",
            ast_cplusplus_macro="202302L",
        )
        snap.declarations.enums = [EnumType("Mode", underlying_type="unsigned char")]
        return snap

    old, new = make(("-std=c++2b",)), make(options)
    assert enum_conversion_lost(old, new, "Mode", "unsigned char", written=True) is lost
    assert not enum_conversion_lost(old, new, "Mode", "Mode", written=True)
    new.language_profile = "c"
    assert not enum_conversion_lost(old, new, "Mode", "unsigned char", written=True)
