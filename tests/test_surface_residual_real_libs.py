"""ADR-096: the measurement's residual on real libraries (libpng, fmt,
oneTBB) -- each rule here is tested on several sibling shapes, against
hand-written expectations rather than the rule's own helpers."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from abicheck.compare.surface_coverage import classify_coverage
from abicheck.compare.surface_delta import SurfaceDifference, surface_differences
from abicheck.compare.surface_names import name_key


def _doc(funcs: list[dict]) -> dict:
    return {"sections": {"declarations": {"payload": {"functions": funcs}}}}


def _change(kind: str, symbol: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        kind=SimpleNamespace(value=kind),
        symbol=symbol,
        qualified_name=None,
        caused_by_type=None,
        affected_symbols=None,
    )


def _cov(diff: SurfaceDifference, *changes: SimpleNamespace, **kw: object):
    [cov] = classify_coverage([diff], changes, **kw)
    return cov


# --- Records sharing an identity key (oneTBB) ------------------------------

_DUP = [
    {"mangled": "_Z1fv", "name": "f", "return_type": "int"},
    {"mangled": "_Z1fv", "name": "f", "return_type": "long"},
    {"mangled": "_Z1gv", "name": "g", "return_type": "void"},
]


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_records_sharing_a_key_compare_as_a_multiset(order: tuple[int, ...]) -> None:
    assert surface_differences(_doc(_DUP), _doc([_DUP[i] for i in order])) == []


@pytest.mark.parametrize(
    ("new", "changed"),
    [
        # one of two same-key records changed
        ([_DUP[0], {**_DUP[1], "return_type": "char"}, _DUP[2]], {"_Z1fv"}),
        # one of two same-key records dropped
        ([_DUP[0], _DUP[2]], {"_Z1fv"}),
        # a unique record changed next to a duplicated one
        ([_DUP[0], _DUP[1], {**_DUP[2], "return_type": "int"}], {"_Z1gv"}),
    ],
)
def test_a_change_among_same_key_records_is_reported_once(
    new: list[dict], changed: set[str]
) -> None:
    diffs = surface_differences(_doc(_DUP), _doc(new))
    assert {d.entity[-1] for d in diffs} == changed


# --- Integer-literal spelling in template arguments ------------------------


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("ns::tag<end, 1ul>", "ns::tag<end, 1>", True),
        ("ns::tag<2ULL>", "ns::tag<2>", True),
        ("ns::tag<3u>", "ns::tag<3l>", True),
        ("ns::tag<1>", "ns::tag<2>", False),
        ("ns::v1ul", "ns::v1", False),  # a suffix only after a literal
        ("ns::tag<x1ul>", "ns::tag<x1>", False),
    ],
)
def test_integer_suffixes_do_not_split_a_name(a: str, b: str, same: bool) -> None:
    assert (name_key(a) == name_key(b)) is same


# --- A compiler-generated member spelled with its header-side owner (fmt) --


def _generated(owner_spelling: str) -> SurfaceDifference:
    record = {
        "is_compiler_generated": True,
        "params": [{"type_identities_fact": {"value": [owner_spelling]}}],
    }
    return SurfaceDifference(
        ("declarations", "functions", "_ZN3fmt3v126detail6bufferIcEaSERKS3_"),
        "",
        None,
        record,
    )


@pytest.mark.parametrize(
    ("finding", "rule"),
    [
        ("fmt::detail::buffer<char>", "owner"),
        ("fmt::v12::detail::buffer<char>", "owner"),
        ("fmt::detail::buffer<wchar_t>", None),
        ("fmt::detail::other<char>", None),
    ],
)
def test_a_generated_member_is_owned_by_its_header_spelling(
    finding: str, rule: str | None
) -> None:
    diff = _generated("fmt::detail::buffer<char>")
    assert _cov(diff, _change("type_added", finding)).rule == rule


def test_a_hand_written_member_does_not_borrow_a_param_owner() -> None:
    diff = _generated("fmt::detail::buffer<char>")
    diff = SurfaceDifference(
        diff.entity, "", None, {**diff.new, "is_compiler_generated": False}
    )
    assert _cov(diff, _change("type_added", "fmt::detail::buffer<char>")).residual


# --- Members of a record the public surface never reaches (fmt) ------------


@pytest.mark.parametrize(
    ("label", "record", "out_of_scope"),
    [
        ("_ZN2ns4ImplC2Ev", {"binary_exported_fact": {"value": False}}, True),
        ("__abicheck_ctor__ns::Impl(const Impl&)", {}, True),
        ("~ns::Impl", {}, True),
        # exported: a member of a private type is still a symbol consumers bind
        ("_ZN2ns4ImplC2Ev", {"binary_exported_fact": {"value": True}}, False),
        # unknown export state: never presumed unexported
        ("_ZN2ns4ImplC2Ev", {}, False),
        # a public record's unexported member stays in scope
        ("_ZN2ns6PublicC2Ev", {"binary_exported_fact": {"value": False}}, False),
    ],
)
def test_an_unexported_member_of_a_private_record_is_out_of_scope(
    label: str, record: dict, out_of_scope: bool
) -> None:
    diff = SurfaceDifference(("declarations", "functions", label), "", None, record)
    cov = _cov(diff, nonpublic_types={"ns::Impl"})
    assert (cov.scope_reason == "outside_public_surface") is out_of_scope
    assert _cov(diff).residual  # no resolvable surface: rule skipped


# --- noexcept-evidence availability (fmt) ----------------------------------


@pytest.mark.parametrize(
    ("path", "evidence"),
    [
        ("extensions.abicheck.noexcept_unobserved", True),
        ("extensions.abicheck.noexcept_unobserved.f", True),
        ("extensions.abicheck.record_call_traits", False),
    ],
)
def test_noexcept_evidence_availability_is_an_evidence_change(
    path: str, evidence: bool
) -> None:
    diff = SurfaceDifference(("declarations",), path, ["a"], ["a", "b"])
    cov = _cov(diff)
    assert (cov.scope_reason == "evidence_collection_changed") is evidence


# --- A version-sentinel rotation explains both halves (libpng) -------------


def _typedef(name: str, *, added: bool) -> SurfaceDifference:
    return SurfaceDifference(
        ("declarations", "typedefs", name),
        "",
        None if added else "char*",
        "char*" if added else None,
    )


@pytest.mark.parametrize(
    ("diff", "rule"),
    [
        (_typedef("png_libpng_version_1_6_58", added=False), "named"),
        (_typedef("png_libpng_version_1_6_59", added=True), "named"),
        (_typedef("png_libpng_version_1_7_0", added=True), "named"),
        # another family's sentinel is not this rotation's other half
        (_typedef("zlib_version_1_3_1", added=True), None),
        # a removal is never credited as the successor
        (_typedef("png_libpng_version_1_6_57", added=False), None),
        # a name outside the version pattern
        (_typedef("png_libpng_extra", added=True), None),
    ],
)
def test_a_sentinel_rotation_explains_its_successor(
    diff: SurfaceDifference, rule: str | None
) -> None:
    sentinel = _change("typedef_version_sentinel", "png_libpng_version_1_6_58")
    assert _cov(diff, sentinel).rule == rule
    assert _cov(diff).residual


def test_a_soname_change_is_explained_by_its_finding() -> None:
    diff = SurfaceDifference(("binary",), "elf.soname", "liba.so.1", "liba.so.2")
    assert _cov(diff, _change("soname_changed", "liba.so.2")).rule == "kind_field"
    assert _cov(diff, _change("needed_added", "libb.so")).residual


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tag<end,1ul>", "tag<end,1>"),
        ("tag<2ULL,3u,4L>", "tag<2,3,4>"),
        ("v1ul::x", "v1ul::x"),  # part of an identifier
        ("tag<1.5l>", "tag<1.5l>"),  # a floating literal
        ("tag<0x10ul>", "tag<0x10ul>"),  # hex is left as spelled
        ("tag<12>", "tag<12>"),
    ],
)
def test_integer_literal_suffix_spelling(text: str, expected: str) -> None:
    from abicheck.model.integer_literal_spelling import (
        without_integer_literal_suffixes as f,
    )

    assert f(text) == expected
    assert f(f(text)) == f(text)
