"""ADR-094 D7: the production ``call`` axis equals the proved model on every
case of the closed fragments E13 (parameter edits) and E14 (return types).

The oracle is the Lean export (``formal/lean/func_fragment_cases.json``,
``ret_fragment_cases.json``): ``call_compatible`` is Lean's ``callCompatible``,
proved for the model and confirmed by execution on gcc and clang
(``formal/FUNC_FRAGMENT.md``, ``formal/RET_FRAGMENT.md``). Each case is
rebuilt here as the ``Function`` declarations abicheck's extractors produce --
parameter names, spelled types, pointer depths and the compiler's ABI fact for
each fundamental slot -- and run through ``call_signature_of`` and
``assess_call_interface``. Struct returns enter as their ``RetShape``, the
classification a snapshot's DWARF facts supply.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from abicheck.compare.call_interface import (
    CLANG_MEMBER_LINKAGE_GENERATION,
    AxisStatus,
    CallSignature,
    assess_call_interface,
    call_signature_of,
    linkage_evidence_reliable,
)
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.call_interface import (
    SYSV_AMD64,
    ArgSlot,
    Rep,
    RetShape,
    ret_shape_of,
)
from abicheck.model.declarations import Function, Param
from abicheck.model.fact import Fact
from abicheck.model.snapshot import AbiSnapshot

FORMAL = Path(__file__).resolve().parent.parent / "formal"


def _load(name: str):  # type: ignore[no-untyped-def]
    path = FORMAL / "experiments" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FUNC = _load("func_fragment")
RET = _load("ret_fragment")

_FACT = {
    "int": AbiFundamental(FundamentalEncoding.SIGNED, 4, 4),
    "long": AbiFundamental(FundamentalEncoding.SIGNED, 8, 8),
    "double": AbiFundamental(FundamentalEncoding.FLOAT, 8, 8),
}
_STRUCT = {
    "struct s2l": RetShape.INT2,
    "struct s2d": RetShape.SSE2,
    "struct s3l": RetShape.MEMORY,
}


def _param(name: str, ty: str) -> Param:
    if ty == "void *":
        return Param(name=name, type="void *", pointer_depth=1)
    return Param(name=name, type=ty, type_abi_fact=Fact.present(_FACT[ty]))


def _function(params: list[tuple[str, str]], ret: str) -> Function:
    kw: dict = {}
    if ret == "void *":
        kw["return_pointer_depth"] = 1
    elif ret in _FACT:
        kw["return_type_abi_fact"] = Fact.present(_FACT[ret])
    return Function(
        name="f",
        mangled="f",
        return_type=ret,
        params=[_param(n, t) for n, t in params],
        is_variadic=False,
        is_extern_c=True,
        contract_attributes=[],
        **kw,
    )


def _sig(params: list[tuple[str, str]], ret: str) -> CallSignature:
    return call_signature_of(
        _function(params, ret), _STRUCT.get(ret), linkage_reliable=True
    )


def test_e13_parameter_edits_match_the_proved_model() -> None:
    rows = FUNC.load_export()["rows"]
    assert len(rows) == 2160
    for r in rows:
        old = _sig(FUNC._parse(r["old_body"]), "int")
        new = _sig(FUNC._parse(r["new_body"]), "int")
        axis = assess_call_interface(old, new, SYSV_AMD64)
        assert axis.status is not AxisStatus.UNKNOWN, (r["id"], axis)
        assert (axis.status is AxisStatus.PRESERVED) == r["call"], (r["id"], axis)


def test_e14_return_type_changes_match_the_proved_model() -> None:
    rows = RET.load_export()["rows"]
    assert len(rows) == 1176
    for r in rows:
        params = [(f"p{j}", t) for j, t in enumerate(r["params"])]
        old, new = _sig(params, r["old"]), _sig(params, r["new"])
        axis = assess_call_interface(old, new, SYSV_AMD64)
        assert axis.status is not AxisStatus.UNKNOWN, (r["id"], axis)
        assert (axis.status is AxisStatus.PRESERVED) == r["call"], (r["id"], axis)


def test_the_408_call_compatible_cases_are_all_preserved() -> None:
    """The cases ADR-094 D8 moves from BREAKING to API_BREAK."""
    n = sum(r["call"] for r in FUNC.load_export()["rows"])
    n += sum(r["call"] for r in RET.load_export()["rows"])
    assert n == 408


@pytest.mark.parametrize(
    ("producer", "generations", "reliable"),
    [
        ("clang", None, True),  # extracted by this process
        ("clang", (CLANG_MEMBER_LINKAGE_GENERATION, 4, 15), True),
        ("clang", (CLANG_MEMBER_LINKAGE_GENERATION - 1, 4, 15), False),
        ("hybrid", (CLANG_MEMBER_LINKAGE_GENERATION - 1, 4, 15), False),
        ("castxml", (CLANG_MEMBER_LINKAGE_GENERATION - 1, 4, 15), True),
    ],
)
def test_a_pre_cutoff_clang_snapshot_cannot_vouch_for_c_linkage(
    producer: str, generations: tuple[int, int, int] | None, reliable: bool
) -> None:
    """Before CLANG_MEMBER_LINKAGE_GENERATION clang stored `is_extern_c=True` and an unmangled
    asm symbol for `extern "C" { struct C { long f(long) asm("plain_f"); }; }`;
    such a stored member looks exactly like a C function."""
    snap = AbiSnapshot(
        library="l", version="1", ast_producer=producer, fact_generations=generations
    )
    assert linkage_evidence_reliable(snap) is reliable
    stored_member = _fn(name="f", mangled="plain_f", params=_long_param())
    sig = call_signature_of(
        stored_member, linkage_reliable=linkage_evidence_reliable(snap)
    )
    want = AxisStatus.PRESERVED if reliable else AxisStatus.UNKNOWN
    assert assess_call_interface(sig, sig, SYSV_AMD64).status is want


def test_a_loaded_pre_cutoff_clang_snapshot_cannot_vouch_for_c_linkage(
    tmp_path: Path,
) -> None:
    """The same stored member, through save -> rewrite the stamped extractor
    generation to the one before the cutoff -> load_snapshot, the path ADR-094 D9's caller takes."""
    from abicheck.serialization import load_snapshot
    from abicheck.storage.snapshot_codec import save_snapshot

    member = _fn(name="f", mangled="plain_f", params=_long_param())
    path = tmp_path / "snap.json"
    save_snapshot(
        AbiSnapshot(library="l", version="1", ast_producer="clang", functions=[member]),
        path,
    )
    doc = json.loads(path.read_text())
    gens = doc["sections"]["provenance"]["payload"]["fact_generations"]
    assert gens["extractor"] >= CLANG_MEMBER_LINKAGE_GENERATION
    assert linkage_evidence_reliable(load_snapshot(path)) is True
    gens["extractor"] = CLANG_MEMBER_LINKAGE_GENERATION - 1
    path.write_text(json.dumps(doc))
    loaded = load_snapshot(path)
    assert linkage_evidence_reliable(loaded) is False
    (stored,) = loaded.declarations.functions
    assert stored.is_extern_c and stored.mangled == "plain_f"
    sig = call_signature_of(stored, linkage_reliable=linkage_evidence_reliable(loaded))
    assert assess_call_interface(sig, sig, SYSV_AMD64).status is AxisStatus.UNKNOWN


