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

"""Unit tests for abicheck.extract.dwarf_layout_backfill."""

from __future__ import annotations

import pytest

from abicheck.extract.dwarf_layout_backfill import (
    DwarfLayoutCoherence,
    _backfilled_record,
    backfill_dwarf_layout,
    dwarf_layout_types_or_empty,
)
from abicheck.model import Fact, Function, Param, RecordType, TypeField, Variable
from abicheck.model.availability import FactStatus


def _dwarf_meta(has_dwarf: bool):
    class _M:
        pass

    m = _M()
    m.has_dwarf = has_dwarf
    return m


class TestDwarfLayoutTypesOrEmpty:
    """Backfill layouts only for the actual Clang header frontend."""

    @pytest.mark.parametrize(
        (
            "is_clang_backend",
            "has_dwarf",
            "symbols_only",
            "debug_presence_only",
            "debug_format",
        ),
        [
            (True, False, False, False, None),
            (True, True, True, False, None),
            (True, True, False, True, None),
            (True, True, False, False, "btf"),
            (True, True, False, False, "ctf"),
        ],
        ids=[
            "no-dwarf",
            "symbols-only",
            "debug-presence-only",
            "forced-btf",
            "forced-ctf",
        ],
    )
    def test_no_op_gates(
        self,
        is_clang_backend: bool,
        has_dwarf: bool,
        symbols_only: bool,
        debug_presence_only: bool,
        debug_format: str | None,
    ) -> None:
        """Each gate is a no-op on its own: no DWARF, either of
        the two evidence-skipping modes (CodeRabbit: the original tests
        didn't cover debug_presence_only, so a regression there could have
        started building a full DWARF snapshot it never needs), or a forced
        BTF/CTF debug format (Codex review: dwarf_meta.has_dwarf is
        repurposed to mean "has BTF/CTF" for those formats, and no real
        DwarfSession is opened, so extract_dwarf_declarations would otherwise
        open so_path itself and silently backfill from whatever real DWARF
        the binary happens to also carry — bypassing the caller's explicit
        format choice)."""
        result = dwarf_layout_types_or_empty(
            None,
            None,
            _dwarf_meta(has_dwarf),
            is_clang_backend,
            symbols_only=symbols_only,
            debug_presence_only=debug_presence_only,
            debug_format=debug_format,
            session=None,
        )
        assert result == []

    @pytest.mark.parametrize("is_clang", (True, False))
    def test_extracts_signatures_and_backfills_only_clang_layouts(
        self, monkeypatch: pytest.MonkeyPatch, is_clang: bool
    ) -> None:
        import abicheck.dwarf_snapshot as dwarf_snapshot

        expected = [RecordType(name="Point", kind="struct", size_bits=64)]

        class _FakeSnap:
            types = expected
            functions = [Function("point", "point", "void", params=[Param("n", "int")])]
            variables = [Variable("offset", "offset", "int", alignment_bits=128)]
            resolved_slot_types = {"param0\tpoint": "int"}
            declarations = property(lambda self: self)
            resolved_slot_types = None

        calls = []

        def _fake_build(so_path, elf_meta, *, session):
            calls.append((so_path, session))
            return _FakeSnap()

        monkeypatch.setattr(dwarf_snapshot, "extract_dwarf_declarations", _fake_build)

        meta = _dwarf_meta(True)
        result = dwarf_layout_types_or_empty(
            "libfoo.so",
            None,
            meta,
            is_clang,
            symbols_only=False,
            debug_presence_only=False,
            debug_format=None,
            session=None,
        )
        assert result == (expected if is_clang else [])
        assert calls == [("libfoo.so", None)]
        point = meta.function_signatures["point"]
        assert point.params[0].type_name == point.params[0].resolved_type == "int"
        assert meta.variable_signatures["offset"].alignment_bits_fact == Fact.present(
            128
        )

    def test_extracts_dwarf_types_when_debug_format_is_dwarf(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An explicitly forced debug_format="dwarf" is not treated as a
        BTF/CTF override — it's the normal real-DWARF path."""
        import abicheck.dwarf_snapshot as dwarf_snapshot

        expected = [RecordType(name="Point", kind="struct", size_bits=64)]

        class _FakeSnap:
            types = expected
            functions = ()
            variables = ()
            resolved_slot_types = None
            declarations = property(lambda self: self)
            resolved_slot_types = None

        monkeypatch.setattr(
            dwarf_snapshot,
            "extract_dwarf_declarations",
            lambda *a, **k: _FakeSnap(),
        )

        result = dwarf_layout_types_or_empty(
            "libfoo.so",
            None,
            _dwarf_meta(True),
            True,
            symbols_only=False,
            debug_presence_only=False,
            debug_format="dwarf",
            session=None,
        )
        assert result == expected


class TestBackfillDwarfLayout:
    def test_backfills_size_and_field_offsets(self) -> None:
        header = RecordType(
            name="Point",
            kind="struct",
            fields=[TypeField(name="x", type="int"), TypeField(name="y", type="int")],
        )
        dwarf = RecordType(
            name="Point",
            kind="struct",
            size_bits=64,
            alignment_bits=32,
            fields=[
                TypeField(name="x", type="int", offset_bits=0),
                TypeField(name="y", type="int", offset_bits=32),
            ],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert len(out) == 1
        assert out[0].size_bits == 64
        assert out[0].alignment_bits == 32
        assert [f.offset_bits for f in out[0].fields] == [0, 32]

    def test_leaves_field_untouched_when_already_offset_or_unmatched(self) -> None:
        """A field that already has an offset (e.g. from a prior backfill), or
        one with no same-named DWARF counterpart, is left as-is rather than
        overwritten or dropped."""
        header = RecordType(
            name="Point",
            kind="struct",
            fields=[
                TypeField(name="x", type="int", offset_bits=0),  # already known
                TypeField(name="ghost", type="int"),  # no DWARF counterpart
            ],
        )
        dwarf = RecordType(
            name="Point",
            kind="struct",
            size_bits=64,
            fields=[TypeField(name="x", type="int", offset_bits=999)],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].fields[0].offset_bits == 0  # untouched, not overwritten with 999
        assert out[0].fields[1].offset_bits is None  # left alone, not dropped

    def test_leaves_castxml_derived_type_untouched(self) -> None:
        """A type that already has size_bits (castxml) must not be touched,
        even if a same-named DWARF type carries different layout."""
        header = RecordType(name="Point", kind="struct", size_bits=64)
        dwarf = RecordType(name="Point", kind="struct", size_bits=128)
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 64

    def test_unique_bare_name_without_field_overlap_is_not_trusted(self) -> None:
        """A unique bare-name candidate is not necessarily the *right* one:
        if the public header type's own DWARF counterpart is simply absent
        (e.g. declared in a broad header but not instantiated by this
        binary), an unrelated internal helper coincidentally sharing the
        bare name (`impl::Foo` for public `Foo`) would otherwise be accepted
        as the sole candidate with nothing to disambiguate against (Codex
        review). Field-name overlap is required as corroboration."""
        header = RecordType(
            name="Foo",
            kind="struct",
            fields=[TypeField(name="public_field", type="int")],
        )
        unrelated = RecordType(
            name="impl::Foo",
            kind="struct",
            size_bits=999,
            fields=[TypeField(name="internal_thing", type="void *")],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_unique_bare_name_with_field_overlap_is_trusted(self) -> None:
        """The common, legitimate case: same source, so fields genuinely
        overlap — corroboration passes and the match is used."""
        header = RecordType(
            name="Foo",
            kind="struct",
            fields=[TypeField(name="x", type="int")],
        )
        dwarf = RecordType(
            name="Foo",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 32

    def test_both_sides_empty_fields_is_trusted(self) -> None:
        """Two empty tag types have no fields to disagree on; the name match
        alone is trusted (matches the pre-corroboration behavior for this
        case, e.g. case94_empty_tag_gained_state before a field is added)."""
        header = RecordType(name="Tag", kind="struct")
        dwarf = RecordType(name="Tag", kind="struct", size_bits=8)
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 8

    def test_empty_dwarf_fields_from_anonymous_aggregate_is_trusted(self) -> None:
        """Regression (Codex review): a struct whose only members come from an
        anonymous struct/union (`struct Foo { union { int i; float f; }; };`)
        is flattened onto the header side by dumper_clang.py (header.fields
        lists i/f directly). The DWARF builder now flattens a *supported*
        anonymous aggregate too (dwarf_snapshot.py's
        _flatten_anonymous_member), but dwarf.fields staying empty is still
        a defensive fallback this must handle (CodeRabbit review) — an
        unsupported producer/shape, or a cached snapshot predating that
        flatten, would otherwise be permanently layout-blind under the clang
        backend even though DWARF does carry the record's real size_bits.
        Same (unscoped) name on both sides, so this is trusted via the
        exact-name path only because has_anonymous_aggregate_fields is set
        (header.fields is non-empty here) and dwarf.vtable is empty — not
        regardless of the flag."""
        header = RecordType(
            name="Foo",
            kind="struct",
            fields=[TypeField(name="i", type="int"), TypeField(name="f", type="float")],
            has_anonymous_aggregate_fields=True,
        )
        dwarf = RecordType(name="Foo", kind="struct", size_bits=32, fields=[])
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 32

    def test_nonempty_header_against_dwarf_empty_with_different_bases_is_never_guessed(
        self,
    ) -> None:
        """Regression (Codex review): the anonymous-aggregate exception above
        used to trust *any* header-has-fields/dwarf-empty match unconditionally,
        even when the header type declares bases that don't overlap the unique
        DWARF candidate's — e.g. a public `struct Foo : PublicBase { int x; }`
        matched against an unrelated, genuinely fieldless `impl::Foo :
        InternalBase {}` that merely shares the bare suffix. Base-class overlap
        is now checked here too, not just in the "both fieldless" case."""
        header = RecordType(
            name="Foo",
            kind="struct",
            bases=["PublicBase"],
            fields=[TypeField(name="x", type="int")],
        )
        unrelated = RecordType(
            name="impl::Foo",
            kind="struct",
            size_bits=8,
            bases=["InternalBase"],
            fields=[],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_empty_header_against_nonempty_dwarf_is_never_guessed(self) -> None:
        """Regression (Codex review): the anonymous-aggregate exception only
        justifies trusting a one-sided-empty match in the header-has-fields,
        dwarf-empty direction. The reverse — an empty header tag type (e.g.
        `struct Foo {};`, never itself emitted in DWARF) matched to a unique
        but unrelated internal `impl::Foo { int x; }` via bare-name suffix —
        must NOT be trusted: that would silently backfill the public empty
        type's layout from a type that isn't actually the same declaration."""
        header = RecordType(name="Foo", kind="struct", fields=[])
        unrelated = RecordType(
            name="impl::Foo",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int")],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_fieldless_but_different_bases_is_never_guessed(self) -> None:
        """Regression (Codex review): a fieldless C++ record's ABI surface can
        still come from its base classes (an empty derived class) or virtual
        methods, so "both sides have no data fields" alone must not be
        trusted when the header and the unique DWARF candidate declare
        different bases — that's the same unrelated-internal-type risk as
        the field-overlap check, just via a different ABI-surface signal."""
        header = RecordType(name="Foo", kind="class", fields=[], bases=["PublicBase"])
        unrelated = RecordType(
            name="impl::Foo",
            kind="class",
            size_bits=64,
            fields=[],
            bases=["InternalBase"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_fieldless_with_matching_base_is_trusted(self) -> None:
        """The legitimate counterpart: same source, so the base class name
        genuinely overlaps even though neither side has data fields (e.g. an
        empty derived class that only exists to establish a base relation)."""
        header = RecordType(name="Foo", kind="class", fields=[], bases=["Base"])
        dwarf = RecordType(
            name="Foo", kind="class", size_bits=8, fields=[], bases=["Base"]
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 8

    def test_fieldless_matching_base_with_namespace_asymmetry_is_trusted(self) -> None:
        """Regression (Codex review): the clang header parser stores each
        base's full `qualType` (e.g. "api::Base"), while the DWARF builder's
        base resolution only ever reads DW_AT_name (always bare, "Base",
        never scope-qualified). Comparing the raw strings would reject this
        legitimate same-declaration match; both sides must be reduced to
        their bare suffix before checking overlap."""
        header = RecordType(name="Foo", kind="class", fields=[], bases=["api::Base"])
        dwarf = RecordType(
            name="Foo", kind="class", size_bits=8, fields=[], bases=["Base"]
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 8

    def test_templated_bases_with_differing_scope_are_not_falsely_corroborated(
        self,
    ) -> None:
        """Regression (Codex review): a naive last-`::`-segment split on a
        templated base name splits *inside* the template argument instead of
        at the base's own scope qualifier — `"api::Base<detail::Tag>"` and an
        unrelated `"other::Different<detail::Tag>"` would both naively reduce
        to `"Tag>"` and appear to overlap. A fieldless public `Foo` deriving
        from `api::Base<detail::Tag>` must not be corroborated against an
        unrelated `impl::Foo` deriving from `other::Different<detail::Tag>`
        just because both templates happen to close over the same argument."""
        header = RecordType(
            name="Foo",
            kind="class",
            fields=[],
            bases=["api::Base<detail::Tag>"],
        )
        unrelated = RecordType(
            name="impl::Foo",
            kind="class",
            size_bits=64,
            fields=[],
            bases=["other::Different<detail::Tag>"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_templated_bases_with_matching_scope_are_corroborated(self) -> None:
        """The legitimate counterpart: same base, same template argument,
        just with the DWARF-side asymmetry of a bare (non-scope-qualified)
        spelling — still recognized as the same base after normalization."""
        header = RecordType(
            name="Foo",
            kind="class",
            fields=[],
            bases=["api::Base<detail::Tag>"],
        )
        dwarf = RecordType(
            name="Foo",
            kind="class",
            size_bits=16,
            fields=[],
            bases=["Base<detail::Tag>"],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 16

    def test_fieldless_virtual_base_only_mismatch_is_never_guessed(self) -> None:
        """Regression (Codex review): virtual inheritance is stored in
        RecordType.virtual_bases, not .bases, on both the clang header
        parser and the DWARF builder. A fieldless class that only inherits
        virtually (`Foo : virtual PublicBase`) would otherwise leave both
        `.bases` sets empty and fall through to the "truly trivial" trust
        path even when the unique DWARF candidate is an unrelated class
        with a different virtual base (`impl::Foo : virtual InternalBase`)."""
        header = RecordType(
            name="Foo", kind="class", fields=[], virtual_bases=["PublicBase"]
        )
        unrelated = RecordType(
            name="impl::Foo",
            kind="class",
            size_bits=64,
            fields=[],
            virtual_bases=["InternalBase"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_fieldless_with_matching_virtual_base_is_trusted(self) -> None:
        """The legitimate counterpart: same source, so the virtual base name
        genuinely overlaps even though neither side has data fields or
        ordinary (non-virtual) bases."""
        header = RecordType(name="Foo", kind="class", fields=[], virtual_bases=["Base"])
        dwarf = RecordType(
            name="Foo",
            kind="class",
            size_bits=16,
            fields=[],
            virtual_bases=["Base"],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 16

    def test_fieldless_and_baseless_on_both_sides_is_trusted(self) -> None:
        """A truly trivial record (no fields, no bases on either side) has
        nothing left to disagree on beyond the name match itself — same
        residual-risk trade-off already accepted for plain tag types."""
        header = RecordType(name="Tag", kind="struct", fields=[], bases=[])
        dwarf = RecordType(name="Tag", kind="struct", size_bits=8, fields=[], bases=[])
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 8

    def test_suffix_only_match_with_no_remaining_evidence_is_never_guessed(
        self,
    ) -> None:
        """Regression (CodeRabbit review): with zero fields and zero bases on
        either side, name equality is the only signal left — and a *suffix*
        match (the unique DWARF candidate is only reached via the bare-name
        fallback, e.g. `impl::Foo` recovered for a public `Foo`) is a weaker
        signal than an exact match, since it already means the header's bare
        name lacks the scope DWARF's qualified name carries. Stacking that on
        top of zero field/base evidence must not be trusted."""
        header = RecordType(name="Foo", kind="struct", fields=[], bases=[])
        unrelated = RecordType(
            name="impl::Foo", kind="struct", size_bits=8, fields=[], bases=[]
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_suffix_only_match_with_no_remaining_evidence_and_header_fields_is_never_guessed(
        self,
    ) -> None:
        """An *ordinary* struct with real fields (has_anonymous_aggregate_fields
        left False — not an anonymous-aggregate flatten) matched via bare
        suffix to an unrelated, genuinely empty type must still be rejected:
        "the header happens to have fields" alone is not the same structural
        guarantee as knowing those fields came from a flatten (CodeRabbit
        review; see test_namespaced_anonymous_aggregate_suffix_match_is_trusted
        below for the case that IS trusted)."""
        header = RecordType(
            name="Foo",
            kind="struct",
            fields=[TypeField(name="x", type="int")],
        )
        unrelated = RecordType(name="impl::Foo", kind="struct", size_bits=8, fields=[])
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_exact_name_match_with_populated_header_and_empty_dwarf_is_never_guessed(
        self,
    ) -> None:
        """A public `api::Foo { int x; }` with no DWARF emission of its own
        must not be backfilled from an unrelated, genuinely global-scope,
        empty `Foo` just because both carry the bare `name` "Foo": the
        match key is the qualified spelling (`qualified_name`), which the
        clang header parser sets for every scoped record."""
        header = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="x", type="int")],
        )
        unrelated = RecordType(name="Foo", kind="struct", size_bits=8, fields=[])
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_exact_name_match_anonymous_aggregate_flag_does_not_trust_unrelated_polymorphic_type(
        self,
    ) -> None:
        """The exact-match branch's anonymous-aggregate exception needs the
        same `not dwarf.vtable` guard as the suffix-match branch, for the
        identical reason (Codex review): an unrelated, fieldless but
        polymorphic `Foo` must not hand its real vtable/size over to a
        public anonymous-aggregate `Foo` just because both names are bare
        and equal."""
        header = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="i", type="int"), TypeField(name="f", type="float")],
            has_anonymous_aggregate_fields=True,
        )
        unrelated = RecordType(
            name="Foo",
            kind="class",
            size_bits=64,
            fields=[],
            vtable=["_ZN3Foo1fEv"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_exact_name_match_fieldless_header_does_not_trust_unrelated_polymorphic_type(
        self,
    ) -> None:
        """Regression (Codex review, fresh evidence): a genuinely fieldless
        header record (no aggregate flatten either) exact-matching a unique,
        unrelated, fieldless-but-*polymorphic* DWARF candidate must still be
        rejected — a public `api::Foo {}` with no DWARF emission of its own
        must not inherit an unrelated internal `Foo`'s real vtable/size just
        because both names are bare and equal and neither has fields. The
        `not dwarf.vtable` guard applies to the trivial-fieldless branch,
        not only the anonymous-aggregate one."""
        header = RecordType(
            name="Foo", qualified_name="api::Foo", kind="class", fields=[], bases=[]
        )
        unrelated = RecordType(
            name="Foo",
            kind="class",
            size_bits=64,
            fields=[],
            bases=[],
            vtable=["_ZN3Foo1fEv"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_namespaced_anonymous_aggregate_suffix_match_is_trusted(self) -> None:
        """Regression (Codex review): a *namespaced* anonymous-aggregate
        record (`namespace api { struct Foo { union { int i; float f; }; };
        }`) has clang emit the header record as bare "Foo". The DWARF builder
        now flattens a *supported* anonymous aggregate the same way (see
        dwarf_snapshot.py's _flatten_anonymous_member), but an empty
        dwarf.fields here still needs to be trusted as a defensive fallback
        (CodeRabbit review) — an unsupported producer/shape, or an older
        cached snapshot predating that flatten, would otherwise be
        permanently layout-blind under the clang backend, defeating the
        point of the anonymous-aggregate exception for exactly the
        namespaced case it needs to cover. has_anonymous_aggregate_fields is
        the structural signal that distinguishes it from the rejected case
        above: set by the clang parser itself, not inferred from field
        non-emptiness. Trusted only because has_anonymous_aggregate_fields
        is set and dwarf.vtable is empty here."""
        header = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="i", type="int"), TypeField(name="f", type="float")],
            has_anonymous_aggregate_fields=True,
        )
        dwarf = RecordType(name="api::Foo", kind="struct", size_bits=32, fields=[])
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 32

    def test_anonymous_aggregate_flag_does_not_trust_unrelated_polymorphic_type(
        self,
    ) -> None:
        """Regression (Codex review): has_anonymous_aggregate_fields alone
        doesn't vouch for the *specific* unique suffix-matched candidate — an
        unrelated `impl::Foo` that is fieldless and baseless but polymorphic
        (virtual methods only) would otherwise pass every check and hand its
        real vtable/size over to the public anonymous-aggregate type. DWARF's
        builder (unlike the header parser) does populate `vtable` for a truly
        polymorphic type, so a non-empty dwarf.vtable here must still block
        the match."""
        header = RecordType(
            name="Foo",
            kind="struct",
            fields=[TypeField(name="i", type="int"), TypeField(name="f", type="float")],
            has_anonymous_aggregate_fields=True,
        )
        unrelated = RecordType(
            name="impl::Foo",
            kind="class",
            size_bits=64,
            fields=[],
            vtable=["_ZN4impl3Foo1fEv"],
        )
        out, _coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None

    def test_union_vs_struct_kind_mismatch_is_never_guessed(self) -> None:
        """Regression (Codex review): a struct and a union can share a bare
        name and even a field name while having fundamentally different
        layouts (a union's members overlap in memory; a struct's don't) —
        field-name overlap corroboration alone is not enough to accept a
        match across that boundary. `is_union` must agree first."""
        header = RecordType(
            name="Foo",
            kind="struct",
            is_union=False,
            fields=[TypeField(name="x", type="int")],
        )
        dwarf_union = RecordType(
            name="impl::Foo",
            kind="union",
            is_union=True,
            size_bits=64,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf_union])
        assert out[0].size_bits is None

    def test_leaves_opaque_type_untouched(self) -> None:
        header = RecordType(name="Handle", kind="struct", is_opaque=True)
        dwarf = RecordType(name="Handle", kind="struct", size_bits=64)
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits is None
        assert out[0].is_opaque

    def test_leaves_template_pattern_untouched(self) -> None:
        """A class template's pattern body (e.g. clang's CXXRecordDecl inside a
        ClassTemplateDecl) shares the bare name "Foo" with any unrelated real
        type or instantiation named "Foo" in DWARF — matching it by name would
        silently attach the wrong layout, since the pattern itself has no
        fixed layout for any one instantiation (Codex review)."""
        header = RecordType(
            name="Buffer",
            kind="class",
            is_template_pattern=True,
            fields=[TypeField(name="data_", type="T *")],
        )
        dwarf = RecordType(name="Buffer", kind="class", size_bits=128)
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits is None
        assert out[0].is_template_pattern
        assert [f.name for f in out[0].fields] == ["data_"]

    def test_matches_namespaced_dwarf_name_by_qualified_name(self) -> None:
        """The clang header backend keeps the bare `name` ("Foo") and puts
        the scope in `qualified_name` ("api::Foo"), which DWARF spells as
        the record's own name; the qualified spelling is the match key."""
        header = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="v", type="int")],
        )
        dwarf = RecordType(
            name="api::Foo",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="v", type="int", offset_bits=0)],
        )
        out, _coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 32
        assert out[0].fields[0].offset_bits == 0

    def test_ambiguous_suffix_is_never_guessed(self) -> None:
        """Two different DWARF types sharing a bare suffix (different
        namespaces) must never be silently attached to the wrong header
        type — this is the dangerous half of the namespace-matching gap
        (Codex review): a wrong match would be silent data corruption, not
        just a missed backfill."""
        header = RecordType(name="Foo", kind="struct")
        dwarf_a = RecordType(name="ns_a::Foo", kind="struct", size_bits=32)
        dwarf_b = RecordType(name="ns_b::Foo", kind="struct", size_bits=999)
        out, _coherence = backfill_dwarf_layout([header], [dwarf_a, dwarf_b])
        assert out[0].size_bits is None

    def test_global_and_namespaced_same_bare_name_each_take_their_own(
        self,
    ) -> None:
        """A global ``Foo`` and a namespaced ``api::Foo`` share a leaf name
        but are different entities: each header record takes the layout of
        the DWARF record spelled exactly like its own qualified name, never
        the other's."""
        header_global = RecordType(name="Foo", kind="struct")
        header_api = RecordType(name="Foo", qualified_name="api::Foo", kind="struct")
        dwarf_global = RecordType(name="Foo", kind="struct", size_bits=64)
        dwarf_namespaced = RecordType(name="api::Foo", kind="struct", size_bits=999)
        for dwarf in (
            [dwarf_global, dwarf_namespaced],
            [dwarf_namespaced, dwarf_global],
        ):
            out, _coherence = backfill_dwarf_layout([header_global, header_api], dwarf)
            assert [o.size_bits for o in out] == [64, 999]
        out, _coherence = backfill_dwarf_layout([header_global], [dwarf_namespaced])
        assert out[0].size_bits is None

    def test_no_dwarf_types_is_a_no_op(self) -> None:
        header = RecordType(name="Point", kind="struct")
        out, coherence = backfill_dwarf_layout([header], [])
        assert out == [header]
        assert coherence is None

    def test_duplicate_header_bare_names_are_never_backfilled(self) -> None:
        """Regression (Codex review): the clang header parser never
        namespace-qualifies RecordType.name, so two distinct public records
        colliding on the same bare name (api::Foo and impl::Foo, both
        stored as "Foo") would otherwise both match the same unique DWARF
        candidate and get aliased to its layout. Both header records must
        be left unmatched, even though the DWARF candidate itself is
        genuinely unique and unambiguous on its own."""
        header_a = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="x", type="int")],
        )
        header_b = RecordType(
            name="Foo",
            qualified_name="api::Foo",
            kind="struct",
            fields=[TypeField(name="x", type="int")],
        )
        dwarf = RecordType(
            name="api::Foo",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, _coherence = backfill_dwarf_layout([header_a, header_b], [dwarf])
        assert out[0].size_bits is None
        assert out[1].size_bits is None


class TestDwarfLayoutCoherence:
    """P0 evidence-coherence audit: backfill_dwarf_layout's observability
    return value. Must never change which records get backfilled (covered
    by TestBackfillDwarfLayout above) -- only report what happened."""

    def test_successful_backfill_is_matched(self) -> None:
        header = RecordType(
            name="Point", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        dwarf = RecordType(
            name="Point",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, coherence = backfill_dwarf_layout([header], [dwarf])
        assert out[0].size_bits == 32
        assert coherence == DwarfLayoutCoherence(status="matched", matched=("Point",))

    def test_no_dwarf_candidate_is_partial_unavailable_type(self) -> None:
        header = RecordType(
            name="Point", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        unrelated = RecordType(
            name="Other",
            kind="struct",
            size_bits=64,
            fields=[TypeField(name="y", type="int", offset_bits=0)],
        )
        out, coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None  # unchanged: no candidate to trust
        assert coherence.status == "partial"
        assert coherence.unavailable_types == ("Point",)
        assert coherence.matched == ()
        assert coherence.mismatched == ()

    def test_kind_mismatch_is_mismatch_status(self) -> None:
        header = RecordType(
            name="Foo", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        dwarf_union = RecordType(
            name="Foo",
            kind="union",
            is_union=True,
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, coherence = backfill_dwarf_layout([header], [dwarf_union])
        assert out[0].size_bits is None  # unchanged: kind mismatch rejected
        assert coherence.status == "mismatch"
        assert coherence.mismatched == ("Foo",)
        assert coherence.matched == ()

    def test_same_leaf_in_another_scope_is_unavailable_not_mismatch(self) -> None:
        header = RecordType(
            name="Foo", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        # Same leaf name, different scope: a different entity, so there is
        # no candidate at all -- not a candidate that disagreed.
        unrelated = RecordType(
            name="ns::Foo",
            kind="struct",
            size_bits=64,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, coherence = backfill_dwarf_layout([header], [unrelated])
        assert out[0].size_bits is None
        assert coherence.status == "partial"
        assert coherence.unavailable_types == ("Foo",)
        assert coherence.mismatched == ()

    def test_ambiguous_qualified_name_is_partial_ambiguous(self) -> None:
        header_a = RecordType(
            name="Foo", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        header_b = RecordType(
            name="Foo", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        dwarf = RecordType(
            name="Foo",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        out, coherence = backfill_dwarf_layout([header_a, header_b], [dwarf])
        assert out[0].size_bits is None
        assert coherence.status == "partial"
        assert coherence.ambiguous == ("Foo", "Foo")
        assert coherence.matched == ()
        assert coherence.mismatched == ()

    def test_mismatch_wins_over_partial_when_both_present(self) -> None:
        matched_header = RecordType(
            name="Point", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        matched_dwarf = RecordType(
            name="Point",
            kind="struct",
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        mismatch_header = RecordType(
            name="Foo", kind="struct", fields=[TypeField(name="x", type="int")]
        )
        mismatch_dwarf = RecordType(
            name="Foo",
            kind="union",
            is_union=True,
            size_bits=32,
            fields=[TypeField(name="x", type="int", offset_bits=0)],
        )
        no_candidate_header = RecordType(
            name="Bar", kind="struct", fields=[TypeField(name="z", type="int")]
        )
        out, coherence = backfill_dwarf_layout(
            [matched_header, mismatch_header, no_candidate_header],
            [matched_dwarf, mismatch_dwarf],
        )
        assert out[0].size_bits == 32  # Point still backfilled
        assert coherence.status == "mismatch"
        assert coherence.matched == ("Point",)
        assert coherence.mismatched == ("Foo",)
        assert coherence.unavailable_types == ("Bar",)

    def test_types_needing_no_backfill_produce_matched_status(self) -> None:
        already_has_layout = RecordType(name="Point", kind="struct", size_bits=32)
        out, coherence = backfill_dwarf_layout(
            [already_has_layout],
            [RecordType(name="Unrelated", kind="struct", size_bits=64)],
        )
        assert out == [already_has_layout]
        assert coherence == DwarfLayoutCoherence(status="matched")


class TestBackfilledRecordFactSync:
    """ADR-063 Phase 0 (Codex review): dataclasses.replace() re-invokes
    RecordType.__post_init__ with EVERY field of the header-side record,
    including its own (pre-backfill) vtable_fact/vptr_offset_bits_fact —
    which, without this fix, silently reverted the just-backfilled DWARF
    scalar back to the header's own pre-backfill value."""

    def test_vptr_offset_bits_fact_matches_backfilled_scalar(self) -> None:
        header = RecordType(name="Widget", kind="class", vptr_offset_bits=None)
        dwarf = RecordType(name="Widget", kind="class", vptr_offset_bits=0)
        merged = _backfilled_record(header, dwarf)
        assert merged.vptr_offset_bits == 0
        assert merged.vptr_offset_bits_fact is not None
        assert merged.vptr_offset_bits_fact.status is FactStatus.PRESENT
        assert merged.vptr_offset_bits_fact.value == 0

    def test_vtable_fact_matches_backfilled_scalar(self) -> None:
        header = RecordType(name="Widget", kind="class", vtable=[])
        dwarf = RecordType(name="Widget", kind="class", vtable=["_ZN6WidgetD1Ev"])
        merged = _backfilled_record(header, dwarf)
        assert merged.vtable == ["_ZN6WidgetD1Ev"]
        assert merged.vtable_fact is not None
        assert merged.vtable_fact.status is FactStatus.PRESENT
        assert merged.vtable_fact.value == ["_ZN6WidgetD1Ev"]

    def test_dwarf_own_partial_vtable_fact_survives_backfill(self) -> None:
        """Codex review, PR #1213: the vtable sibling of
        ``test_dwarf_own_fact_status_carries_when_dwarf_value_wins`` above.
        ADR-063 Phase 5B / T9's DWARF per-TU completeness slice can mark
        ``dwarf.vtable_fact`` as ``Fact.partial(...)`` -- when dwarf's value
        wins the backfill (the clang header backend never populates
        ``RecordType.vtable`` itself), that known-incomplete status must
        survive, not get silently promoted to ``Fact.present(...)`` by
        ``replace_with_fact_sync``'s default derivation. Losing it here
        would let ``compare/vtable_evidence.py``'s own PARTIAL decline gate
        never see the signal for any ELF dump combining the clang header
        frontend with DWARF layout backfill -- reproducing the exact
        cross-translation-unit fabrication that slice exists to close.
        """
        header = RecordType(name="Widget", kind="class", vtable=[])
        dwarf = RecordType(
            name="Widget",
            kind="class",
            vtable=["_ZN6WidgetD1Ev"],
            vtable_fact=Fact.partial(["_ZN6WidgetD1Ev"], producer="dwarf"),
        )
        merged = _backfilled_record(header, dwarf)
        assert merged.vtable == ["_ZN6WidgetD1Ev"]
        assert merged.vtable_fact == Fact.partial(["_ZN6WidgetD1Ev"], producer="dwarf")

    def test_header_own_populated_vtable_still_wins_and_fact_agrees(self) -> None:
        """Negative control: when header's own (non-empty) vtable wins --
        the castxml backend, which does populate ``RecordType.vtable``
        itself, unlike clang -- header's own Fact status must be what
        survives, not dwarf's, and not an unconditional ``Fact.present()``
        either."""
        header = RecordType(
            name="Widget",
            kind="class",
            vtable=["_ZN6WidgetD1Ev"],
            vtable_fact=Fact.partial(["_ZN6WidgetD1Ev"], producer="dwarf"),
        )
        dwarf = RecordType(
            name="Widget", kind="class", vtable=["_ZN6WidgetD2Ev", "_ZN6Widget1fEv"]
        )
        merged = _backfilled_record(header, dwarf)
        assert merged.vtable == ["_ZN6WidgetD1Ev"]
        assert merged.vtable_fact == Fact.partial(["_ZN6WidgetD1Ev"], producer="dwarf")

    def test_header_own_vptr_offset_bits_still_wins_and_fact_agrees(self) -> None:
        header = RecordType(name="Widget", kind="class", vptr_offset_bits=64)
        dwarf = RecordType(name="Widget", kind="class", vptr_offset_bits=0)
        merged = _backfilled_record(header, dwarf)
        assert merged.vptr_offset_bits == 64
        assert merged.vptr_offset_bits_fact is not None
        assert merged.vptr_offset_bits_fact.value == 64

    def test_header_own_partial_vptr_fact_survives_backfill(self) -> None:
        """Codex review, PR #909: when header's own heuristic value wins
        (dwarf doesn't override it), its real Fact.partial(...) status must
        survive too -- replace_with_fact_sync's default derivation would
        otherwise silently promote it to Fact.present(...), a confirmed
        determination the value never became."""
        header = RecordType(
            name="Widget",
            kind="class",
            vptr_offset_bits=0,
            vptr_offset_bits_fact=Fact.partial(0),
        )
        dwarf = RecordType(name="Widget", kind="class", vptr_offset_bits=64)
        merged = _backfilled_record(header, dwarf)
        assert merged.vptr_offset_bits == 0
        assert merged.vptr_offset_bits_fact == Fact.partial(0)

    def test_dwarf_own_fact_status_carries_when_dwarf_value_wins(self) -> None:
        """Negative control for the fix above: when header has no value and
        dwarf's does win, the *dwarf* side's own Fact status is what should
        be carried -- not header's stale one, and not an unconditional
        Fact.present() either."""
        header = RecordType(
            name="Widget",
            kind="class",
            vptr_offset_bits=None,
            vptr_offset_bits_fact=Fact.not_collected(),
        )
        dwarf = RecordType(
            name="Widget",
            kind="class",
            vptr_offset_bits=64,
            vptr_offset_bits_fact=Fact.partial(64),
        )
        merged = _backfilled_record(header, dwarf)
        assert merged.vptr_offset_bits == 64
        assert merged.vptr_offset_bits_fact == Fact.partial(64)

    def test_hybrid_merge_snapshots_keeps_vptr_fact_in_sync_too(self) -> None:
        # Same bug, reached via dumper_hybrid.merge_snapshots's castxml+clang
        # RecordType.replace() path rather than this module's DWARF backfill.
        from abicheck.model import AbiSnapshot
        from abicheck.workflows.dump.hybrid_merge import merge_snapshots

        old = RecordType(
            name="Widget", kind="class", size_bits=64, vptr_offset_bits=None
        )
        new = RecordType(name="Widget", kind="class", size_bits=64, vptr_offset_bits=0)
        merged_t = merge_snapshots(
            AbiSnapshot(
                library="l",
                version="1",
                types=[old],
                from_headers=True,
                ast_producer="castxml",
            ),
            AbiSnapshot(
                library="l",
                version="1",
                types=[new],
                from_headers=True,
                ast_producer="clang",
            ),
        ).type_by_name("Widget")
        assert merged_t.vptr_offset_bits == 0
        assert merged_t.vptr_offset_bits_fact.status is FactStatus.PRESENT
        assert merged_t.vptr_offset_bits_fact.value == 0


@pytest.mark.parametrize(
    "case", ["same-name", "conflict", "type", "width", "unknown-offset"]
)
def test_packed_field_layout_requires_one_complete_matching_definition(case):
    from abicheck.extract.dwarf_layout_backfill import compiled_packed_bitfields
    from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout

    field = TypeField(
        "a", "unsigned int", offset_bits=0, is_bitfield=True, bitfield_bits=3
    )
    rec = RecordType("Bits", "struct", size_bits=32, fields=[field])
    member = FieldInfo(
        "a",
        "signed int" if case == "type" else "unsigned int",
        None if case == "unknown-offset" else 0,
        4,
        bit_size=2 if case == "width" else 3,
    )
    layout = StructLayout("Bits", byte_size=1, fields=[member])
    meta = DwarfMetadata(structs={"Bits": layout})
    if case == "conflict":
        meta.struct_odr_conflicts["Bits"] = [layout]
    records = [rec, rec] if case == "same-name" else [rec]
    assert all(item is rec for item in compiled_packed_bitfields(records, meta))


def test_corrected_bitfield_layout_reaches_enclosing_record_only_by_value():
    from abicheck.extract.dwarf_layout_backfill import compiled_packed_bitfields
    from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout

    inner = RecordType(
        "Inner",
        "struct",
        size_bits=32,
        fields=[
            TypeField(
                "a", "unsigned int", offset_bits=0, is_bitfield=True, bitfield_bits=3
            )
        ],
    )

    def container(name, target):
        return RecordType(
            name,
            "struct",
            size_bits=40,
            fields=[
                TypeField("value", target, offset_bits=0),
                TypeField("tail", "char", offset_bits=32),
            ],
        )

    outer = container("Outer", "Inner")
    pointer = container("Pointer", "Inner*")
    layouts = {
        "Inner": StructLayout(
            "Inner",
            byte_size=1,
            fields=[FieldInfo("a", "unsigned int", 0, 1, bit_size=3)],
        )
    }
    for record in (outer, pointer):
        layouts[record.name] = StructLayout(
            record.name,
            byte_size=2,
            fields=[
                FieldInfo("value", record.fields[0].type, 0, 1),
                FieldInfo("tail", "char", 1, 1),
            ],
        )
    result = compiled_packed_bitfields(
        [pointer, outer, inner], DwarfMetadata(structs=layouts)
    )
    assert result[0] is pointer
    assert result[1].size_bits == 16 and result[1].fields[1].offset_bits == 8
    assert result[2].size_bits == 8


@pytest.mark.parametrize(
    ("header_backend", "compiler", "switches", "wants_binary_layout"),
    [
        # CastXML lays out as Clang: only a packed GCC build differs, and GCC
        # records the switch.
        ("castxml", "GCC", "-fpack-struct=1", True),
        ("castxml", "GCC", "-O2", False),
        ("castxml", "clang", "", False),
        # The GCC plugin lays out as GCC: a Clang build may differ, and says
        # nothing about its switches unless asked to record them.
        ("gcc-experimental", "clang", "", True),
        ("gcc-experimental", "clang", "-fpack-struct=1", True),
        ("gcc-experimental", "clang", "-O2", False),
        ("gcc-experimental", "GCC", "-fpack-struct=1", False),
        # Clang headers on a Clang build, and an unread toolchain.
        ("clang", "clang", "-fpack-struct=1", False),
        ("castxml", "", "", False),
        (None, "GCC", "-fpack-struct=1", False),
    ],
)
def test_packed_layout_follows_the_binary_when_its_compiler_family_differs(
    header_backend, compiler, switches, wants_binary_layout
):
    from types import SimpleNamespace

    from abicheck.extract.dwarf_layout_backfill import reconcile_packed_c_layout
    from abicheck.model.dwarf_facts import (
        AdvancedDwarfMetadata,
        DwarfMetadata,
        FieldInfo,
        StructLayout,
        ToolchainInfo,
    )

    record = RecordType(
        "Bits",
        "struct",
        size_bits=32,
        fields=[
            TypeField(
                "a", "unsigned int", offset_bits=0, is_bitfield=True, bitfield_bits=3
            )
        ],
    )
    layout = StructLayout(
        "Bits", byte_size=1, fields=[FieldInfo("a", "unsigned int", 0, 1, bit_size=3)]
    )
    advanced = AdvancedDwarfMetadata(
        toolchain=ToolchainInfo(
            producer_string=f"{compiler} 18 {switches}".strip(),
            compiler=compiler,
            abi_flags={f for f in (switches,) if f == "-fpack-struct=1"},
        )
    )
    records, _ = reconcile_packed_c_layout(
        SimpleNamespace(
            ast_producer=header_backend,
            frontend_context_kind=None,
            semantic_ir=None,
            types=(record,),
        ),
        [record],
        DwarfMetadata(structs={"Bits": layout}),
        advanced,
        lang="c",
        debug_format="dwarf",
    )
    assert records[0].size_bits == (8 if wants_binary_layout else 32)
