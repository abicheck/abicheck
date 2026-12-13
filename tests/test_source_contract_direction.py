"""Source-contract changes are classified by direction, never as layout breaks.

Regressions for the GCC/Clang catalog audit (case186, case207, case30,
case95, case109). Each test states the invariant over a small exhaustive
domain against an independent oracle written from the language rules, not
from the detector's own helpers:

* a qualifier behind a parameter's pointer/reference: gained by the single
  pointee -> function-pointer consumers only (risk); lost, or gained deeper
  -> direct callers (API break); never FUNC_PARAMS_CHANGED;
* ``restrict`` added -> risk, removed -> compatible;
* a by-value field qualifier is reported by its dedicated kind and never as
  TYPE_FIELD_TYPE_CHANGED;
* a never-exported, compiler-generated special member vanishing is a source
  break, never FUNC_REMOVED;
* typedef/type removal alone is a source break;
* a parameter respelled from a typedef to the canonical type the unchanged
  Itanium name encodes is no parameter change.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.checker_policy import API_BREAK_KINDS, BREAKING_KINDS, RISK_KINDS
from abicheck.compare.parameter_facts import _qualifier_levels
from abicheck.extract.surface_fact_producers import header_ast_surface_facts
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)


def _snap(**kwargs: object) -> AbiSnapshot:
    base: dict[str, object] = dict(library="lib.so", version="1", from_headers=True)
    base.update(kwargs)
    return AbiSnapshot(**base)  # type: ignore[arg-type]


def _fn(params: list[Param], *, name: str = "f", mangled: str = "f") -> Function:
    return Function(
        name=name,
        mangled=mangled,
        return_type="void",
        params=params,
        visibility=Visibility.PUBLIC,
    )


def _kinds(result: object) -> set[ChangeKind]:
    return {c.kind for c in result.changes}  # type: ignore[attr-defined]


# --- pointee qualifiers ------------------------------------------------------

_BASE = "char"
# (qualifiers on the pointee, qualifiers on the first pointer) for a T ** ;
# and qualifiers on the pointee for a T *.
_Q = [(), ("const",), ("volatile",), ("const", "volatile")]


def _spell1(q: tuple[str, ...]) -> str:
    return " ".join([*q, _BASE]) + " *"


def _spell2(q0: tuple[str, ...], q1: tuple[str, ...]) -> str:
    return " ".join([*q0, _BASE]) + " *" + (" " + " ".join(q1) if q1 else "") + " *"


def _oracle1(old: tuple[str, ...], new: tuple[str, ...]) -> ChangeKind | None:
    if set(old) == set(new):
        return None
    if set(old) <= set(new):
        return ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED  # T* -> cv T*
    return ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED


@pytest.mark.parametrize(("old", "new"), list(itertools.product(_Q, _Q)))
def test_single_level_pointee_qualifier(old: tuple, new: tuple) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="p", type=_spell1(old))])]),
        _snap(functions=[_fn([Param(name="p", type=_spell1(new))])]),
    )
    kinds = _kinds(result)
    assert ChangeKind.FUNC_PARAMS_CHANGED not in kinds
    want = _oracle1(old, new)
    got = kinds & {
        ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
    }
    assert got == ({want} if want else set())


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ((_Q[0], _Q[0]), (_Q[1], _Q[0])),  # char ** -> const char **: not implicit
        ((_Q[0], _Q[0]), (_Q[0], _Q[1])),  # char ** -> char *const *
        ((_Q[1], _Q[1]), (_Q[0], _Q[1])),  # lost the innermost const
    ],
)
def test_deeper_pointee_qualifier_breaks_direct_callers(old: tuple, new: tuple) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="p", type=_spell2(*old))])]),
        _snap(functions=[_fn([Param(name="p", type=_spell2(*new))])]),
    )
    kinds = _kinds(result)
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED in kinds
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED not in kinds
    assert ChangeKind.FUNC_PARAMS_CHANGED not in kinds


_PARAM_POINTEE = {
    ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
    ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
}


@pytest.mark.parametrize(
    ("old", "new", "want"),
    [
        # Pointer/reference to an array (grouped declarator, clang's spelling).
        # C17 has no T (*)[N] -> const T (*)[N] conversion (6.7.3p10), so a
        # gained element qualifier breaks direct C callers.
        (
            "char (*)[2]",
            "const char (*)[2]",
            ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
        ),
        (
            "const char (*)[2]",
            "char (*)[2]",
            ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
        ),
        # A reference to an array (C++ only) binds the more-qualified array
        # directly: gaining a qualifier widens, losing one breaks.
        (
            "int (&)[4]",
            "volatile int (&)[4]",
            ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
        ),
        (
            "volatile int (&)[4]",
            "int (&)[4]",
            ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
        ),
        # Negative controls: top-level const, different element type or bound.
        ("char (*)[2]", "char (* const)[2]", None),
        ("char (*)[2]", "int (*)[2]", None),
        ("char (*)[2]", "const char (*)[3]", None),
        ("void (*)(char *)", "void (*)(const char *)", None),
    ],
)
def test_grouped_array_declarator_pointee(
    old: str, new: str, want: ChangeKind | None
) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="p", type=old)])]),
        _snap(functions=[_fn([Param(name="p", type=new)])]),
    )
    assert _kinds(result) & _PARAM_POINTEE == ({want} if want else set())


def test_reference_binding_widened_is_the_risk_direction() -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="r", type="Widget &")])]),
        _snap(functions=[_fn([Param(name="r", type="const Widget &")])]),
    )
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED in _kinds(result)


def test_pointee_qualifier_verdicts() -> None:
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED in RISK_KINDS
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED in API_BREAK_KINDS
    assert ChangeKind.PARAM_RESTRICT_ADDED in RISK_KINDS
    assert ChangeKind.PARAM_RESTRICT_CHANGED not in RISK_KINDS | API_BREAK_KINDS


def test_header_less_side_reports_no_pointee_change() -> None:
    old = _snap(functions=[_fn([Param(name="p", type="char *")])], from_headers=False)
    new = _snap(functions=[_fn([Param(name="p", type="const char *")])])
    assert not _kinds(compare(old, new)) & {
        ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
    }


# --- restrict ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"), list(itertools.product([False, True], repeat=2))
)
def test_restrict_direction(old: bool, new: bool) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="p", type="float *", is_restrict=old)])]),
        _snap(functions=[_fn([Param(name="p", type="float *", is_restrict=new)])]),
    )
    kinds = _kinds(result)
    want = (
        set()
        if old == new
        else {
            ChangeKind.PARAM_RESTRICT_ADDED
            if new
            else ChangeKind.PARAM_RESTRICT_CHANGED
        }
    )
    assert (
        kinds & {ChangeKind.PARAM_RESTRICT_ADDED, ChangeKind.PARAM_RESTRICT_CHANGED}
        == want
    )
    assert ChangeKind.FUNC_PARAMS_CHANGED not in kinds


# --- by-value field qualifiers -----------------------------------------------


def _record(field_type: str) -> RecordType:
    # As both header backends report it: the spelling plus explicit flags.
    return RecordType(
        name="Cfg",
        kind="struct",
        size_bits=32,
        fields=[
            TypeField(
                name="rate",
                type=field_type,
                offset_bits=0,
                is_const="const" in field_type.split(),
                is_volatile="volatile" in field_type.split(),
            )
        ],
    )


@pytest.mark.parametrize(
    ("old", "new", "kind", "band"),
    [
        ("int", "const int", ChangeKind.FIELD_BECAME_CONST, API_BREAK_KINDS),
        ("const int", "int", ChangeKind.FIELD_LOST_CONST, None),
        ("int", "volatile int", ChangeKind.FIELD_BECAME_VOLATILE, RISK_KINDS),
        ("volatile int", "int", ChangeKind.FIELD_LOST_VOLATILE, RISK_KINDS),
    ],
)
def test_field_qualifier_is_not_a_field_type_change(
    old: str, new: str, kind: ChangeKind, band: frozenset | None
) -> None:
    result = compare(_snap(types=[_record(old)]), _snap(types=[_record(new)]))
    kinds = _kinds(result)
    assert kind in kinds
    assert ChangeKind.TYPE_FIELD_TYPE_CHANGED not in kinds
    assert not kinds & BREAKING_KINDS
    if band is not None:
        assert kind in band


# --- compiler-generated members ---------------------------------------------


@pytest.mark.parametrize(
    ("generated", "expected"),
    [
        # castxml `artificial="1"`: generated inline in every consumer that
        # uses it -- its disappearance is a source break.
        (True, ChangeKind.INLINE_FUNCTION_REMOVED),
        # Unknown provenance keeps the conservative binary removal.
        (None, ChangeKind.FUNC_REMOVED),
    ],
)
def test_vanished_special_member(generated: bool | None, expected: ChangeKind) -> None:
    # As CastXML reports an implicit constructor: a placeholder key no
    # export table can confirm or deny, judged public by its header.
    ctor = Function(
        name="Cfg",
        mangled="__abicheck_ctor__Cfg()",
        return_type="",
        params=[],
        visibility=Visibility.HIDDEN,
        is_compiler_generated=generated,
        **header_ast_surface_facts(
            exported=None, judged_public=True, producer="castxml"
        ),
    )
    kinds = _kinds(compare(_snap(functions=[ctor]), _snap(functions=[])))
    assert expected in kinds
    assert kinds & {ChangeKind.FUNC_REMOVED, ChangeKind.INLINE_FUNCTION_REMOVED} == {
        expected
    }


# --- typedef / type removal --------------------------------------------------


def test_removal_kinds_are_source_breaks() -> None:
    for kind in (
        ChangeKind.TYPEDEF_REMOVED,
        ChangeKind.TYPE_REMOVED,
        ChangeKind.TAG_TYPE_RENAMED,
    ):
        assert kind in API_BREAK_KINDS
        assert kind not in BREAKING_KINDS


# --- typedef respelled under an unchanged Itanium name ----------------------


@pytest.mark.parametrize(
    ("old", "new", "mangled", "changed"),
    [
        # Respelled: the mangled name encodes `unsigned long` on both sides.
        ("size_type", "long unsigned int", "_ZN2ns5alloc8allocateEm", False),
        ("long unsigned int", "size_type", "_ZN2ns5alloc8allocateEm", False),
        ("ns::alloc::size_type", "unsigned long", "_ZN2ns5alloc8allocateEm", False),
        # A real change the stale key cannot excuse: neither side is a
        # typedef-like name, or the encoded type matches neither side.
        ("int", "long long", "_Z1fi", True),
        ("size_type", "double", "_ZN2ns5alloc8allocateEm", True),
        # Pointer level changed on a record (the stale key still encodes
        # `Cfg*`): `Cfg` is the encoded type's own name, not another name
        # for it -- in either direction, and for references too.
        ("Cfg*", "Cfg", "_Z4initP3Cfg", True),
        ("Cfg", "Cfg*", "_Z4initP3Cfg", True),
        ("Cfg&", "Cfg", "_Z4initR3Cfg", True),
        ("ns::Cfg", "ns::Cfg*", "_Z4initPN2ns3CfgE", True),
        # extern "C": no parameter encoding, nothing is excused.
        ("size_type", "long unsigned int", "allocate", True),
    ],
)
def test_typedef_respelling_under_unchanged_mangled_name(
    old: str, new: str, mangled: str, changed: bool
) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="n", type=old)], mangled=mangled)]),
        _snap(functions=[_fn([Param(name="n", type=new)], mangled=mangled)]),
    )
    assert (ChangeKind.FUNC_PARAMS_CHANGED in _kinds(result)) is changed


def test_pointee_const_added_overall_verdict_is_risk() -> None:
    result = compare(
        _snap(
            functions=[
                _fn(
                    [Param(name="data", type="char *")],
                    name="send_buffer",
                    mangled="send_buffer",
                )
            ]
        ),
        _snap(
            functions=[
                _fn(
                    [Param(name="data", type="const char *")],
                    name="send_buffer",
                    mangled="send_buffer",
                )
            ]
        ),
    )
    assert result.verdict == Verdict.COMPATIBLE_WITH_RISK


# --- qualifier-level reading of a canonical spelling ------------------------


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        # No indirection: a top-level qualifier is not part of the type.
        ("const int", None),
        ("int", None),
        # Level 0 is the innermost pointee; a top-level qualifier is dropped.
        ("const char *", (frozenset({("const", 0)}), 1)),
        ("char * const", (frozenset(), 1)),
        ("const char * const *", (frozenset({("const", 0), ("const", 1)}), 2)),
        ("volatile int &", (frozenset({("volatile", 0)}), 1)),
        # Template arguments are opaque: their qualifiers belong to the
        # argument, never to this parameter's own levels.
        ("std::vector<const int> *", (frozenset(), 1)),
        ("std::map<const char *, int> const *", (frozenset({("const", 0)}), 1)),
    ],
)
def test_qualifier_levels(spelling: str, expected: object) -> None:
    assert _qualifier_levels(spelling) == expected


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Same qualifiers, different spelling order: no change.
        ("const char *", "char const *"),
        # Only a top-level (by-value) qualifier differs: not a pointee change.
        ("char *", "char * const"),
    ],
)
def test_no_pointee_change_without_a_pointee_difference(old: str, new: str) -> None:
    result = compare(
        _snap(functions=[_fn([Param(name="p", type=old)])]),
        _snap(functions=[_fn([Param(name="p", type=new)])]),
    )
    kinds = _kinds(result)
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED not in kinds
    assert ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED not in kinds


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Both spellings name both qualifiers: the same type, reordered.
        ("const volatile int", "const int volatile"),
        ("const volatile S", "const S volatile"),
    ],
)
def test_field_qualifier_reorder_is_not_a_field_type_change(old: str, new: str) -> None:
    from abicheck.diff_types import _field_type_genuinely_changed

    assert not _field_type_genuinely_changed(old, new, cv_facts_reliable=True)