def test_linkage_evidence_has_no_default() -> None:
    with pytest.raises(TypeError):
        call_signature_of(_fn())  # type: ignore[call-arg]


# ----------------------------------------------- outside the modelled domain

_I = _FACT["int"]


def _one(ty: str, fact: AbiFundamental | None, depth: int = 0) -> Function:
    p = Param(
        name="p0",
        type=ty,
        pointer_depth=depth,
        **({"type_abi_fact": Fact.present(fact)} if fact else {}),
    )
    return Function(
        name="f",
        mangled="f",
        return_type="void",
        params=[p],
        is_variadic=False,
        is_extern_c=True,
        contract_attributes=[],
    )


@pytest.mark.parametrize(
    ("ty", "fact", "depth"),
    [
        ("unsigned int", AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4), 0),
        ("short", AbiFundamental(FundamentalEncoding.SIGNED, 2, 2), 0),
        ("_Bool", AbiFundamental(FundamentalEncoding.BOOLEAN, 1, 1), 0),
        ("_Float16", AbiFundamental(FundamentalEncoding.FLOAT, 2, 2), 0),
        ("long double", AbiFundamental(FundamentalEncoding.FLOAT, 16, 16), 0),
        ("struct S", None, 0),  # by value: no fundamental fact
        ("int", None, 0),  # fact not collected
        ("int S::*", None, 1),  # member pointer
        ("void (*)(int)", None, 1),  # function pointer: not modelled
    ],
)
def test_a_slot_outside_the_domain_is_unknown(
    ty: str, fact: AbiFundamental | None, depth: int
) -> None:
    old = call_signature_of(_one(ty, fact, depth), linkage_reliable=True)
    new = call_signature_of(_fn(), linkage_reliable=True)
    assert assess_call_interface(old, new, SYSV_AMD64).status is AxisStatus.UNKNOWN


