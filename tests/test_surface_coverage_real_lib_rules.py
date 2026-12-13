"""ADR-096 coverage rules for residual shapes measured on real libraries.

Each rule is checked on the shape it targets and on the nearest shape it
must leave alone, so a rule that widens past its evidence fails here.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.compare.surface_coverage import classify_coverage
from abicheck.compare.surface_delta import SurfaceDifference


def _change(kind: str, symbol: str = "", **extra: object) -> SimpleNamespace:
    fields: dict[str, Any] = {
        "qualified_name": None,
        "caused_by_type": None,
        "affected_symbols": None,
        "old_value": None,
        "new_value": None,
    }
    fields.update(extra)
    return SimpleNamespace(kind=SimpleNamespace(value=kind), symbol=symbol, **fields)


def _cover(diff: SurfaceDifference, *changes: SimpleNamespace) -> tuple[Any, Any]:
    [cov] = classify_coverage([diff], changes)
    return cov.rule, cov.scope_reason


def _fact(value: object) -> dict[str, object]:
    return {"status": "present", "value": value}


def _record(*, visibility: str, exported: object, contract: object) -> dict[str, Any]:
    return {
        "visibility": visibility,
        "binary_exported_fact": exported,
        "in_public_contract_fact": contract,
    }


_UNKNOWN = {"status": "not_collected", "value": None}


# -- hidden, unexported declarations (dependency / internal headers) -------


@pytest.mark.parametrize("section", ["functions", "variables"])
@pytest.mark.parametrize("added", [True, False])
@pytest.mark.parametrize("contract", [_UNKNOWN, _fact(False)])
def test_hidden_unexported_record_is_out_of_scope(
    section: str, added: bool, contract: dict[str, object]
) -> None:
    record = _record(visibility="hidden", exported=_fact(False), contract=contract)
    diff = SurfaceDifference(
        ("declarations", section, "AbslInternalSpinLockDelay"),
        "",
        None if added else record,
        record if added else None,
    )
    assert _cover(diff) == ("scope", "hidden_unexported_declaration")


@pytest.mark.parametrize(
    "record",
    [
        # exported: the symbol detectors own it
        _record(visibility="hidden", exported=_fact(True), contract=_UNKNOWN),
        # export unknown: never taken as "not exported"
        _record(visibility="hidden", exported=_UNKNOWN, contract=_UNKNOWN),
        # public visibility
        _record(visibility="public", exported=_fact(False), contract=_UNKNOWN),
        # in the public contract
        _record(visibility="hidden", exported=_fact(False), contract=_fact(True)),
    ],
)
def test_other_unexported_records_stay_residual(record: dict[str, Any]) -> None:
    diff = SurfaceDifference(("declarations", "functions", "f"), "", record, None)
    assert _cover(diff) == (None, None)


def test_a_field_change_of_a_hidden_record_stays_residual() -> None:
    diff = SurfaceDifference(
        ("declarations", "functions", "f"), "return_type", "a", "b"
    )
    assert _cover(diff) == (None, None)


# -- deprecation message text ----------------------------------------------


@pytest.mark.parametrize("field", ["deprecated", "deprecated_fact.value"])
def test_a_reworded_deprecation_is_out_of_scope(field: str) -> None:
    diff = SurfaceDifference(
        ("declarations", "functions", "SSL_CTX_flush_sessions"),
        field,
        "Since OpenSSL 3.4;not Y2038-safe",
        "Since OpenSSL 3.4; not Y2038-safe",
    )
    assert _cover(diff) == ("scope", "deprecation_message_only")


@pytest.mark.parametrize(("old", "new"), [("", "use g()"), ("use g()", None)])
def test_gaining_or_losing_deprecation_stays_residual(old: Any, new: Any) -> None:
    diff = SurfaceDifference(("declarations", "functions", "f"), "deprecated", old, new)
    assert _cover(diff) == (None, None)


# -- bare-name typedef index -------------------------------------------------


def _tq(name: str, old: Any, new: Any) -> SurfaceDifference:
    return SurfaceDifference(("declarations",), f"typedefs_qualified.{name}", old, new)


def _bare(leaf: str, old: Any, new: Any) -> SurfaceDifference:
    return SurfaceDifference(("declarations",), f"typedefs.{leaf}", old, new)


def test_bare_entry_moved_by_a_stdlib_alias_is_out_of_scope() -> None:
    diffs = [
        _bare("other", None, "allocator<char32_t>"),
        _tq(
            "__gnu_cxx::__alloc_traits<std::allocator<char32_t>>::rebind<char32_t>::other",
            None,
            "allocator<char32_t>",
        ),
    ]
    cover = classify_coverage(diffs, [])
    assert (cover[0].rule, cover[0].scope_reason) == (
        "scope",
        "bare_typedef_index_collision",
    )


def test_bare_entry_of_a_changed_library_alias_stays_residual() -> None:
    diffs = [_bare("handle_t", "int", "long"), _tq("lib::handle_t", "int", "long")]
    cover = classify_coverage(diffs, [])
    assert cover[0].rule is None


def test_bare_entry_of_a_global_c_alias_stays_residual() -> None:
    diffs = [_bare("size_type", None, "int"), _tq("size_type", None, "int")]
    assert classify_coverage(diffs, [])[0].rule is None


# -- rpath / runpath ---------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        ("rpath_changed", "elf.rpath"),
        ("runpath_changed", "elf.runpath"),
        ("rpath_type_changed", "elf.rpath"),
        ("rpath_type_changed", "elf.runpath"),
    ],
)
def test_rpath_findings_explain_their_field(kind: str, field: str) -> None:
    diff = SurfaceDifference(("binary",), field, "$ORIGIN/.", "$ORIGIN/")
    assert _cover(diff, _change(kind, "DT_RPATH"))[0] == "kind_field"


def test_an_rpath_finding_does_not_explain_runpath() -> None:
    diff = SurfaceDifference(("binary",), "elf.runpath", "a", "b")
    assert _cover(diff, _change("rpath_changed", "DT_RPATH"))[0] is None


# -- the new mangling of a parameter-list change -----------------------------

_OLD = "_ZN6google8protobuf8internal17HandleAddOverflowEii"
_NEW = "_ZN6google8protobuf8internal17HandleAddOverflowEN4absl12lts_202608176int128ES4_"
_OVERLOAD = "_ZN6google8protobuf8internal17HandleAddOverflowEdd"  # (double, double)


def _reparam() -> SimpleNamespace:
    return _change(
        "func_params_changed",
        _OLD,
        old_value="(int, int)",
        new_value="(absl::lts_20260817::int128, absl::lts_20260817::int128)",
    )


@pytest.mark.parametrize(
    "section", [("declarations", "functions"), ("binary", "elf.symbols")]
)
def test_the_new_mangling_of_a_reparameterised_function_is_explained(
    section: tuple[str, str],
) -> None:
    diff = SurfaceDifference((*section, _NEW), "", None, {})
    assert _cover(diff, _reparam())[0] == "named"


def test_an_unrelated_overload_added_with_it_stays_residual() -> None:
    diff = SurfaceDifference(("declarations", "functions", _OVERLOAD), "", None, {})
    assert _cover(diff, _reparam())[0] is None


def test_a_removed_new_mangling_is_not_explained_by_the_change() -> None:
    diff = SurfaceDifference(("declarations", "functions", _NEW), "", {}, None)
    assert _cover(diff, _reparam())[0] is None


# -- inline template instances the library stopped emitting -----------------

_INLINE = {"status": "present", "value": True}
_NOT_INLINE = {"status": "present", "value": False}


def _inline_record(*, inline: object, exported: object) -> dict[str, Any]:
    return {
        "visibility": "hidden",
        "is_inline_fact": inline,
        "binary_exported_fact": exported,
        "in_public_contract_fact": _fact(True),
    }


@pytest.mark.parametrize(
    "label",
    [
        "_ZN6google8protobuf8internal7HeapRepILm16EE6SizeOfEv",  # class tmpl member
        "_ZN3fmt3v126detail11to_unsignedIxEENSt13make_unsignedIT_E4typeES4_",  # fn tmpl
    ],
)
@pytest.mark.parametrize("removed", [True, False])
def test_an_unemitted_inline_template_instance_is_out_of_scope(
    label: str, removed: bool
) -> None:
    rec = _inline_record(inline=_INLINE, exported=_fact(False))
    diff = SurfaceDifference(
        ("declarations", "functions", label),
        "",
        rec if removed else None,
        None if removed else rec,
    )
    assert _cover(diff) == ("scope", "inline_instantiation_not_emitted")


@pytest.mark.parametrize(
    ("label", "inline", "exported"),
    [
        # a plain inline function (no template instance) leaving is API
        ("_ZN3fmt3v126detail11to_unsignedEx", _INLINE, _fact(False)),
        # not inline: consumers do not emit their own copy
        (
            "_ZN6google8protobuf8internal7HeapRepILm16EE6SizeOfEv",
            _NOT_INLINE,
            _fact(False),
        ),
        # exported: the symbol detectors own it
        ("_ZN6google8protobuf8internal7HeapRepILm16EE6SizeOfEv", _INLINE, _fact(True)),
        # unknown inline-ness is not taken as inline
        (
            "_ZN6google8protobuf8internal7HeapRepILm16EE6SizeOfEv",
            _UNKNOWN,
            _fact(False),
        ),
    ],
)
def test_other_instances_stay_residual(label: str, inline: Any, exported: Any) -> None:
    rec = _inline_record(inline=inline, exported=exported)
    diff = SurfaceDifference(("declarations", "functions", label), "", rec, None)
    assert _cover(diff) == (None, None)
