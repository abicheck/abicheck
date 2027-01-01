# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Harness H4: the heuristic registry for defect family F4, "Structure over
spelling" (``docs/contribute/plans/defect-family-harnesses.md``).

**Invariant.** No finding's severity rests only on a name, suffix or
directory heuristic: every heuristic has a named structural fact that
confirms or vetoes it (#1411, #1231, #1316, #1308, #1344, #1218).

**Runtime registry** (design-hardening Phase 5): every spelling-based
classifier registers with ``abicheck.model.name_heuristics`` -- a lowering
or review-routing effect, or, to raise severity, a named structural fact --
and ``abicheck.policy.name_heuristics`` catalogues the complete set. This
harness stays the oracle.

**Inventory** (``_family_f4_inventory``): an AST scan of the decision
modules (``compare/``, ``policy/``, ``diff_*``, ``detectors*``,
``checker*``, ``classify*``) for regex,
affix, fnmatch and name-vocabulary sites, keyed
``module::qualname::kind:pattern``. Each key must resolve to a registered
heuristic (``_family_f4_resolve``) or carry an exemption row in
``_family_f4_registry.HEURISTICS``; the uncategorized remainder must stay at
or below ``UNCATEGORIZED_CEILING`` (0).

**Oracle** (``_family_f4_harness``): per covered heuristic, FP cells (name
matches, structure vetoes -> no heuristic finding), FN cells (structure
positive, near-miss name -> the real finding survives) and a control cell
(the heuristic is alive), stated as raw ``(kind, symbol)`` pairs and a
verdict band; the #1231 cells add a metamorphic check against a structurally
identical twin in a neutral namespace. Every severity-raising heuristic has
cells. There is no strict xfail: the #1411 sentinel and #1231
``detail``/``impl`` findings were fixed in Phase 0.
"""

from __future__ import annotations

import collections
import re

import pytest
from _family_f4_harness import CELLS, _scope_path_for_mutant, oracle_violations
from _family_f4_inventory import PKG, heuristic_site_inventory, scanned_files
from _family_f4_raise_scan import raise_violations, raising_declarations_reached
from _family_f4_registry import COVERED, EXEMPTION_REASONS, HEURISTICS
from _family_f4_resolve import resolve_site

import abicheck.compare.internal_leak_names as internal_leak_mod
import abicheck.diff_namespaces as diff_namespaces_mod
import abicheck.diff_serialization as diff_serialization_mod
from abicheck.compare.enum_sentinel import ENUM_SENTINEL
from abicheck.model.name_heuristics import (
    LazyFactInput,
    NameHeuristicEffect,
    StructuralFact,
    heuristic_callables,
    register_name_heuristic,
    register_severity_raising_heuristic,
)
from abicheck.policy.name_heuristics import (
    name_heuristic_registry,
    registry_problems,
    severity_raising_heuristics,
)

# --------------------------------------------------------------------------
# Registry contract
# --------------------------------------------------------------------------

#: The agreed ceiling on *uncategorized* sites -- a site that is neither a
#: registered heuristic nor a stated non-heuristic exemption. Phase 5 drove it
#: from 34 (the old ``convention`` backlog) to 0 and records 0 as the ceiling.
UNCATEGORIZED_CEILING = 0

#: Shrink-only ceilings on the exemption rows, per category. Lower a number
#: when a row is deleted or registered; never raise one to admit a new
#: naming-convention site -- register it at runtime instead.
#: Raised once, in the same PR that widened the scan to post_processing*,
#: surface.py and export_surface*.py: the 16 sites it found are all
#: non-heuristic (ChangeKind-value prefixes, frozen-namespace user globs,
#: mangling, C++ keywords, ``std::``).
#: Raised again when identity moved from the unscanned flat
#: ``finding_identity*.py`` into ``compare/finding_identity/``: twelve
#: pre-existing sites entered the scan, none of them a naming heuristic
#: (Itanium/MSVC mangling grammar, C cv/_Atomic spelling, ChangeKind-slug
#: prefixes and abicheck's own synthetic-key format).
EXEMPTION_CEILINGS: dict[str, int] = {
    # 69: ADR-085 shape C resolves a spelled template-id (C++ type spelling)
    # against the function scope in policy/template_default_changes.py.
    # 72: plus the three basic_string/whitespace canonicalizations of the
    # dual-ABI pairing key (compare/glibcxx_dual_abi.normalize_dual_abi_spelling).
    # 74: plus abi_equivalent_retype's C++ pointer/reference spelling tokenizer
    # (an identifier token and the token split), C++ type spelling.
    # 76: plus diff_helpers' two array-bound spacing rules ("char [8]" from
    # the native gcc header backend vs DWARF's "char[8]"), C++ type spelling.
    # 80: paired enum-parameter spelling checks the direct C++ type grammar
    # against a single enum identity recorded by the producer.
    # 87: overload_set_key's seven demangled-declarator rules (parameter
    # list, trailing qualifiers, operator names, own template arguments).
    # 90: overload_set_key's qualifier-context and operator-token regexes and
    # its pointer-return declarator read (two `startswith("operator")` rows
    # folded into the token), plus the contract rule's demangled-argument
    # identifier tokenizer and its `std::` pass.
    # 94: an operator template's own argument list and conversion target
    # (overload_set_key), and the contract rule's demangled entity split
    # past an operator token -- C++ demangled-declarator spelling.
    # One standard associative-container declarator pattern.
    # The flexible-array declarator now belongs to the C spelling model.
    # Thirteen C declarator sites recognize struct/union tags, callback
    # punctuation and array bounds. They read type syntax independently of
    # the spelling of any declared symbol.
    # 111: plus reference declarators, template arguments and `~T` names of special members, `N::` qualification.
    # 112: the C type name tokenizer of compare/typedef_type_identity.
    # 117: plus const_levels, which reads the words, pointer levels, template
    # arguments and `::` of a type spelling.
    # 155: plus the readers of type spellings that resolve one slot to one type,
    # pair a type without a name, compare template heads and patterns, and tell
    # a by-value use: identifiers, qualifiers, declarators, array bounds,
    # template arguments, `~T`, and the `(unnamed struct ...)` text a compiler
    # writes where a type has no name. The checks that had a shared reader
    # (typedef slot keys, trait shorthands, owners of a constructor) use it.
    # 169: plus the array bounds, pointer declarators, tags and qualifiers that
    # reserved_space, same_representation_retype and alias_alignment read from
    # the written type of a field or an alias.
    # 207: plus an enumeration slot's type name and constant, and the readers of
    # `a::S`, `a::S<...>` and pointer spellings that follow a moved name, expand
    # an alias or a template default, and find a private member's uses.
    # 118: a type name with the declarator behind it, in a parameter's spelling
    # (compare/trivial_copy_use).
    # 140: plus the C++ type name reader (compare/cxx_type_identity), the names
    # and qualifiers in a template pattern's signature (pattern_member_types)
    # and the identifiers of header code (policy/export_surface_changes).
    # 150: plus a qualified C++ name found in or replaced within a spelled type
    # (compare/declaration_equality, short_names, reexported_names): a scope
    # prefix, a whole-word match or an `operator` name.
    # 156: plus the names, declarators and placeholder types of an alias's
    # spelling (compare/alias_meaning) and `N::` qualification of a covariant
    # result's class (compare/covariant_return).
    # 165: plus the words and array bounds that rule resolves typedefs and
    # member classes by, and the names in a member's type (compare/member_types).
    # Plus the words of a scalar parameter and the conversion-function
    # templates of a class (compare/operator_operands).
    # Plus the parameter types a braced list may reach
    # (compare/aggregate_initialization).
    # 122: the type name of an enumeration slot (compare/enum_conversion) and
    # an enumeration constant as a template argument (uninstantiated_records).
    # 174: plus the operators and qualifiers in the declarator of a pointer to a
    # callable (compare/callable_pointee_cv).
    # 255: plus two lexers over C++ text that read no particular name: the next
    # bracket or operator token (compare/template_surface) and the identifiers
    # of a spelling (compare/type_name_boundary).
    "spelling": 255,
    # 44: the merge with main brought model/symbol_ownership.py into the scan
    # (main made it the vocabulary owner) and main's shared
    # match_frozen_namespace -- both one pre-existing `_Z` mangling check.
    # 41: minus three sites the Phase 3 decoration codecs deleted
    # (export_join._macho_shifted, the rename parser's ctor/dtor scan).
    # 45: minus the allocator placement regex, folded into the exact
    # replaceable-allocator match in elf_symbol_filter (not a scanned owner).
    # 44: diff_unnamed_types' `_Z` export filter moved to the format-neutral
    # model.mangling_scheme (it now reads Mach-O and PE exports too).
    # 49: plus compare/type_visibility's five Itanium checks (_ZTI/_ZTS/_ZTV/_ZTT
    # family, the N...E nested-name scope, the "typeinfo for " demangling).
    # 50: plus cpu_dispatch_public_members' MSVC `?` test, qualifying a
    # castxml bare-leaf declaration from its own mangling.
    # 51: plus compare/live_member_scopes' `_Z` test, reading a member
    # function's record scope from its own Itanium mangling.
    # 55: instantiation_replacement's N/St/_Z nested-name reads and the
    # contract rule's _ZZ local-entity prefix: Itanium mangling grammar.
    # 58: plus instantiation_replacement's substitution back-reference and
    # builtin-type tests and its unparsed-parameter name-key `_Z` read.
    # 62: plus public_template_instantiations.artifact_subject's Itanium
    # special-name prefixes (vtable/typeinfo/VTT, thunks, construction
    # vtable), read to judge a class artifact by its class.
    # 66: plus compare/sycl_kernels' unnameable-kernel test: an Itanium
    # local-entity typeinfo name (_ZTSZ) or the DPC++ runtime's own
    # sycl::_V1::detail mangling -- mangling grammar, not a naming guess.
    # LLVM reserved intrinsic names, C++ global qualification, and SPIR-V ABI attribute grammar.
    # 74: plus `operator delete[]`, TLS-wrapper and template-owner mangling (array_cookie, source_names, implicit_member_surface).
    # 78: five `_Z` tests that tell a mangled name from a C one (slot_types,
    # overload_signature, pattern_parameter_defaults, export_surface_changes);
    # minus three that compare/slot_types replaced with the name's scope.
    # 83: plus the `_Z` tests that pick C++ symbols in type_identity_changes,
    # reexported_names and short_names, and scope_names' owner of an export.
    # 84: plus the `_Z` test that picks the mangled side of an overload
    # (compare/overload_exact_match).
    # 85: a template instance's mangled scope (compare/operator_operands).
    # 77: a retyped C++ slot reads the Itanium `_Z<length><name>` form to tell
    # a global function or variable from a scoped or template one.
    # 79: plus the Itanium class-metadata prefixes that base_change_layout
    # (`_ZTI`) and type_impact (`_ZTV`, `_ZTT`, `_ZTI`, `_ZTS`) read.
    # 83: a C++-mangled export tells a C++ interface (compare/enum_conversion),
    # and an unnamed type, a C++ symbol and template arguments in a symbol.
    # 78: a C++-mangled export tells a C++ interface (compare/enum_conversion).
    # 91: ELF and PE share one Itanium thunk decoder and prefix check.
    "grammar": 91,
    # 43: minus outcome_release.unclassified_release_contribution_fields,
    # moved into its test (dead-code plan, Stage D).
    # 49: plus the two path-prefix checks in manifest_tu_scope_field, moved
    # from comparability.py into compare/ (a scanned owner) by the dump-cache
    # refactor. Path-string handling, not naming heuristics.
    # 50: plus the finding-id hash validator in
    # policy/suppression/yaml_scalars.py, which the scan now reaches (the
    # module moved from the root into a scanned policy subpackage). Format
    # check on abicheck's own key shape, not a naming heuristic.
    # Probe rejection parses the harness error prefix and compiler location.
    # 53: the contract rule's two tests for entity_name_components' own
    # "{ctor}"/"{op:...}" placeholder components.
    # 57: plus source-name row keys and their `=` default marker (source_names, template_pattern_rows).
    # 62: plus the enumerator key and evaluation-row markers of constant_forms
    # and function_evaluation, the `decl://` node id and special-member
    # components implicit_member_offers reads, and the ` = 0` a template
    # pattern row ends a pure virtual function with.
    # 89: plus the keys and values of the debug-info slot table and of the
    # source-name rows that moved names and template patterns are read from.
    # 92: plus two readers of a resolved slot's own text in type_impact, and the
    # "{ctor}"/"{dtor}" components of a rename batch.
    # 64: plus the `type-param-N` and using rows of the source name table, the
    # `=` default marker, and the leaf keys of compare/typedef_type_identity.
    # 65: plus a class's special-member row, dropped by its key prefix.
    # 67: plus the prefix that tells a friend class from a friend function in
    # the private-access table (policy/export_surface_changes).
    # 68: plus CastXML's `~ns::T` destructor key (compare/trivial_copy_use).
    # 65: the reader of a template signature moved to compare/template_functions.
    # 102: both sets of readers above, after the two branches that added them met.
    "own_format": 102,
    # 22: plus the retired function-name prefix check (castxml's reserved
    # __builtin_*, declared by the generation-57 SPELLING_MIGRATIONS row) in
    # policy/retired_function_drift.
    # 20: minus the allocator prefix vocabulary and its startswith site,
    # folded into the exact replaceable-allocator match in elf_symbol_filter.
    # 25: plus compare/runtime_requirements' sanitizer runtime sonames and the
    # toolchain-reserved __asan_/__ubsan_/... symbol families (and the
    # __sanitizer_cov_ user-callback carve-out) -- names the toolchain defines.
    # 26: plus compare/toolchain_flags' vector-math library selection flags
    # (-mveclibabi=, -fveclib=), the compiler's own flag spelling.
    # 28: plus compare/sycl_runtime_objects' DPC++ runtime SONAME (libsycl)
    # and the mangled sycl::_V1::detail objects its headers instantiate --
    # names the SYCL runtime defines.
    # 31: plus the std:: ownership test of dependency_presence (for a record or
    # an alias with no recorded header origin) and template_pattern_arity.
    # The macros that compilers predefine moved to model/guarded_layout.
    "platform": 31,
    # 9: main replaced the two fnmatch frozen-namespace matchers with one
    # policy.frozen_namespace helper.
    "user_rule": 9,
    "sniff": 5,
}


def _resolved() -> dict[str, str]:
    reg = name_heuristic_registry()
    out: dict[str, str] = {}
    for site in heuristic_site_inventory():
        hid = resolve_site(site, reg)
        if hid is not None:
            out[site] = hid
    return out


@pytest.mark.repo_scan
def test_inventory_is_derived_and_nontrivial() -> None:
    inventory = heuristic_site_inventory()
    assert len(scanned_files()) > 100
    assert len(inventory) > 150
    # The scan finds the #1411/#1231 heuristics by itself (not via a table).
    for needle in (
        "abicheck.compare.enum_sentinel::<module>::vocab:_SENTINEL_TAIL_TOKENS",
        "abicheck.diff_serialization::<module>::vocab:_TAG_SUFFIX_PATTERNS",
        "abicheck.diff_namespaces::<module>::vocab:DEFAULT_EXPERIMENTAL_NAMESPACES",
        "abicheck.model.symbol_ownership::<module>::vocab:DEFAULT_INTERNAL_NAMESPACES",
    ):
        assert needle in inventory


@pytest.mark.repo_scan
def test_every_site_is_registered_or_exempt() -> None:
    """The gate: an unregistered spelling check in compare/, policy/ or a
    diff_* module fails here until it is registered at runtime (with its
    effect, and a structural fact if it can raise severity) or given an
    exemption row that states why it is not a naming heuristic."""
    resolved = _resolved()
    uncategorized = heuristic_site_inventory() - set(HEURISTICS) - set(resolved)
    assert len(uncategorized) <= UNCATEGORIZED_CEILING, (
        "unregistered name/spelling heuristic site(s): register each through "
        "abicheck.model.name_heuristics (and list its module in "
        "policy.name_heuristics.HEURISTIC_OWNER_MODULES), or add an exemption "
        f"row to tests/_family_f4_registry.HEURISTICS: {sorted(uncategorized)}"
    )


@pytest.mark.repo_scan
def test_registry_has_no_stale_rows() -> None:
    inventory = heuristic_site_inventory()
    stale = set(HEURISTICS) - inventory
    assert not stale, f"HEURISTICS rows for sites that no longer exist: {sorted(stale)}"
    registered = set(HEURISTICS) & set(_resolved())
    assert not registered, (
        f"exemption rows for sites a registered heuristic owns: {sorted(registered)}"
    )


@pytest.mark.repo_scan
def test_every_registered_heuristic_owns_a_site() -> None:
    registry = name_heuristic_registry()
    owned = set(_resolved().values())
    owning_callables = {
        f
        for hid in owned
        if hid in registry
        for f in heuristic_callables(registry[hid])
    }
    #: Spelling checks the AST inventory cannot see (no regex/affix/vocab).
    uninventoried = {
        "bundle_soname_cohort": "the cohort stem is name.split('.', 1)[0]",
        "typedef_respelling": "its vocabulary is encoded_type_match's grammar",
    }
    phantom = {
        hid
        for hid, h in registry.items()
        if hid not in owned
        and not set(heuristic_callables(h)) & owning_callables
        and hid not in uninventoried
    }
    assert not phantom, f"registered heuristics that own no inventoried site: {phantom}"
    assert set(uninventoried) <= set(registry)


@pytest.mark.repo_scan
def test_exemption_rows_are_well_formed() -> None:
    bad = {k: v for k, v in HEURISTICS.items() if v not in EXEMPTION_REASONS}
    assert not bad, f"rows naming no exemption category: {bad}"
    assert all(r.strip() for r in EXEMPTION_REASONS.values())


def test_exemptions_are_shrink_only() -> None:
    counts = collections.Counter(HEURISTICS.values())
    over = {c: n for c, n in counts.items() if n > EXEMPTION_CEILINGS.get(c, 0)}
    assert not over, f"exemptions grew past their ceiling: {over}"
    slack = {c: EXEMPTION_CEILINGS[c] - counts.get(c, 0) for c in EXEMPTION_CEILINGS}
    assert not any(slack.values()), f"lower EXEMPTION_CEILINGS to match: {slack}"


def test_runtime_registry_is_well_formed() -> None:
    assert registry_problems() == []


def test_every_severity_raising_heuristic_has_cells() -> None:
    raising = severity_raising_heuristics()
    assert raising, "no severity-raising heuristic registered"
    assert set(raising) <= set(COVERED), set(raising) - set(COVERED)
    for hid, h in raising.items():
        assert h.fact.id.count(".") >= 2, hid
        assert not hasattr(h, "matches"), f"{hid} exposes a name-only query"


def test_covered_heuristics_are_registered_and_name_cells() -> None:
    registry = name_heuristic_registry()
    referenced: set[str] = set()
    for name, h in COVERED.items():
        assert name in registry, f"COVERED names an unregistered heuristic {name}"
        assert h.fp_cells and h.fn_cells and h.control_cells, name
        cells = (*h.fp_cells, *h.fn_cells, *h.control_cells)
        missing = [c for c in cells if c not in CELLS]
        assert not missing, f"{name}: unknown cells {missing}"
        referenced.update(cells)
    assert referenced == set(CELLS), f"orphan cells: {set(CELLS) - referenced}"


# --------------------------------------------------------------------------
# No name reaches a breaking finding except through a declared path
# --------------------------------------------------------------------------


@pytest.mark.repo_scan
def test_no_name_heuristic_reaches_an_undeclared_breaking_kind() -> None:
    """Every BREAKING/API_BREAK kind reachable from a function that consults
    a registered handle is either one a lowering handle there declares it
    demotes (``lowers_from``), or one a severity-raising handle confirmed in
    the same reach declares it gates (``raises``)."""
    violations = raise_violations(dict(name_heuristic_registry()))
    assert not violations, (
        "a name heuristic can reach a breaking finding with no structural "
        "fact: register it through register_severity_raising_heuristic "
        "(raises=...) and gate the emission on .confirmed(), or declare the "
        f"kind in lowers_from if the name only demotes it: {violations}"
    )


@pytest.mark.repo_scan
def test_scan_reports_a_lowering_handle_that_stops_declaring_its_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Negative control: without its declaration, reserved_field's
    # neighbouring FIELD_RENAMED emission is a violation.
    registry = dict(name_heuristic_registry())
    monkeypatch.setattr(registry["reserved_field"], "lowers_from", ())
    assert any("FIELD_RENAMED" in v for v in raise_violations(registry))


@pytest.mark.repo_scan
def test_raising_declarations_are_live() -> None:
    reached = raising_declarations_reached()
    stale = {
        hid: sorted(set(h.raises) - reached.get(hid, set()))
        for hid, h in severity_raising_heuristics().items()
        if set(h.raises) - reached.get(hid, set())
    }
    assert not stale, f"raises= kinds no .confirmed() call can reach: {stale}"


@pytest.mark.repo_scan
def test_detectors_never_touch_heuristic_internals() -> None:
    """The name-only check behind a handle is reachable only from the
    registry's own modules and this harness."""
    allowed = {
        PKG / "model" / "name_heuristics.py",
        PKG / "policy" / "name_heuristics.py",
    }
    offenders = []
    for path in sorted(PKG.rglob("*.py")):
        if path in allowed or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"\._matcher\b|\bheuristic_callables\b", text):
            offenders.append(str(path.relative_to(PKG.parent)))
    assert not offenders, offenders