def test_a_float_argument_is_modelled_and_a_float_result_is_not() -> None:
    """``formal/lean/AbiLean/SyclEvolution.lean`` places ``float`` arguments, and
    ``tests/test_signature_evolution.py`` runs them; nothing ran a ``float`` result."""
    fact = AbiFundamental(FundamentalEncoding.FLOAT, 4, 4)
    old = call_signature_of(_one("float", fact, 0), linkage_reliable=True)
    new = call_signature_of(_fn(), linkage_reliable=True)
    status = assess_call_interface(old, new, SYSV_AMD64).status
    assert status is AxisStatus.PRESERVED
    assert ret_shape_of(Fact.present(fact), 0, "float") is None


def _fn(**kw) -> Function:  # type: ignore[no-untyped-def]
    base: dict = {
        "name": "f",
        "mangled": "f",
        "return_type": "void",
        "is_variadic": False,
        "is_extern_c": True,
        "contract_attributes": [],
    }
    base.update(kw)
    return Function(**base)


def test_only_sysv_amd64_is_modelled() -> None:
    sig = call_signature_of(
        _fn(params=[Param(name="a", type="int", type_abi_fact=Fact.present(_I))]),
        linkage_reliable=True,
    )
    for abi in ("win64", "aapcs64", "x32", ""):
        assert assess_call_interface(sig, sig, abi).status is AxisStatus.UNKNOWN


@pytest.mark.parametrize("variadic", [True, None])
def test_variadic_or_unknown_variadic_is_unknown(variadic: bool | None) -> None:
    old = call_signature_of(_fn(is_variadic=variadic), linkage_reliable=True)
    new = call_signature_of(_fn(), linkage_reliable=True)
    assert assess_call_interface(old, new, SYSV_AMD64).status is AxisStatus.UNKNOWN


@pytest.mark.parametrize("names", [["", "b"], ["a", "a"]])
def test_unmatchable_parameter_names_are_unknown(names: list[str]) -> None:
    ps = [Param(name=n, type="int", type_abi_fact=Fact.present(_I)) for n in names]
    sig = call_signature_of(_fn(params=ps), linkage_reliable=True)
    ps[1] = Param(
        name=ps[1].name, type="double", type_abi_fact=Fact.present(_FACT["double"])
    )
    other = call_signature_of(_fn(params=ps), linkage_reliable=True)
    # A name never reaches the call: equal slots pair by position. Any other
    # pair of lists needs names to say which slot moved.
    assert assess_call_interface(sig, sig, SYSV_AMD64).status is AxisStatus.PRESERVED
    assert assess_call_interface(sig, other, SYSV_AMD64).status is AxisStatus.UNKNOWN


_E = FundamentalEncoding


@pytest.mark.parametrize(
    ("fact", "status"),
    [
        (AbiFundamental(_E.BOOLEAN, 1, 1), AxisStatus.PRESERVED),
        (AbiFundamental(_E.SIGNED, 2, 2), AxisStatus.PRESERVED),
        (AbiFundamental(_E.UNSIGNED, 8, 8), AxisStatus.PRESERVED),
        (AbiFundamental(_E.FLOAT, 4, 4), AxisStatus.PRESERVED),
        # The caller has to pop an x87 result it does not know of.
        (AbiFundamental(_E.X87_EXTENDED, 16, 16), AxisStatus.UNKNOWN),
        (AbiFundamental(_E.SIGNED, 16, 16), AxisStatus.UNKNOWN),
        (AbiFundamental(_E.FLOAT, 8, 8, lanes=2), AxisStatus.UNKNOWN),
        (None, AxisStatus.UNKNOWN),
    ],
)
def test_a_void_caller_ignores_any_scalar_register_result(
    fact: AbiFundamental | None, status: AxisStatus
) -> None:
    returned = Fact.present(fact) if fact else None
    new = call_signature_of(
        _fn(return_type="T", return_type_abi_fact=returned), linkage_reliable=True
    )
    void = call_signature_of(_fn(), linkage_reliable=True)
    assert assess_call_interface(void, new, SYSV_AMD64).status is status
    # A caller that reads such a result still needs its form.
    integer = _fn(return_type="int", return_type_abi_fact=Fact.present(_I))
    for old in (new, call_signature_of(integer, linkage_reliable=True)):
        axis = assess_call_interface(old, new, SYSV_AMD64)
        assert axis.status is AxisStatus.UNKNOWN


