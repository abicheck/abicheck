# SPDX-License-Identifier: Apache-2.0
"""A dependency's name the library stops using was not removed by the library.

Bug class ``scoping.dependency_usage_read_as_declaration``: a header snapshot
keeps a system header's type or typedef only while the library uses it, so
presence on one side is a usage fact. The same edit on a name the library
declares, or on one whose origin is not known, keeps its finding.
"""

from __future__ import annotations

import pytest

from abicheck.buildsource.exported_not_public_finding import (
    coalesced_export_names,
    exported_not_public_finding,
)
from abicheck.checker import compare
from abicheck.compare.abi_tag_cause import tag_follows_type_change
from abicheck.elf_metadata import ElfMetadata, ElfSymbol, SymbolBinding
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.declarations import Function, Param, Visibility
from abicheck.model.entities import EnumMember, EnumType
from abicheck.model.pointer_declarator import is_pointer_spelling
from abicheck.model.vocabulary import ScopeOrigin
from abicheck.policy.classification import Verdict

SYSTEM, PUBLIC, UNKNOWN = (
    ScopeOrigin.SYSTEM_HEADER,
    ScopeOrigin.PUBLIC_HEADER,
    ScopeOrigin.UNKNOWN,
)
_ORIGINS = [SYSTEM, PUBLIC, ScopeOrigin.PRIVATE_HEADER, ScopeOrigin.GENERATED, UNKNOWN]


def _anchor(parameter: str = "int") -> Function:
    return Function(
        name="anchor",
        mangled="anchor",
        return_type="int",
        params=[Param(name="p", type=parameter)],
        visibility=Visibility.PUBLIC,
        is_extern_c=True,
    )


def _snap(**kw: object) -> AbiSnapshot:
    kw.setdefault("functions", [_anchor()])
    return AbiSnapshot(library="liba.so", version="1", from_headers=True, **kw)  # type: ignore[arg-type]


def _kinds(old: AbiSnapshot, new: AbiSnapshot) -> set[ChangeKind]:
    """Every change detected, including those the scope policy set aside."""
    result = compare(old, new)
    return {c.kind for c in (*result.changes, *result.out_of_surface_changes)}


@pytest.mark.parametrize("alias", ["uint16_t", "size_t", "ssize_t", "pid_t"])
@pytest.mark.parametrize("origin", _ORIGINS)
def test_typedef_presence_is_compared_unless_a_system_header_declares_it(
    alias: str, origin: ScopeOrigin
) -> None:
    origins = {} if origin is UNKNOWN else {alias: origin}
    using = _snap(typedefs={alias: "unsigned int"}, typedef_origins=origins)
    not_using = _snap(typedefs={}, typedef_origins={})
    owned = origin is not SYSTEM
    assert (ChangeKind.TYPEDEF_REMOVED in _kinds(using, not_using)) is owned
    assert (ChangeKind.TYPEDEF_ADDED in _kinds(not_using, using)) is owned


def test_a_system_typedef_both_sides_use_is_still_compared() -> None:
    old, new = (
        _snap(typedefs={"time_t": target}, typedef_origins={"time_t": SYSTEM})
        for target in ("int", "long")
    )
    assert ChangeKind.TYPEDEF_BASE_CHANGED in _kinds(old, new)


def test_an_alias_the_library_declares_on_one_side_is_its_own() -> None:
    old = _snap(typedefs={"id_t": "int"}, typedef_origins={"id_t": PUBLIC})
    new = _snap(typedefs={}, typedef_origins={"id_t": SYSTEM})
    assert ChangeKind.TYPEDEF_REMOVED in _kinds(old, new)


def _record(name: str, origin: ScopeOrigin) -> RecordType:
    return RecordType(
        name=name.rsplit("::", 1)[-1],
        kind="struct",
        size_bits=64,
        origin=origin,
        qualified_name=name,
        fields=[TypeField(name="v", type="long", offset_bits=0)],
    )


def _enum(name: str, origin: ScopeOrigin) -> EnumType:
    return EnumType(name=name, members=[EnumMember("A", 0)], origin=origin)