# --------------------------------------------------------------------------
# The registration API cannot express "raise severity" without a fact
# --------------------------------------------------------------------------


@pytest.fixture
def isolated_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Probe registrations must not leak into the process-wide registry."""
    import abicheck.model.name_heuristics as api

    name_heuristic_registry()  # load every real owner first
    monkeypatch.setattr(api, "_REGISTRY", dict(api._REGISTRY))


def test_effect_vocabulary_has_no_raise() -> None:
    assert {e.value for e in NameHeuristicEffect} == {
        "lower_confidence",
        "route_to_review",
    }


@pytest.mark.parametrize("effect", ["raise_severity", "lower_confidence", None])
@pytest.mark.usefixtures("isolated_registry")
def test_lowering_registration_rejects_a_non_enum_effect(effect: object) -> None:
    with pytest.raises(TypeError, match="effect must be a NameHeuristicEffect"):
        register_name_heuristic(
            "probe_effect",
            owner="abicheck.probe",
            effect=effect,  # type: ignore[arg-type]
            description="probe",
            matcher=bool,
        )


@pytest.mark.parametrize("fact", [None, bool, "compare.x.y"])
@pytest.mark.usefixtures("isolated_registry")
def test_raising_registration_requires_a_structural_fact(fact: object) -> None:
    with pytest.raises(TypeError, match="must name a StructuralFact"):
        register_severity_raising_heuristic(
            "probe_raise",
            owner="abicheck.probe",
            fact=fact,  # type: ignore[arg-type]
            raises=("FUNC_REMOVED",),
            description="probe",
            matcher=bool,
        )


@pytest.mark.parametrize("bad", ["holds", "Compare.x.y", "compare.x", ""])
def test_structural_fact_needs_a_dotted_name(bad: str) -> None:
    with pytest.raises(ValueError):
        StructuralFact(bad, bool)


@pytest.mark.usefixtures("isolated_registry")
def test_raising_handle_is_name_and_fact() -> None:
    h = register_severity_raising_heuristic(
        "probe_truth_table",
        owner="abicheck.probe",
        fact=StructuralFact("compare.probe.holds", bool),
        raises=("FUNC_REMOVED",),
        description="probe",
        matcher=lambda name: name.startswith("x"),
    )
    # Exhaustive truth table: only name AND fact confirms.
    for name in ("x1", "y1"):
        for fact in (True, False):
            assert h.confirmed(name, fact) is (name == "x1" and fact)


@pytest.mark.usefixtures("isolated_registry")
def test_lazy_fact_input_is_built_only_after_the_name_nominates() -> None:
    built: list[str] = []
    h = register_severity_raising_heuristic(
        "probe_lazy",
        owner="abicheck.probe",
        fact=StructuralFact("compare.probe.holds", bool),
        raises=("FUNC_REMOVED",),
        description="probe",
        matcher=lambda name: name.startswith("x"),
    )
    for name in ("y1", "x1"):
        lazy = LazyFactInput(lambda name=name: built.append(name) or True)
        assert h.confirmed(name, lazy) is (name == "x1")
    assert built == ["x1"]


@pytest.mark.usefixtures("isolated_registry")
def test_owner_collision_is_rejected() -> None:
    with pytest.raises(ValueError, match="already registered"):
        register_name_heuristic(
            "enum_sentinel",
            owner="abicheck.someone_else",
            effect=NameHeuristicEffect.LOWER_CONFIDENCE,
            description="probe",
            matcher=bool,
        )


def test_moving_a_spelling_check_out_of_its_matcher_unresolves_it() -> None:
    # The resolver keys on the registered matcher/helpers, so a copy of the
    # same check in an unregistered function is not covered by it.
    site = (
        "abicheck.compare.naming_conventions::_unregistered_copy::affix.startswith:'x'"
    )
    assert resolve_site(site) is None
    vocab = (
        "abicheck.compare.naming_conventions::<module>::vocab:_INTERNAL_NAME_PATTERNS"
    )
    assert resolve_site(vocab) == "elf_internal_symbol_name"


# --------------------------------------------------------------------------
# Oracle cells
# --------------------------------------------------------------------------


@pytest.mark.parametrize("cell_id", sorted(CELLS))
def test_heuristic_cell_oracle(cell_id: str) -> None:
    assert oracle_violations(cell_id, CELLS[cell_id]) == []


# --------------------------------------------------------------------------
# Seeded mutants: reintroduce a historical heuristic bug, the oracle reports it
# --------------------------------------------------------------------------


def _violations(prefix: str) -> list[str]:
    return [
        v
        for cid, cell in CELLS.items()
        if cid.startswith(prefix)
        for v in oracle_violations(cid, cell)
    ]


def test_seeded_mutant_raw_substring_sentinel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pre-token matching: ``max``/``end``/``last`` anywhere in the name."""
    monkeypatch.setattr(
        ENUM_SENTINEL,
        "_matcher",
        lambda n: any(t in n.lower() for t in ("max", "last", "count", "end", "num")),
    )
    found = _violations("sentinel.fn.")
    assert len({v.split(":", 1)[0] for v in found}) == 3, found