def test_a_bool_result_needs_no_layout_fact() -> None:
    """Clang states no size for ``bool``; the ABI fixes it."""
    void = call_signature_of(_fn(), linkage_reliable=True)
    for spelling, status in (
        ("bool", AxisStatus.PRESERVED),
        ("_Bool", AxisStatus.PRESERVED),
        ("Status", AxisStatus.UNKNOWN),
    ):
        new = call_signature_of(_fn(return_type=spelling), linkage_reliable=True)
        assert assess_call_interface(void, new, SYSV_AMD64).status is status


def test_stack_passed_arguments_are_unknown() -> None:
    seven = tuple(ArgSlot(f"p{i}", Rep.I64) for i in range(7))
    sig = CallSignature(seven, RetShape.VOID, False)
    assert assess_call_interface(sig, sig, SYSV_AMD64).status is AxisStatus.UNKNOWN
    # A hidden sret pointer uses one of the six INTEGER registers.
    six = CallSignature(seven[:6], RetShape.MEMORY, False)
    assert assess_call_interface(six, six, SYSV_AMD64).status is AxisStatus.UNKNOWN


@pytest.mark.parametrize("shape", [RetShape.INT2, RetShape.SSE2, RetShape.MEMORY])
def test_two_struct_returns_of_one_class_are_unknown(shape: RetShape) -> None:
    """The shape does not carry member layout ({long,long} vs {int,int,long})."""
    sig = CallSignature((), shape, False)
    assert assess_call_interface(sig, sig, SYSV_AMD64).status is AxisStatus.UNKNOWN


def test_a_renamed_parameter_errs_towards_broken() -> None:
    old = CallSignature((ArgSlot("a", Rep.I32),), RetShape.VOID, False)
    new = CallSignature((ArgSlot("b", Rep.I32),), RetShape.VOID, False)
    axis = assess_call_interface(old, new, SYSV_AMD64)
    assert axis.status is AxisStatus.BROKEN
    assert "new" in axis.reason


def test_preserved_reason_names_the_removed_parameter() -> None:
    old = CallSignature(
        (ArgSlot("a", Rep.I32), ArgSlot("b", Rep.F64)), RetShape.VOID, False
    )
    new = CallSignature((ArgSlot("b", Rep.F64),), RetShape.I32, False)
    axis = assess_call_interface(old, new, SYSV_AMD64)
    assert axis.status is AxisStatus.PRESERVED
    assert (
        "a are ignored" in axis.reason and "never reads the new result" in axis.reason
    )


def _long_param() -> list[Param]:
    return [Param(name="a", type="long", type_abi_fact=Fact.present(_FACT["long"]))]


@pytest.mark.parametrize(
    ("old_attrs", "new_attrs"),
    [(["ms_abi"], ["ms_abi"]), (["sysv_abi"], ["ms_abi"]), (None, [])],
)
def test_a_non_default_or_uncaptured_convention_is_unknown(
    old_attrs: list[str] | None, new_attrs: list[str] | None
) -> None:
    old = call_signature_of(
        _fn(params=_long_param(), contract_attributes=old_attrs), linkage_reliable=True
    )
    new = call_signature_of(
        _fn(params=_long_param(), contract_attributes=new_attrs), linkage_reliable=True
    )
    axis = assess_call_interface(old, new, SYSV_AMD64)
    assert axis.status is AxisStatus.UNKNOWN, axis


def test_explicit_sysv_abi_is_the_default_convention() -> None:
    old = call_signature_of(
        _fn(params=_long_param(), contract_attributes=["sysv_abi", "nonnull"]),
        linkage_reliable=True,
    )
    new = call_signature_of(_fn(params=_long_param()), linkage_reliable=True)
    assert assess_call_interface(old, new, SYSV_AMD64).status is AxisStatus.PRESERVED


def test_a_possible_member_function_is_unknown() -> None:
    """static long C::f(long) -> long C::f(long) adds an implicit this. A
    member keeps its `_Z` symbol even under extern "C", and a non-extern-C
    function with a bare symbol may be an uninstantiated template method."""
    for mangled, extern_c in (("_ZN1C1fEl", False), ("f", False), ("_ZN1C1fEl", True)):
        old = call_signature_of(
            _fn(
                mangled=mangled,
                params=_long_param(),
                is_static=True,
                is_extern_c=extern_c,
            ),
            linkage_reliable=True,
        )
        new = call_signature_of(
            _fn(mangled=mangled, params=_long_param(), is_extern_c=extern_c),
            linkage_reliable=True,
        )
        axis = assess_call_interface(old, new, SYSV_AMD64)
        assert axis.status is AxisStatus.UNKNOWN and "implicit this" in axis.reason, (
            mangled
        )
    c = call_signature_of(_fn(params=_long_param()), linkage_reliable=True)
    assert assess_call_interface(c, c, SYSV_AMD64).status is AxisStatus.PRESERVED