@pytest.mark.parametrize("origin", _ORIGINS)
@pytest.mark.parametrize("make", [_record, _enum])
def test_type_presence_follows_the_declaring_header(make, origin: ScopeOrigin) -> None:
    field = "types" if make is _record else "enums"
    using, not_using = _snap(**{field: [make("tm_like", origin)]}), _snap()
    owned = origin is not SYSTEM
    assert (ChangeKind.TYPE_REMOVED in _kinds(using, not_using)) is owned
    assert (ChangeKind.TYPE_ADDED in _kinds(not_using, using)) is owned


def test_a_standard_library_record_is_a_dependency_by_name() -> None:
    """A debug-info or older snapshot records no origin; a public signature
    naming the type is what lifts the standard-library filter for it."""
    using = _snap(
        functions=[_anchor("std::vector<int> &")],
        types=[_record("std::vector<int>", UNKNOWN)],
    )
    assert ChangeKind.TYPE_REMOVED not in _kinds(using, _snap())
    libstdcxx = [
        AbiSnapshot(
            library="libstdc++.so.6",
            version="1",
            from_headers=True,
            functions=[_anchor()],
            types=types,
        )
        for types in ([_record("std::vector<int>", PUBLIC)], [])
    ]
    assert ChangeKind.TYPE_REMOVED in _kinds(*libstdcxx)


@pytest.mark.parametrize("origin", [PUBLIC, ScopeOrigin.PRIVATE_HEADER, SYSTEM])
@pytest.mark.parametrize("name", ["std::hash<K>", "std::formatter<K>"])
def test_a_specialization_the_library_writes_is_its_own(
    name: str, origin: ScopeOrigin
) -> None:
    """A program may specialize a standard template for its own type, and the
    header that does so owns the result whatever namespace it is in."""
    using = _snap(functions=[_anchor(f"{name} &")], types=[_record(name, origin)])
    owned = origin is not SYSTEM
    assert (ChangeKind.TYPE_REMOVED in _kinds(using, _snap())) is owned


# -- an unmeasured specialization ---------------------------------------------


@pytest.mark.parametrize("flip", [False, True], ids=["completed", "incomplete"])
@pytest.mark.parametrize("name", ["std::optional<int>", "std::map<int,long>"])
def test_naming_a_system_specialization_says_nothing_about_its_bases(
    name: str, flip: bool
) -> None:
    named = _record(name, SYSTEM)
    named.is_opaque, named.size_bits, named.fields = True, None, []
    named.bases_fact = Fact.present([])
    complete = _record(name, SYSTEM)
    complete.bases_fact = Fact.present(["_Base<int>"])
    sides = [
        _snap(functions=[_anchor(f"{name} &")], types=[r]) for r in (named, complete)
    ]
    if flip:
        sides.reverse()
    assert compare(*sides).verdict not in {Verdict.BREAKING, Verdict.API_BREAK}


def test_a_base_change_of_two_complete_records_is_still_breaking() -> None:
    sides = []
    for base in ("_Old<int>", "_New<int>"):
        record = _record("std::optional<int>", SYSTEM)
        record.bases_fact = Fact.present([base])
        sides.append(_snap(functions=[_anchor("std::optional<int> &")], types=[record]))
    assert ChangeKind.TYPE_BASE_CHANGED in _kinds(*sides)


# -- pointer spelling, arity, tags, wording ------------------------------------


@pytest.mark.parametrize(
    ("spelling", "pointer"),
    [
        ("struct Impl *", True),
        ("void *const", True),
        ("std::vector<int *> *", True),
        ("void (*)(int)", True),
        ("int (Owner::*)(char *)", True),
        ("int (*)[4]", True),
        ("std::conditional<true, int *, long>::type", False),
        ("std::function<void (int *)>", False),
        ("void (int *)", False),
        ("std::array<char *, 3>", False),
        ("long", False),
    ],
)
def test_the_outermost_declarator_decides_pointerness(
    spelling: str, pointer: bool
) -> None:
    assert is_pointer_spelling(spelling) is pointer


@pytest.mark.parametrize(
    ("alias", "handle"),
    [
        ("std::__conditional_t", False),
        ("std::allocator_traits<A>::pointer", False),
        ("Handle", True),
        ("api::Handle", True),
    ],
)
def test_only_the_library_s_own_token_is_a_handle(alias: str, handle: bool) -> None:
    old, new = (
        _snap(typedefs={alias: f"struct {tag} *"}) for tag in ("OldImpl", "NewImpl")
    )
    changes = compare(old, new, pattern_verdicts=True).changes
    kinds = {c.kind for c in changes}
    assert (ChangeKind.HANDLE_TYPE_CHANGED in kinds) is handle