def test_seeded_mutant_1411_bare_tag_type_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-#1411: any enum type spelled ``*_tag`` was a serialization registry."""
    monkeypatch.setattr(
        diff_serialization_mod,
        "_enum_type_is_tag_registry",
        lambda n: n.rsplit("::", 1)[-1].lower().removesuffix("_t").endswith("tag"),
    )
    assert any(
        "unexpected serialization_tag_changed" in v for v in _violations("tag.fp.")
    )


def test_seeded_mutant_1411_promotion_without_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``preview::f(int)`` "promoted" to ``v1::f(double)`` by leaf name alone."""

    def leaf_only(item, removed, root):  # type: ignore[no-untyped-def]
        if item.leaf != removed.leaf:
            return None
        path = _scope_path_for_mutant(item)
        return path if path and path[0] == root else None

    monkeypatch.setattr(
        diff_namespaces_mod, "_same_leaf_and_signature_under_root", leaf_only
    )
    found = _violations("experimental.fp.")
    assert any("experimental_removed_without_replacement" in v for v in found), found


def test_seeded_mutant_1231_substring_internal_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Internal-namespace convention matched as a substring, not a segment."""
    monkeypatch.setattr(
        internal_leak_mod,
        "is_internal_type",
        lambda name, *a, **k: any(s in name for s in ("detail", "impl", "internal")),
    )
    assert _violations("internal_ns.fn."), "oracle missed a substring-matched namespace"


