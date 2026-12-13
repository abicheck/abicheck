"""ADR-096 S2: which rule explains each surface difference, and that a
difference no finding accounts for stays in the residual."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.compare.surface_coverage import (
    KIND_FIELD_COVERAGE,
    classify_coverage,
    owner_names,
    scope_subject,
)
from abicheck.compare.surface_delta import SurfaceDifference


def _change(kind: str, symbol: str = "", **extra: object) -> SimpleNamespace:
    fields = {"qualified_name": None, "caused_by_type": None, "affected_symbols": None}
    fields.update(extra)
    return SimpleNamespace(kind=SimpleNamespace(value=kind), symbol=symbol, **fields)


def _fn(label: str, field: str = "") -> SurfaceDifference:
    return SurfaceDifference(("declarations", "functions", label), field, None, {})


def _sym(label: str) -> SurfaceDifference:
    return SurfaceDifference(("binary", "elf.symbols", label), "", None, {})


def _rule(diff: SurfaceDifference, *changes: SimpleNamespace) -> str | None:
    [cov] = classify_coverage([diff], changes)
    return cov.rule


@pytest.mark.parametrize(
    ("diff", "change", "rule"),
    [
        # a finding naming the entity itself
        (_fn("_Z3fooi", "params"), _change("func_params_changed", "_Z3fooi"), "named"),
        # a record finding explains a member function's added declaration
        (_fn("_ZN6Widget7recolorEv"), _change("type_added", "Widget"), "owner"),
        # ... a namespaced member, by the record's qualified or leaf name
        (
            _fn("_ZN5mylib10task_groupaSEOS0_"),
            _change("type_added", "mylib::task_group"),
            "owner",
        ),
        (
            _fn("_ZN5mylib10task_groupaSEOS0_"),
            _change("type_added", "task_group"),
            "owner",
        ),
        # ... its constructor and destructor placeholders
        (
            _fn("__abicheck_ctor__ns::T(const T&)"),
            _change("type_removed", "ns::T"),
            "owner",
        ),
        (_fn("~ns::T"), _change("type_removed", "ns::T"), "owner"),
        # ... and the class metadata emitted for it
        (_sym("_ZTV4Base"), _change("type_vtable_changed", "Base"), "owner"),
        (_sym("_ZTI8Renderer"), _change("type_vtable_changed", "Renderer"), "owner"),
        # a kind declared to cover a name-less field
        (
            SurfaceDifference(("binary",), "elf.needed", ["a"], ["a", "b"]),
            _change("needed_added", "libb.so"),
            "kind_field",
        ),
        (
            SurfaceDifference(
                ("binary",), "elf.versions_required.libstdc++.so.6", [], ["X"]
            ),
            _change("symbol_version_required_added", "GLIBCXX_3.4.21"),
            "kind_field",
        ),
    ],
)
def test_each_rule_explains_its_shape(
    diff: SurfaceDifference, change: SimpleNamespace, rule: str
) -> None:
    assert _rule(diff, change) == rule


@pytest.mark.parametrize(
    ("diff", "change"),
    [
        # a finding about another record does not explain this one's member
        (_fn("_ZN6Widget7recolorEv"), _change("type_added", "Gadget")),
        # a kind does not cover a field it never reads
        (
            SurfaceDifference(("binary",), "elf.osabi", "gnu", "sysv"),
            _change("needed_added", "x"),
        ),
        # a thunk into a template specialization has no bare owner to credit
        (_sym("_ZThn16_N2ns1BIiE2f2Ev"), _change("type_vtable_changed", "B")),
        # no findings at all
        (_fn("_Z3fooi"), None),
    ],
)
def test_an_unaccounted_difference_stays_in_the_residual(
    diff: SurfaceDifference, change: SimpleNamespace | None
) -> None:
    assert _rule(diff, *([change] if change else [])) is None


def test_named_takes_precedence_over_owner() -> None:
    diff = _fn("_ZN6Widget7recolorEv")
    assert (
        _rule(
            diff,
            _change("func_added", "_ZN6Widget7recolorEv"),
            _change("type_added", "Widget"),
        )
        == "named"
    )


def test_findings_are_matched_by_every_name_field() -> None:
    diff = _fn("_Z3barv")
    for change in (
        _change("x", qualified_name="_Z3barv"),
        _change("x", caused_by_type="_Z3barv"),
        _change("x", affected_symbols=["_Z3barv"]),
    ):
        assert _rule(diff, change) == "named"


def test_owner_names_read_only_the_entity_chain() -> None:
    # The section and family are not entities; a family named like a record
    # must not become an owner.
    assert (
        owner_names(SurfaceDifference(("types", "Widget"), "size_bits", 8, 16))
        == frozenset()
    )


def test_every_kind_field_entry_names_a_section() -> None:
    sections = {"binary", "declarations", "types"}
    for kind, locations in KIND_FIELD_COVERAGE.items():
        assert locations and all(
            sec in sections and field for sec, field in locations
        ), kind


def test_a_location_covers_whole_components_only() -> None:
    # "elf.needed" covers elf.needed and below, never a sibling that merely
    # shares a prefix ("elf.needed_extra").
    change = _change("needed_added", "x")
    assert (
        _rule(SurfaceDifference(("binary",), "elf.needed_extra", 1, 2), change) is None
    )
    assert (
        _rule(SurfaceDifference(("binary",), "elf.needed.0", 1, 2), change)
        == "kind_field"
    )


def test_owner_rule_reads_only_record_findings() -> None:
    # A function finding that happens to be named like a class explains nothing
    # through ownership; a type finding with the same name does.
    diff = _sym("_ZN6Widget7recolorEv")
    assert _rule(diff, _change("func_removed", "Widget")) is None
    assert _rule(diff, _change("type_vtable_changed", "Widget")) == "owner"


class TestClassifyCoverageInvariants:
    """Properties over a small exhaustive domain of differences and findings."""

    DIFFS = (
        _fn("_ZN6Widget7recolorEv"),
        _sym("_ZN6Widget7recolorEv"),
        _sym("_ZTV6Widget"),
        _sym("free_fn"),
        _sym("_ZThn16_N7Derived2f2Ev"),
    )
    CHANGES = (
        _change("type_vtable_changed", "Widget"),
        _change("func_removed", "Widget"),
        _change("func_removed", "_ZN6Widget7recolorEv"),
        _change("func_removed", "free_fn"),
        _change("needed_added", "libz.so.1"),
    )

    @pytest.mark.parametrize("mask", range(1 << 5))
    def test_order_length_and_finding_permutation(self, mask: int) -> None:
        import itertools

        changes = [c for i, c in enumerate(self.CHANGES) if mask >> i & 1]
        base = classify_coverage(list(self.DIFFS), changes)
        assert [c.difference for c in base] == list(self.DIFFS)
        for perm in itertools.permutations(changes):
            assert classify_coverage(list(self.DIFFS), list(perm)) == base

    @pytest.mark.parametrize("mask", range(1 << 5))
    def test_named_wins_over_owner(self, mask: int) -> None:
        changes = [c for i, c in enumerate(self.CHANGES) if mask >> i & 1]
        names = {c.symbol for c in changes}
        for cov in classify_coverage(list(self.DIFFS), changes):
            label = cov.difference.entity[-1]
            if label in names:
                assert cov.rule == "named"
            if cov.rule is None:
                assert label not in names


# Hand-written oracle: each thunk's target member and the class it adjusts
# into, read off the Itanium grammar (h/v/c call-offset, then the encoding).
_THUNKS = [
    ("_ZThn8_N6Circle4drawEv", "Circle"),  # non-virtual this-adjust
    ("_ZTv0_n24_N6StreamD0Ev", "Stream"),  # virtual this-adjust, dtor
    ("_ZTchn16_h16_N1D1fEv", "D"),  # covariant return
    ("_ZThn8_N2ns5Outer5Inner1fEv", "ns::Outer::Inner"),  # nested scopes
]


@pytest.mark.parametrize(("symbol", "owner"), _THUNKS)
def test_a_thunk_belongs_to_the_class_it_adjusts_into(symbol: str, owner: str) -> None:
    assert owner_names(_sym(symbol)) == {owner}
    record = _change("type_size_changed", owner.rsplit("::", 1)[-1])
    assert _rule(_sym(symbol), record) == "owner"


def test_a_thunk_into_a_template_specialization_has_no_bare_owner() -> None:
    # ns::B<int>::f: no finding names the specialization as "ns::B".
    assert owner_names(_sym("_ZThn8_N2ns1BIiE1fEv")) == frozenset()


def test_a_thunk_without_a_class_scope_has_no_owner() -> None:
    # Malformed / unscoped operand: nothing to credit.
    assert owner_names(_sym("_ZThn8_1fv")) == frozenset()


def _type_diff(label: str) -> SurfaceDifference:
    return SurfaceDifference(("types", "types", label), "size_bits", 8, 16)


def _facts_diff(alias: str) -> SurfaceDifference:
    return SurfaceDifference(("declarations",), f"typedef_abi_facts.{alias}", None, {})


def _cov(diff: SurfaceDifference, *changes: SimpleNamespace, **kw: object):
    [cov] = classify_coverage([diff], changes, **kw)
    return cov


#: Hand-written expectations (not the predicate's own output): is the type
#: outside the library's surface, with and without the stdlib exclusion?
_SCOPE_TABLE = [
    ("std::vector<int>", True, False),
    ("__gnu_cxx::__normal_iterator<int*>", True, False),
    ("mylib::Widget", False, False),
    ("Widget", False, False),
    ("mylib::stdlib_compat", False, False),
]


@pytest.mark.parametrize(("name", "excluded", "excluded_in_runtime"), _SCOPE_TABLE)
@pytest.mark.parametrize("shape", ["type", "typedef"])
def test_a_non_abi_type_is_out_of_scope_not_residual(
    name: str, excluded: bool, excluded_in_runtime: bool, shape: str
) -> None:
    diff = (
        _type_diff(f"type:{name}")
        if shape == "type"
        else SurfaceDifference(("declarations",), f"typedefs.{name}", "int", "long")
    )
    for excl, expected in ((True, excluded), (False, excluded_in_runtime)):
        cov = _cov(diff, exclude_stdlib_namespaces=excl)
        assert cov.out_of_scope is expected
        assert cov.residual is not expected
        assert not cov.explained
        assert cov.scope_reason == ("non_abi_type" if expected else None)


def test_a_fact_for_an_undeclared_typedef_is_out_of_scope() -> None:
    surface = {"mylib::handle_t", "handle_t"}
    declared = _cov(_facts_diff("mylib::handle_t"), typedef_surface=surface)
    undeclared = _cov(_facts_diff("__dev_t"), typedef_surface=surface)
    unknown = _cov(_facts_diff("__dev_t"))  # no surface given: rule skipped
    assert declared.residual
    assert undeclared.out_of_scope
    assert undeclared.scope_reason == "undeclared_typedef_fact"
    assert unknown.residual
    # The rule reads only the fact table, never the typedef surface itself.
    plain = SurfaceDifference(("declarations",), "typedefs.__dev_t", None, "int")
    assert _cov(plain, typedef_surface=surface).residual


def test_an_explained_difference_is_never_reported_out_of_scope() -> None:
    diff = _type_diff("type:std::vector<int>")
    cov = _cov(diff, _change("type_size_changed", "std::vector<int>"))
    assert cov.explained and cov.rule == "named" and cov.scope_reason is None


def test_every_scope_reason_is_documented() -> None:
    from abicheck.compare.surface_coverage import SCOPE_REASONS

    assert set(SCOPE_REASONS) == {
        "outside_public_surface",
        "non_abi_type",
        "undeclared_typedef_fact",
        "dependency_template_instantiation",
        "evidence_collection_changed",
        "benign_elf_osabi",
        "specialization_not_instantiated",
        "hidden_unexported_declaration",
        "inline_instantiation_not_emitted",
        "deprecation_message_only",
        "bare_typedef_index_collision",
    }
    assert all(text.strip() for text in SCOPE_REASONS.values())


@pytest.mark.parametrize(
    ("diff", "subject"),
    [
        (_type_diff("type:ns::S"), "ns::S"),
        (_type_diff("S"), "S"),
        (_facts_diff("ns::T"), "ns::T"),
        (
            SurfaceDifference(("declarations",), "typedefs_qualified.ns::T", 1, 2),
            "ns::T",
        ),
        (_fn("_Z1fv"), None),
        (_sym("_ZTV1S"), None),
        (SurfaceDifference(("binary",), "elf.needed", [], ["a"]), None),
    ],
)
def test_scope_subject_reads_only_type_and_typedef_entities(
    diff: SurfaceDifference, subject: str | None
) -> None:
    from abicheck.compare.surface_coverage import scope_subject

    assert scope_subject(diff) == subject


def _elf(symbol: str, binding: str, side: str = "new") -> SurfaceDifference:
    entry = {"name": symbol, "binding": binding}
    old, new = (None, entry) if side == "new" else (entry, None)
    return SurfaceDifference(("binary", "elf.symbols", symbol), "", old, new)


#: Hand-written: (symbol, is its owning class a stdlib/runtime template).
_INSTANTIATIONS = [
    ("_ZNSt10shared_ptrIN5mylib4implEED1Ev", True),  # std::shared_ptr<impl>::~
    (
        "_ZTISt23_Sp_counted_ptr_inplaceIN5mylib4implESaIvELN9__gnu_cxx12_Lock_policyE2EE",
        True,
    ),
    ("_ZNKSt6vectorIiSaIiEE4sizeEv", True),  # std::vector<int>::size
    ("_ZNSt9exceptionD1Ev", False),  # std::exception: a stdlib class, no template
    ("_ZTISt9exception", False),
    ("_ZN5mylib6detail4implD1Ev", False),  # the library's own class
    ("_ZN5mylib3fooEv", False),
    ("_Z12parse_configPKc", False),  # free function, no class scope
]


@pytest.mark.parametrize(("symbol", "stdlib"), _INSTANTIATIONS)
@pytest.mark.parametrize("side", ["old", "new"])
def test_a_weak_stdlib_instantiation_is_out_of_scope(
    symbol: str, stdlib: bool, side: str
) -> None:
    weak = _cov(_elf(symbol, "weak", side))
    assert weak.out_of_scope is stdlib
    assert weak.scope_reason == (
        "dependency_template_instantiation" if stdlib else None
    )
    # A strong (explicitly instantiated, exported) copy is the library's surface.
    assert _cov(_elf(symbol, "global", side)).residual
    # For the C++ runtime library itself, std:: is its own surface.
    assert _cov(_elf(symbol, "weak", side), exclude_stdlib_namespaces=False).residual


def test_a_binding_change_to_strong_keeps_the_instantiation_in_scope() -> None:
    symbol = "_ZNSt10shared_ptrIN5mylib4implEED1Ev"
    diff = SurfaceDifference(
        ("binary", "elf.symbols", symbol),
        "binding",
        {"name": symbol, "binding": "weak"},
        {"name": symbol, "binding": "global"},
    )
    assert _cov(diff).residual


def _decl(path: str, old: object = None, new: object = True) -> SurfaceDifference:
    return SurfaceDifference(("declarations",), path, old, new)


@pytest.mark.parametrize(
    ("path", "subject"),
    [
        ("extensions.abicheck.typedef_origins.mylib::handle_t", "mylib::handle_t"),
        ("extensions.abicheck.record_call_traits.mylib::Widget", "mylib::Widget"),
        ("extensions.abicheck.binary_purity.records.mylib::Widget", "mylib::Widget"),
        (
            "extensions.abicheck.binary_purity.unobserved.std::exception",
            "std::exception",
        ),
        ("typedefs.handle_t", "handle_t"),
        # not a name-keyed map: no subject
        ("extensions.abicheck.binary_purity.functions._Z1fv", None),
        ("extensions.abicheck.typedef_origins", None),
    ],
)
def test_name_keyed_extension_entries_have_their_entity_as_subject(
    path: str, subject: str | None
) -> None:
    assert scope_subject(_decl(path)) == subject


def test_typedef_origins_follow_the_unfiltered_index_rule() -> None:
    surface = {"mylib::handle_t"}
    origin = "extensions.abicheck.typedef_origins."
    assert _cov(_decl(origin + "mylib::handle_t"), typedef_surface=surface).residual
    undeclared = _cov(_decl(origin + "_Atomic_word"), typedef_surface=surface)
    assert undeclared.scope_reason == "undeclared_typedef_fact"
    stdlib = _cov(_decl(origin + "std::size_t"), typedef_surface=surface)
    assert stdlib.scope_reason == "non_abi_type"


@pytest.mark.parametrize(
    "diff",
    [
        _type_diff("type:InternalStats"),
        SurfaceDifference(
            ("declarations", "enums", "enum:InternalMode"), "value", 1, 9
        ),
        _decl("extensions.abicheck.record_call_traits.InternalStats"),
    ],
)
def test_a_type_the_public_closure_does_not_reach_is_out_of_scope(
    diff: SurfaceDifference,
) -> None:
    private = {"InternalStats", "InternalMode"}
    assert _cov(diff, nonpublic_types=private).scope_reason == "outside_public_surface"
    # Unknown to the closure (e.g. a label spelled without an inline
    # namespace): never presumed private.
    assert _cov(diff, nonpublic_types={"Other"}).residual
    # No resolvable surface: rule skipped.
    assert _cov(diff).residual


def test_a_typedef_entry_is_never_judged_by_the_type_closure() -> None:
    diff = _decl("typedefs.InternalStats", None, "int")
    assert _cov(diff, nonpublic_types={"InternalStats"}).residual


# --- Scope-aware name matching (surface_names) -----------------------------

_FIELD = SurfaceDifference(
    ("declarations", "enums", "enum:b::Color", "members", "BLUE"), "value", 1, 2
)


@pytest.mark.parametrize(
    ("diff", "change", "rule"),
    [
        # a qualified finding names only its own scope
        (_fn("_ZN1b6Widget1fEv"), _change("type_added", "a::Widget"), None),
        (_fn("_ZN1b6Widget1fEv"), _change("type_added", "b::Widget"), "owner"),
        # an unqualified finding carries no scope to tell entities apart
        (_fn("_ZN1b6Widget1fEv"), _change("type_added", "Widget"), "owner"),
        # a member named relative to its record composes with the chain
        (_FIELD, _change("enum_member_value_changed", "Color::BLUE"), "named"),
        (_FIELD, _change("enum_member_value_changed", "b::Color::BLUE"), "named"),
        (_FIELD, _change("enum_member_value_changed", "a::Color::BLUE"), None),
        (_FIELD, _change("enum_member_value_changed", "Color::GREEN"), None),
    ],
)
def test_a_qualified_finding_never_explains_another_scope(
    diff: SurfaceDifference, change: SimpleNamespace, rule: str | None
) -> None:
    assert _rule(diff, change) == rule


def _tmpl(args: str) -> SurfaceDifference:
    return SurfaceDifference(("types", "types", f"type:ns::desc<{args}>"), "", None, {})


@pytest.mark.parametrize(
    ("args", "finding", "rule"),
    [
        # a bare template-id finding names its specialization in any scope ...
        ("m::a, t::c", "desc<m::a, t::c>", "named"),
        ("m::a, t::c", "ns::desc<m::a,t::c>", "named"),
        ("f, d<f>", "ns::desc<f, d<f> >", "named"),
        # ... never a sibling specialization of the same template
        ("m::a, t::c", "desc<m::b, t::c>", None),
        ("f, d<f>", "desc<f, d<double> >", None),
        # the ``::`` inside an argument is not a scope boundary
        ("m::a, t::c", "c>", None),
    ],
)
def test_template_arguments_are_part_of_the_name(
    args: str, finding: str, rule: str | None
) -> None:
    assert _rule(_tmpl(args), _change("type_added", finding)) == rule


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (None, [], "evidence_collection_changed"),
        ({}, None, "evidence_collection_changed"),
        # a value appearing is an entity change, never an evidence state
        (None, ["_Z1fv"], None),
        (None, False, None),
    ],
)
def test_an_extension_collected_on_one_side_only_is_an_evidence_change(
    old: object, new: object, reason: str | None
) -> None:
    diff = SurfaceDifference(
        ("declarations",), "extensions.abicheck.final_member_functions.final", old, new
    )
    [cov] = classify_coverage([diff], [])
    assert cov.scope_reason == reason
    assert cov.residual is (reason is None)


def test_an_empty_payload_value_is_never_an_evidence_change() -> None:
    diff = SurfaceDifference(("declarations",), "typedefs", None, {})
    [cov] = classify_coverage([diff], [])
    assert cov.scope_reason != "evidence_collection_changed"


# --- Declared-name, path-owner and type-spelling matching -------------------

# Recorded demangler spellings, so the matching tests below do not depend
# on a native demangler (cxxfilt / c++filt) being installed.
_DEMANGLED = {
    "_ZN5audioL12kMaxChannelsE": "audio::kMaxChannels",
    "_Z12parse_configPKc": "parse_config(char const*)",
    "_ZN1a5parseEv": "a::parse()",
    "_ZTI6Circle": "typeinfo for Circle",
    "_ZN2ns1C1fIiEEvT_": "void ns::C::f<int>(int)",
    "_ZN2ns1C1gIiEESsT_": (
        "std::basic_string<char, std::char_traits<char>, std::allocator<char> > "
        "ns::C::g<int>(int)"
    ),
    "_ZN2ns3boxIfE4sizeEv": "ns::box<float>::size()",
}


@pytest.fixture
def recorded_demangler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("abicheck.compare.surface_coverage.demangle", _DEMANGLED.get)


def _no_demangler() -> bool:
    from abicheck.demangle import demangle

    return demangle("_ZN6WidgetC1Ev") is None


@pytest.mark.skipif(_no_demangler(), reason="no C++ demangler backend")
@pytest.mark.parametrize(("symbol", "text"), sorted(_DEMANGLED.items()))
def test_recorded_spellings_match_the_real_demangler(symbol: str, text: str) -> None:
    from abicheck.demangle import demangle

    # libc++'s __cxa_demangle (macOS) expands the ``Ss`` abbreviation to
    # ``std::string``; both spellings are correct demanglings.
    full = "std::basic_string<char, std::char_traits<char>, std::allocator<char> >"
    assert demangle(symbol) in {text, text.replace(full, "std::string")}


@pytest.mark.parametrize(
    ("diff", "change", "rule"),
    [
        # a finding names a variable or function as declared, the difference
        # is keyed by its symbol
        (
            SurfaceDifference(
                ("declarations", "variables", "_ZN5audioL12kMaxChannelsE"),
                "value",
                "8",
                "16",
            ),
            _change("constant_changed", "audio::kMaxChannels"),
            "named",
        ),
        (
            _sym("_Z12parse_configPKc"),
            _change("func_language_linkage_changed", "parse_config"),
            "named",
        ),
        (
            _sym("_Z12parse_configPKc"),
            _change("func_language_linkage_changed", "other"),
            None,
        ),
        (_sym("_ZN1a5parseEv"), _change("x", "b::parse"), None),
        # a class artifact demangles to prose, never to a declared name
        (_sym("_ZTI6Circle"), _change("x", "typeinfo for Circle"), None),
    ],
)
def test_a_symbol_label_matches_its_declared_name(
    diff: SurfaceDifference,
    change: SimpleNamespace,
    rule: str | None,
    recorded_demangler: None,
) -> None:
    assert _rule(diff, change) == rule


def test_a_name_keyed_path_entry_has_an_owner() -> None:
    diff = SurfaceDifference(
        ("binary",), "extensions.abicheck.elf_rtti_access._ZTI6Circle", True, None
    )
    assert owner_names(diff) == {"Circle"}
    assert _rule(diff, _change("type_vtable_changed", "Circle")) == "owner"
    assert _rule(diff, _change("type_vtable_changed", "Square")) is None


@pytest.mark.parametrize(
    ("field", "finding", "rule"),
    [
        ("params.n.type", "size_type", "named"),
        ("return_type", "my_allocator::size_type", None),  # another scope
        ("return_type", "size_type", "named"),
        ("params.n.default", "size_type", None),  # not a type spelling
    ],
)
def test_a_type_spelling_change_is_named_by_the_type_it_spelled(
    field: str, finding: str, rule: str | None
) -> None:
    diff = SurfaceDifference(
        ("declarations", "functions", "_ZN1m1fEm"),
        field,
        "size_type",
        "long unsigned int",
    )
    assert _rule(diff, _change("typedef_removed", finding)) == rule


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("ELFOSABI_SYSV", "ELFOSABI_LINUX", "benign_elf_osabi"),
        ("ELFOSABI_GNU", "ELFOSABI_NONE", "benign_elf_osabi"),
        ("ELFOSABI_SYSV", "ELFOSABI_FREEBSD", None),
        ("ELFOSABI_SOLARIS", "ELFOSABI_LINUX", None),
    ],
)
def test_only_an_osabi_change_interchangeable_on_linux_is_benign(
    old: str, new: str, reason: str | None
) -> None:
    [cov] = classify_coverage(
        [SurfaceDifference(("binary",), "elf.osabi", old, new)], []
    )
    assert cov.scope_reason == reason


def test_an_uninstantiated_specialization_and_its_members_are_out_of_scope() -> None:
    spec = "ns::box<float>"
    removed = SurfaceDifference(("types", "types", f"type:{spec}"), "", {}, None)
    member = _fn("_ZN2ns3boxIfE4sizeEv")
    member = SurfaceDifference(member.entity, "", {}, None)
    other = SurfaceDifference(("types", "types", "type:ns::box<int>"), "", {}, None)
    added = SurfaceDifference(("types", "types", f"type:{spec}"), "", None, {})
    covs = classify_coverage(
        [removed, member, other, added], [], uninstantiated_specializations={spec}
    )
    assert [c.scope_reason for c in covs] == [
        "specialization_not_instantiated",
        "specialization_not_instantiated",
        None,
        None,
    ]


def test_inline_namespace_move_covers_only_qualified_spellings() -> None:
    change = _change("inline_namespace_moved", "__inline_namespace_move")
    moved = SurfaceDifference(
        ("types", "types", "type:crypto::Context"),
        "qualified_name",
        "crypto::v1::Context",
        "crypto::v2::Context",
    )
    resized = SurfaceDifference(
        ("types", "types", "type:crypto::Context"), "size_bits", 8, 16
    )
    assert _rule(moved, change) == "kind_field"
    assert _rule(resized, change) is None


@pytest.mark.parametrize(
    ("field", "old", "new", "rule"),
    [
        ("qualified_name_fact.value", "ns::v1::C", "ns::v2::C", "kind_field"),
        ("qualified_name_fact.status", "present", "partial", None),
        ("qualified_name", "ns::v1::C", "ns::v1::D", None),
        ("qualified_name", None, "ns::v1::C", None),
    ],
)
def test_inline_namespace_move_needs_a_scope_respelling(
    field: str, old: object, new: object, rule: str | None
) -> None:
    change = _change("inline_namespace_moved", "__inline_namespace_move")
    diff = SurfaceDifference(("types", "types", "type:ns::C"), field, old, new)
    assert _rule(diff, change) == rule


@pytest.mark.parametrize(
    ("symbol", "owner"),
    [
        ("_ZN2ns1C1fIiEEvT_", "ns::C"),
        ("_ZN2ns1C1gIiEESsT_", "ns::C"),
        ("_ZN2ns3boxIfE4sizeEv", "ns::box<float>"),
    ],
)
def test_template_function_owner_drops_the_return_type(
    symbol: str, owner: str, recorded_demangler: None
) -> None:
    assert owner in owner_names(_sym(symbol))


@pytest.mark.parametrize(
    ("finding", "rule"),
    [
        ("__abicheck_ctor__mylib::ets(int_factory_t)", "owner"),
        ("__abicheck_ctor__mylib::other(int)", None),
        ("__abicheck_ctor__other::ets(int)", None),
    ],
)
def test_call_traits_follow_a_finding_about_the_records_constructor(
    finding: str, rule: str | None
) -> None:
    traits = _decl("extensions.abicheck.record_call_traits.mylib::ets", None, True)
    assert _rule(traits, _change("func_added", finding)) == rule


def test_a_constructor_finding_explains_no_other_record_fact() -> None:
    other = _decl("extensions.abicheck.binary_purity.records.mylib::ets", None, True)
    assert (
        _rule(other, _change("func_added", "__abicheck_ctor__mylib::ets(int)")) is None
    )