@pytest.mark.parametrize(
    ("stem", "before", "after", "reported"),
    [
        ("api::Box", ["int"], ["int,int"], True),
        # A variadic template loses its smallest use.
        ("api::Pack", ["int", "int,int"], ["int,int"], False),
        ("std::tuple", ["int"], ["int,int"], False),
    ],
)
def test_a_dropped_instantiation_adds_no_template_parameter(
    stem: str, before: list[str], after: list[str], reported: bool
) -> None:
    old, new = (
        _snap(types=[_record(f"{stem}<{a}>", UNKNOWN) for a in arguments])
        for arguments in (before, after)
    )
    assert (ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED in _kinds(old, new)) is reported


_TYPEDEFS = {"Text": "std::string", "Chars": "const char *", "Deep": "Text"}


@pytest.mark.parametrize(
    ("untagged", "follows"),
    [
        ("const char *", True),
        ("Chars", True),
        ("std::optional<int>", True),
        ("unsigned long", True),
        ("Known", True),
        # The front end left the scope out; every record so named is excluded.
        ("optional<int>", True),
        # It may leave out any of them, an inline namespace most of all.
        ("api::Failure", True),
        ("v1::Failure", True),
        ("Failure *", True),
        ("other::Failure", False),
        ("v1::api::Failure", False),
        ("api::string", False),  # no such type, though ``std::string`` is one
        ("Failure::Inner", False),
        # The other ABI's spelling of the same type, directly or by alias.
        ("std::string", False),
        ("std::vector<std::string>", False),
        ("Text", False),
        ("Deep", False),
        # Nothing says what these are.
        ("Mystery", False),
        ("?", False),
        (None, False),
    ],
)
def test_the_untagged_type_separates_a_retype_from_an_abi_flip(
    untagged: str | None, follows: bool
) -> None:
    records = [_record("Known", PUBLIC), _record("std::optional<int>", SYSTEM)]
    records.append(_record("api::v1::Failure", PUBLIC))
    snapshot = _snap(typedefs=_TYPEDEFS, types=records)
    assert tag_follows_type_change((_snap(), "std::string"), (snapshot, untagged)) is (
        follows
    )
    # A tagged side that does not return a string leaves the cause open.
    assert not tag_follows_type_change((_snap(), "int"), (snapshot, untagged))


@pytest.mark.parametrize("before", ["const char *", "std::string"])
@pytest.mark.parametrize("flip", [False, True])
def test_a_retyped_return_is_named_instead_of_a_macro_flip(
    before: str, flip: bool
) -> None:
    def side(mangled: str, returns: str) -> AbiSnapshot:
        function = Function(
            name="name",
            mangled=mangled,
            return_type=returns,
            visibility=Visibility.PUBLIC,
        )
        return _snap(functions=[function])

    sides = [side("_Z4namev", before), side("_Z4nameB5cxx11v", "std::string")]
    if flip:
        sides.reverse()
    result = compare(*sides)
    kinds = {c.kind for c in result.changes}
    macro = {ChangeKind.GLIBCXX_DUAL_ABI_CHANGED, ChangeKind.ABI_TAG_CHANGED}
    assert result.verdict is Verdict.BREAKING
    assert bool(kinds & macro) is (before == "std::string")
    assert (ChangeKind.FUNC_RETURN_CHANGED in kinds) is (before != "std::string")


def test_the_export_wording_follows_the_binding() -> None:
    weak, strong = "_ZNSt6vectorIiE1fEv", "_ZNSt6vectorIiE1gEv"
    snapshot = _snap(
        elf=ElfMetadata(
            symbols=[
                ElfSymbol(name=weak, binding=SymbolBinding.WEAK),
                ElfSymbol(name=strong, binding=SymbolBinding.GLOBAL),
            ]
        )
    )
    coalesced = coalesced_export_names(snapshot)
    assert coalesced == {weak}
    texts = {
        name: exported_not_public_finding(
            name, "external_dependency", "libstdc++", None, coalesced=name in coalesced
        ).description
        for name in (weak, strong)
    }
    assert "statically linked" in texts[strong]
    assert "statically linked" not in texts[weak]