def test_unmutated_pipeline_passes_the_mutant_cells() -> None:
    for prefix in ("sentinel.fn.", "tag.fp.", "experimental.fp.", "internal_ns.fn."):
        assert _violations(prefix) == [], prefix


# --------------------------------------------------------------------------
# L5 dependency-target cell: provenance heuristic vetoed by linkage
# --------------------------------------------------------------------------
#
# ``is_internal_dependency_node`` classifies a reached node as internal from
# provenance alone (``defined_in_project`` plus a non-system name), a spelling
# heuristic. Linkage is the structural veto: an internal-linkage entity defined
# in a translation-unit source is the function's own implementation (catalog
# case232). FP cell: provenance says internal, linkage vetoes -> no finding.
# FN cell: a near-miss spelling (anonymous-looking label, header-defined
# internal linkage) keeps the finding. Control: external linkage -> finding.


def _l5_dependency_findings(target_attrs: dict, target_id: str) -> list[str]:
    from l5_graph_support import producers_ran_unless_flagged

    from abicheck.buildsource.source_graph import (
        GraphEdge,
        GraphNode,
        SourceGraphSummary,
    )
    from abicheck.buildsource.source_graph_findings import (
        diff_source_graph_findings,
    )

    nodes = [
        GraphNode(id="decl://pub", kind="source_decl", label="pub()"),
        GraphNode(id="sym://pub", kind="binary_symbol", label="pub"),
        GraphNode(id="hdr", kind="header", label="api.h"),
        GraphNode(id=target_id, kind="source_decl", attrs=target_attrs),
    ]
    base = [
        GraphEdge(src="decl://pub", dst="sym://pub", kind="SOURCE_DECL_MAPS_TO_SYMBOL"),
        GraphEdge(src="hdr", dst="decl://pub", kind="SOURCE_DECLARES"),
        GraphEdge(src="decl://pub", dst="decl://pub", kind="DECL_CALLS_DECL"),
    ]
    old = SourceGraphSummary(nodes=nodes, edges=base)
    new = SourceGraphSummary(
        nodes=nodes,
        edges=[
            *base,
            GraphEdge(src="decl://pub", dst=target_id, kind="DECL_CALLS_DECL"),
        ],
    )
    old, new = producers_ran_unless_flagged(old, new)
    return [c.kind.value for c in diff_source_graph_findings(old, new)]


_DEP = "public_api_internal_dependency_added"


@pytest.mark.parametrize(
    ("cell", "target_id", "attrs", "reported"),
    [
        ("fp_anon_namespace", "decl://_ZN2ui12_GLOBAL__N_14headE",
         {"defined_in_project": True, "def_file": "/p/impl.cpp"}, False),
        ("fp_file_static_marker", "decl://cache",
         {"defined_in_project": True, "def_file": "/p/impl.cc", "tu_local": True}, False),
        ("fn_anonymous_looking_label", "decl://_ZN6detail9anonymousEv",
         {"defined_in_project": True, "def_file": "/p/impl.cpp"}, True),
        ("fn_internal_linkage_in_header", "decl://_ZL6helperv",
         {"defined_in_project": True, "def_file": "/p/detail.h"}, True),
        ("control_external_linkage", "decl://_ZN6detail6helperEv",
         {"defined_in_project": True, "def_file": "/p/impl.cpp"}, True),
    ],
)  # fmt: skip
def test_l5_internal_dependency_provenance_vetoed_by_linkage(
    cell: str, target_id: str, attrs: dict, reported: bool
) -> None:
    assert (_DEP in _l5_dependency_findings(attrs, target_id)) is reported, cell
