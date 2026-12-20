# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""``_vtable_transition_is_evidenced`` — what may suppress a vtable finding.

``RecordType.vtable`` cannot express "not captured", so an empty↔non-empty
difference is ambiguous between a real polymorphism change and one side's
debug info going missing. The guard suppresses only when it can positively
show layout held still; every "cannot tell" keeps the finding.

Tested here rather than through the FP-rate corpus on purpose: the corpus
measures *verdicts*, and ``diff_layout._check_vptr_introduced`` independently
reports the same transition, so a verdict-level case cannot tell whether this
guard did its own job or was carried by its neighbour.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from abicheck.checker import compare
from abicheck.compare.declined_comparisons import declined_scope
from abicheck.diff_types_vtable import (
    _owned_virtual_signatures,
    _vtable_transition_is_evidenced,
)
from abicheck.model import (
    AbiSnapshot,
    Fact,
    FactStatus,
    Function,
    RecordType,
    ScopeOrigin,
    Visibility,
)

NAME = "Abstract"


_UNSET = object()


def _cls(
    vtable: list[str],
    *,
    size_bits: int | None = 64,
    vptr_offset_bits: object = _UNSET,
    virtual_bases: list[str] | None = None,
) -> RecordType:
    """A record shaped the way a real dump produces one.

    ``vptr_offset_bits`` defaults to a producer's own derivation rather
    than to ``None``: ``dumper_castxml`` still assigns it as
    ``0 if vtable else None`` (``dwarf_snapshot`` no longer does, since G31
    Phase C -- see ``TestVptrIsNotEvidence``'s own docstring). Leaving it
    ``None`` on both sides built a record no backend can emit, and that is
    precisely how a guard that had become inert on every real snapshot
    still passed its own tests.
    """
    return RecordType(
        name=NAME,
        kind="class",
        size_bits=size_bits,
        vtable=vtable,
        vptr_offset_bits=(0 if vtable else None)
        if vptr_offset_bits is _UNSET
        else vptr_offset_bits,  # type: ignore[arg-type]
        virtual_bases=list(virtual_bases or []),
    )


def _virtual() -> dict[str, Function]:
    fn = Function(
        name=f"{NAME}::f",
        mangled=f"_ZN8{NAME}1fEv",
        return_type="void",
        visibility=Visibility.PUBLIC,
        is_virtual=True,
    )
    return {fn.mangled: fn}


class TestVptrIsNotEvidence:
    """``vptr_offset_bits`` must never gate this guard — it is circular.

    ``dumper_castxml.py`` assigns it ``0 if vtable else None``, so on a real
    CastXML snapshot the descriptor's None↔set transition *is* the vtable
    transition being guarded, not a second witness of it. A revision that
    read it here was true by construction for every input reaching that
    branch, which made the whole guard inert and let the capture-gap false
    positive back through (Codex review).

    ``dwarf_snapshot.py`` is deliberately NOT pinned here (it was, until G31
    Phase C): it no longer derives ``vptr_offset_bits`` purely from the
    vtable list -- it now reads a real ``_vptr.<Class>``/base-chain offset
    from DWARF in the common case, only falling back to the same
    ``0 if vtable`` heuristic for the residual set DWARF can't resolve. This
    guard still doesn't consult the field on that backend either (see
    ``diff_types._vtable_transition_is_evidenced``'s own updated comment) --
    declining to use an available signal is always safe, so nothing here
    needed to change behaviorally. But the field is no longer *provably*
    circular on DWARF the way it still is on castxml, so pinning it to the
    same premise would be testing something no longer true. Whether it's
    now trustworthy enough to become a genuine independent witness for the
    DWARF-derived case is its own careful design + FP-verification effort
    (see this guard's own docstring caution against "a cleverer reading of
    the fields already here"), not something this pin test should assume
    either way.
    """

    def test_the_producer_derivation_this_rests_on(self) -> None:
        """Pin the premise, not just the conclusion.

        The argument above is only sound while castxml derives the field
        from the vtable list. If it ever computes a real vptr too, this
        fails and the reasoning must be revisited before the field is
        trusted as evidence again.

        The derivation itself moved from ``abicheck.extract.headers.castxml.dumper`` to
        ``abicheck.extract.headers.castxml.records`` (ADR-061 Phase 5's
        record-entity split) — ``dumper_castxml.py`` now only delegates to
        it, so the source text this test pins must be read from its real
        home rather than the thin wrapper.
        """
        import importlib
        from pathlib import Path

        src = Path(
            importlib.import_module("abicheck.extract.headers.castxml.records").__file__
            or ""
        ).read_text(encoding="utf-8")
        assert "vptr_offset_bits = 0 if vtable else None" in src, (
            "abicheck.extract.headers.castxml.records no longer derives "
            "vptr_offset_bits from the vtable list"
        )

    def test_capture_gap_is_suppressed_on_producer_shaped_records(self) -> None:
        """The regression: identical layout, no owned virtuals either side,
        one side's vtable simply absent — with the vptr set the way a real
        dump sets it."""
        assert not _vtable_transition_is_evidenced(
            NAME, _cls([]), _cls([f"{NAME}::f()"]), {}, {}
        )

    def test_the_reverse_direction_too(self) -> None:
        assert not _vtable_transition_is_evidenced(
            NAME, _cls([f"{NAME}::f()"]), _cls([]), {}, {}
        )

    @pytest.mark.parametrize(
        "old_vptr,new_vptr", [(None, 0), (0, None), (0, 0), (None, None)]
    )
    def test_no_descriptor_pairing_changes_the_answer(
        self, old_vptr: int | None, new_vptr: int | None
    ) -> None:
        """Including the pairing an ``ABICHECK_CLANG_LAYOUT_TOOL`` backfill
        could produce: the field is simply not read."""
        assert not _vtable_transition_is_evidenced(
            NAME,
            _cls([], vptr_offset_bits=old_vptr),
            _cls([f"{NAME}::f()"], vptr_offset_bits=new_vptr),
            {},
            {},
        )


class TestTheAcceptedFalseNegativeDoesNotHideTheBreak:
    """The guard's docstring leans on a *neighbouring* detector, so pin it.

    Suppressing ``TYPE_VTABLE_CHANGED`` for an over-aligned class gaining its
    first pure virtual is only acceptable because ``diff_layout``'s
    independent ``_check_vptr_introduced`` reports the same transition and
    the verdict stays BREAKING. If that ever stops holding, this guard is
    hiding a real ABI break and must be revisited — a unit test on the
    predicate alone cannot see that.
    """

    @staticmethod
    def _snap(vtable: list[str]) -> object:
        from abicheck.model import AbiSnapshot

        return AbiSnapshot(
            library="libx.so",
            version="1",
            types=[
                RecordType(
                    name="A",
                    kind="class",
                    size_bits=64,  # alignas absorbs the new vptr
                    vtable=list(vtable),
                    vptr_offset_bits=0 if vtable else None,
                )
            ],
        )

    def test_the_verdict_is_still_breaking(self) -> None:
        from abicheck.checker import Verdict, compare

        result = compare(self._snap([]), self._snap(["A::f()"]))
        kinds = {c.kind.value for c in result.changes}
        assert "type_vtable_changed" not in kinds, "the guard should suppress its own"
        assert "vptr_introduced" in kinds, "the break must still be reported"
        assert result.verdict is Verdict.BREAKING


class TestPreExistingSignalsStillHold:
    def test_both_sides_captured_means_a_real_reorder(self) -> None:
        assert _vtable_transition_is_evidenced(
            NAME, _cls(["a()"]), _cls(["b()"]), {}, {}
        )

    def test_the_classs_own_virtual_functions_are_evidence(self) -> None:
        assert _vtable_transition_is_evidenced(
            NAME, _cls([]), _cls([f"{NAME}::f()"]), {}, _virtual()
        )

    def test_a_size_change_is_evidence(self) -> None:
        assert _vtable_transition_is_evidenced(
            NAME, _cls([], size_bits=64), _cls([f"{NAME}::f()"], size_bits=128), {}, {}
        )

    @pytest.mark.parametrize("side", ["old", "new"])
    def test_an_unknown_size_keeps_the_finding(self, side: str) -> None:
        """Corroborates nothing, but refutes nothing either — the suppression
        needs positive evidence that layout held still."""
        old = _cls([], size_bits=None if side == "old" else 64)
        new = _cls([f"{NAME}::f()"], size_bits=None if side == "new" else 64)
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})

    def test_a_virtual_base_change_is_evidence(self) -> None:
        assert _vtable_transition_is_evidenced(
            NAME, _cls([]), _cls([f"{NAME}::f()"], virtual_bases=["B"]), {}, {}
        )

    def test_capture_asymmetry_alone_is_still_suppressed(self) -> None:
        """The false positive the guard was built for: identical layout, no
        owned virtuals on either side, one side's vtable list simply absent."""
        assert not _vtable_transition_is_evidenced(
            NAME, _cls([]), _cls([f"{NAME}::f()"]), {}, {}
        )


class TestExplicitFactStatusWouldNotSafelyGateThisGuard:
    """ADR-063 Track 4, 5B final closure: an early decline keyed off
    ``vtable_fact.status`` (``NOT_COLLECTED``/``FAILED``) was investigated,
    landed, and then reverted for this guard — a three-round account, not a
    two-round one. Full history: ``diff_types_vtable.py``'s own module
    docstring ("Track 4, 5B final closure" section), the canonical writeup.

    Round 1 declined this on the (too-narrow) theory that no real producer
    sets a non-present ``vtable_fact`` at all. Round 2 landed a decline
    anyway once Codex review found a real one — ``pdb_model.py``'s PDB
    extractor, unconditionally ``NOT_COLLECTED`` on every record — and
    confirmed DWARF/header-AST backends never produce that status. Round 3
    reverted round 2: the same status is *also* what a hand-constructed
    ``RecordType`` gets from simply omitting the ``vtable=`` field (a
    public, positional constructor argument), which is exactly how a
    non-polymorphic class is spelled throughout this codebase's own test
    fixtures and any external typed-API caller — the decline could not
    tell that apart from PDB's own structural non-evidence, and silently
    regressed a previously-passing scenario
    (``TestOmittedVtableStillDetectsARealAddition`` below is the pin for
    that regression). This guard's heuristic is therefore unchanged from
    before this closure: it still treats ``NOT_COLLECTED``/``FAILED``
    identically to a confirmed-empty ``PRESENT([])`` read via
    ``resolved_fact_value``'s default collapse, and still lets both
    fallback evidence streams run regardless of ``vtable_fact``'s own
    status — these tests pin that (reverted-to) contract, not a proposal.
    """

    _BAD_FACTS = [Fact.not_collected(), Fact.failed("simulated producer error")]
    _BAD_FACT_IDS = ["not_collected", "failed"]

    @pytest.mark.parametrize("bad_fact", _BAD_FACTS, ids=_BAD_FACT_IDS)
    @pytest.mark.parametrize("bad_side", ["old", "new"])
    def test_own_functions_fallback_still_fires(
        self, bad_side: str, bad_fact: Fact[list[str]]
    ) -> None:
        """The exact mixed shape a real capture gap (or a PDB-vs-other-
        backend comparison) produces: one side genuinely populated, the
        other carrying an explicit ``NOT_COLLECTED``/``FAILED`` status
        rather than a confirmed-empty ``PRESENT([])``. The class's own
        retained virtual-function stream must still settle it regardless
        of which side carries the bad status -- declining here would
        reintroduce the round-3 regression, just for a real capture-gap
        shape instead of an omitted-field one."""
        populated = RecordType(
            name=NAME, kind="class", size_bits=64, vtable=[f"{NAME}::f()"]
        )
        uncollected = RecordType(
            name=NAME, kind="class", size_bits=64, vtable_fact=bad_fact
        )
        assert uncollected.vtable_fact is not None
        assert uncollected.vtable_fact.status is bad_fact.status
        old, old_funcs = (
            (uncollected, {}) if bad_side == "old" else (populated, _virtual())
        )
        new, new_funcs = (
            (populated, _virtual()) if bad_side == "old" else (uncollected, {})
        )
        assert _vtable_transition_is_evidenced(NAME, old, new, old_funcs, new_funcs)

    @pytest.mark.parametrize("bad_fact", _BAD_FACTS, ids=_BAD_FACT_IDS)
    @pytest.mark.parametrize("bad_side", ["old", "new"])
    def test_size_delta_fallback_still_fires(
        self, bad_side: str, bad_fact: Fact[list[str]]
    ) -> None:
        """Same mixed populated/uncollected shape as above, but with no
        owned-function evidence on either side, so only the ``size_bits``
        delta can settle it -- and must, regardless of which side's
        ``vtable_fact`` carries the bad status. This is the exact shape
        PR #1057's own round-2 review found reachable via PDB -- but real
        PDB records no longer carry ``NOT_COLLECTED``/``FAILED`` for this
        field (T9 closure: ``pdb_model.py`` now constructs an explicit
        ``Fact.unsupported(...)``, see
        ``TestUnsupportedProducerClosesThePdbFabrication`` below), so this
        parametrization now pins a hypothetical producer/hand-built shape
        rather than the real PDB one -- deliberately still unguarded here,
        since narrowing ``NOT_COLLECTED``/``FAILED`` themselves is exactly
        what round 2 tried and round 3 reverted."""
        populated = RecordType(
            name=NAME, kind="class", size_bits=64, vtable=[f"{NAME}::f()"]
        )
        uncollected = RecordType(
            name=NAME, kind="class", size_bits=128, vtable_fact=bad_fact
        )
        old = uncollected if bad_side == "old" else populated
        new = populated if bad_side == "old" else uncollected
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})

    def test_the_both_sides_populated_branch_is_already_unreachable_when_uncollected(
        self,
    ) -> None:
        """The one branch a direct status check *could* have replaced is
        already unreachable via ``resolved_fact_value``'s existing collapse
        -- confirming the status read really would be redundant there, not
        just declined for style. A populated old side plus an uncollected
        new side falls through to the fallback streams exactly as a
        confirmed-empty new side would, and (with no other evidence
        differing) is correctly suppressed either way."""
        old = RecordType(
            name=NAME,
            kind="class",
            size_bits=64,
            vtable=["A::f()"],
        )
        new = RecordType(
            name=NAME,
            kind="class",
            size_bits=64,
            vtable_fact=Fact.not_collected(),
        )
        assert not _vtable_transition_is_evidenced(NAME, old, new, {}, {})


class TestOmittedVtableStillDetectsARealAddition:
    """ADR-063 Track 4, 5B final closure, round 3's own regression pin.

    An omitted ``vtable=`` at construction (not just a confirmed-empty
    ``vtable=[]``) is how a large fraction of this codebase's own test
    fixtures -- and any external typed-API caller of the public
    ``RecordType`` constructor -- spell "this class has no vtable" for an
    ordinary non-polymorphic class. It resolves to
    ``Fact.not_collected()`` via ``bridge_legacy_and_fact``'s omission
    branch, identically to PDB's own real, structural non-evidence -- the
    round-2 "either side not is_present" decline could not tell the two
    apart, and silently swallowed this exact scenario
    (``tests/test_abicc_scenario_parity.py::
    TestLeafClassVirtualMethodAdditions::test_virtual_added_to_leaf_class``,
    caught only by running the full suite, not by review). Pinned directly
    here too, at the guard level, so a future attempt at this same
    narrowing trips over it immediately rather than rediscovering it via a
    full-suite run.
    """

    def test_first_virtual_added_to_a_class_with_omitted_old_vtable(self) -> None:
        old = RecordType(name=NAME, kind="class", size_bits=32)
        assert old.vtable_fact is not None
        assert old.vtable_fact.status is FactStatus.NOT_COLLECTED
        new = RecordType(name=NAME, kind="class", size_bits=96, vtable=[f"{NAME}::f()"])
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, _virtual()), (
            "the class's own retained virtual function must still evidence this"
        )

    def test_does_not_affect_a_fully_present_pair(self) -> None:
        """Sanity check: an ordinary, fully-``PRESENT`` pair with a real
        size-delta signal is unaffected by any of the above, matching
        ``TestPreExistingSignalsStillHold.test_a_size_change_is_evidence``."""
        old = RecordType(name=NAME, kind="class", size_bits=64, vtable=[])
        new = RecordType(
            name=NAME, kind="class", size_bits=128, vtable=[f"{NAME}::f()"]
        )
        assert old.vtable_fact is not None
        assert new.vtable_fact is not None
        assert old.vtable_fact.status is new.vtable_fact.status is FactStatus.PRESENT
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})


class TestUnsupportedProducerClosesThePdbFabrication:
    """T9 closure (duplication-and-convergence-assessment.md Phase 6 item
    4): the real, reachable PDB fabrication ``TestExplicitFactStatusWould
    NotSafelyGateThisGuard``'s own docstring names is closed here, via
    ``FactStatus.UNSUPPORTED`` specifically -- never via ``NOT_COLLECTED``/
    ``FAILED``, which stay exactly as unguarded as
    ``TestOmittedVtableStillDetectsARealAddition`` above pins. This is the
    one status a hand-constructed/typed-API ``RecordType`` omitting
    ``vtable=`` never resolves to (only an explicit ``Fact.unsupported()``
    construction does — see ``model/fact.py``'s own "producer" docstring),
    so gating on it cannot reopen the round-3 regression.
    """

    def test_size_delta_from_an_unsupported_side_no_longer_fabricates_a_finding(
        self,
    ) -> None:
        """The exact PR #1057 round-2 shape, but with the real PDB
        producer's own real status (``UNSUPPORTED``, not ``NOT_COLLECTED``)
        -- an unrelated size delta on a PDB-derived side must no longer
        evidence a vtable transition."""
        populated = RecordType(
            name=NAME, kind="class", size_bits=64, vtable=[f"{NAME}::f()"]
        )
        pdb_side = RecordType(
            name=NAME,
            kind="class",
            size_bits=128,
            vtable_fact=Fact.unsupported(producer="pdb"),
        )
        assert not _vtable_transition_is_evidenced(NAME, pdb_side, populated, {}, {})
        assert not _vtable_transition_is_evidenced(NAME, populated, pdb_side, {}, {})

    def test_owned_virtual_signature_fallback_from_an_unsupported_side_also_declines(
        self,
    ) -> None:
        """The second fabrication path the module docstring names: a
        PE/PDB-derived side's own ``Function.is_virtual`` defaults to
        ``False`` for every function (never observed, not confirmed
        non-virtual), which would otherwise make the owned-virtual-
        signature streams disagree. Declining via the same
        ``UNSUPPORTED`` gate closes this path too, with no separate fix to
        ``Function.is_virtual`` needed."""
        populated = RecordType(
            name=NAME, kind="class", size_bits=64, vtable=[f"{NAME}::f()"]
        )
        pdb_side = RecordType(
            name=NAME,
            kind="class",
            size_bits=64,
            vtable_fact=Fact.unsupported(producer="pdb"),
        )
        assert not _vtable_transition_is_evidenced(
            NAME, pdb_side, populated, {}, _virtual()
        )

    def test_pdb_model_actually_produces_the_unsupported_status(self) -> None:
        """End-to-end pin at the real producer boundary, not just at the
        guard: ``pdb_model._record_from_layout`` -- not a hand-built
        ``Fact.unsupported()`` -- is what must emit this status, or the
        two tests above are exercising a shape PDB never actually
        produces."""
        from abicheck.pdb_model import _record_from_layout

        class _Layout:
            byte_size = 8
            is_union = False
            alignment = 8
            fields: list[object] = []
            decl_file = None

        rec = _record_from_layout(NAME, _Layout(), frozenset())
        assert rec.vtable_fact is not None
        assert rec.vtable_fact.status is FactStatus.UNSUPPORTED
        assert rec.vtable_fact.producer == "pdb"
        assert rec.vptr_offset_bits_fact is not None
        assert rec.vptr_offset_bits_fact.status is FactStatus.UNSUPPORTED
        assert rec.vptr_offset_bits_fact.producer == "pdb"

    def test_not_collected_side_by_side_with_unsupported_are_not_conflated(
        self,
    ) -> None:
        """Sanity check on the distinguishing property itself: an omitted
        ``vtable=`` (``NOT_COLLECTED``) and an explicit
        ``Fact.unsupported()`` are different statuses, so a reader
        checking specifically for ``UNSUPPORTED`` cannot mistake one for
        the other."""
        omitted = RecordType(name=NAME, kind="class", size_bits=32)
        unsupported = RecordType(
            name=NAME,
            kind="class",
            size_bits=32,
            vtable_fact=Fact.unsupported(producer="pdb"),
        )
        assert omitted.vtable_fact is not None
        assert unsupported.vtable_fact is not None
        assert omitted.vtable_fact.status is FactStatus.NOT_COLLECTED
        assert unsupported.vtable_fact.status is FactStatus.UNSUPPORTED
        assert omitted.vtable_fact.status != unsupported.vtable_fact.status


def _partial_record(
    *,
    vtable: list[str],
    bases: list[str] | None = None,
    virtual_bases: list[str] | None = None,
    size_bits: int | None = 64,
    partial_field: str | None = None,
) -> RecordType:
    """A record shaped like the sibling fixtures above, with one of the
    three T9-gated sibling fields (``vtable``/``bases``/``virtual_bases``)
    optionally overridden to ``Fact.partial(..., producer="dwarf")`` --
    exactly the shape ``dwarf_snapshot._finalize_vtable_evidence_
    completeness`` produces for a cross-translation-unit disagreement.
    """
    values = {
        "vtable": vtable,
        "bases": bases or [],
        "virtual_bases": virtual_bases or [],
    }
    kwargs: dict[str, object] = {
        "name": NAME,
        "kind": "class",
        "size_bits": size_bits,
        "vtable": values["vtable"],
        "bases": values["bases"],
        "virtual_bases": values["virtual_bases"],
    }
    if partial_field is not None:
        kwargs[f"{partial_field}_fact"] = Fact.partial(
            values[partial_field], producer="dwarf"
        )
    return RecordType(**kwargs)  # type: ignore[arg-type]


class TestPartialProducerClosesTheDwarfPerTuGap:
    """T9 second/third slice: the DWARF-specific sibling of
    ``TestUnsupportedProducerClosesThePdbFabrication`` above. Where PDB's
    ``UNSUPPORTED`` is a producer-wide incapability claim, DWARF's own
    per-translation-unit completeness gap
    (``extract.dwarf_vtable_completeness.
    finalize_vtable_evidence_completeness``) is per-record, per-*field*
    (T9 third slice, Codex review finding on this PR) and expressed as
    ``FactStatus.PARTIAL`` on whichever of ``vtable_fact``/``bases_fact``/
    ``virtual_bases_fact`` an ODR-duplicate DIE actually disagreed on --
    only that field, not a blanket per-record decision. This is a
    bug-CLASS test (AGENTS.md): it exhaustively covers every (field, side)
    combination across several independently shaped record pairs -- not
    just the one reported shape -- so a fix that only closed one of this
    guard's several internal branches (the both-nonempty reorder branch,
    the size-delta branch, the virtual_bases fallback branch) would still
    be caught here, and so would a fix that over-declines (gates a branch
    that field doesn't actually feed).
    """

    _SHAPES = [
        # (old_vtable, new_vtable, old_bases, new_bases, old_vbases,
        #  new_vbases, old_size, new_size) -- each one alone would
        #  otherwise evidence a transition through a DIFFERENT branch of
        #  vtable_transition_is_evidenced when no field is PARTIAL.
        pytest.param(
            [f"{NAME}::f()"],
            [f"{NAME}::g()"],
            [],
            [],
            [],
            [],
            64,
            64,
            id="both-nonempty-reorder",
        ),
        pytest.param(
            [],
            [f"{NAME}::f()"],
            [],
            [],
            [],
            [],
            64,
            128,
            id="empty-to-nonempty-with-size-delta",
        ),
        pytest.param(
            [],
            [],
            [],
            [],
            [],
            ["V"],
            64,
            64,
            id="virtual-bases-fallback",
        ),
    ]

    def _build(
        self,
        *,
        side: str,
        field: str | None,
        old_vtable: list[str],
        new_vtable: list[str],
        old_bases: list[str],
        new_bases: list[str],
        old_vbases: list[str],
        new_vbases: list[str],
        old_size: int,
        new_size: int,
    ) -> tuple[RecordType, RecordType]:
        plain_field = field.removesuffix("_fact") if field is not None else None
        old = _partial_record(
            vtable=old_vtable,
            bases=old_bases,
            virtual_bases=old_vbases,
            size_bits=old_size,
            partial_field=plain_field if side == "old" else None,
        )
        new = _partial_record(
            vtable=new_vtable,
            bases=new_bases,
            virtual_bases=new_vbases,
            size_bits=new_size,
            partial_field=plain_field if side == "new" else None,
        )
        return old, new

    @pytest.mark.parametrize(
        "old_vtable,new_vtable,old_bases,new_bases,old_vbases,new_vbases,"
        "old_size,new_size",
        _SHAPES,
    )
    @pytest.mark.parametrize("side", ["old", "new"])
    def test_vtable_partial_declines_regardless_of_side_or_shape(
        self,
        side: str,
        old_vtable: list[str],
        new_vtable: list[str],
        old_bases: list[str],
        new_bases: list[str],
        old_vbases: list[str],
        new_vbases: list[str],
        old_size: int,
        new_size: int,
    ) -> None:
        """``vtable_fact`` is the one field whose own ``PARTIAL`` still
        declines the whole guard, for every shape -- it is the field the
        top-level check gates on directly."""
        old, new = self._build(
            side=side,
            field="vtable_fact",
            old_vtable=old_vtable,
            new_vtable=new_vtable,
            old_bases=old_bases,
            new_bases=new_bases,
            old_vbases=old_vbases,
            new_vbases=new_vbases,
            old_size=old_size,
            new_size=new_size,
        )
        # Sanity: without the PARTIAL override, at least one of these
        # shapes would have to evidence a transition, or this parametrized
        # case is not actually exercising the guard's "would otherwise say
        # True" premise its own id names.
        assert not _vtable_transition_is_evidenced(NAME, old, new, {}, {})

    @pytest.mark.parametrize(
        "old_vtable,new_vtable,old_bases,new_bases,old_vbases,new_vbases,"
        "old_size,new_size",
        _SHAPES,
    )
    @pytest.mark.parametrize("side", ["old", "new"])
    def test_bases_partial_never_declines_since_this_guard_never_reads_bases(
        self,
        side: str,
        old_vtable: list[str],
        new_vtable: list[str],
        old_bases: list[str],
        new_bases: list[str],
        old_vbases: list[str],
        new_vbases: list[str],
        old_size: int,
        new_size: int,
    ) -> None:
        """Codex review finding on this PR: ``bases_fact`` (unlike
        ``vtable_fact``/``virtual_bases_fact``) is never read by this
        function at all -- only ``diff_cxx_rules._transitive_bases`` reads
        it, elsewhere. A duplicate that disagreed only on ``bases`` must
        never suppress a genuinely evidenced vtable transition here, for
        any of the three shapes."""
        old, new = self._build(
            side=side,
            field="bases_fact",
            old_vtable=old_vtable,
            new_vtable=new_vtable,
            old_bases=old_bases,
            new_bases=new_bases,
            old_vbases=old_vbases,
            new_vbases=new_vbases,
            old_size=old_size,
            new_size=new_size,
        )
        # Every shape in _SHAPES is evidenced on its own (see the module
        # docstring's own ids); a bases_fact-only PARTIAL must never
        # change that.
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})

    @pytest.mark.parametrize("side", ["old", "new"])
    def test_virtual_bases_partial_declines_only_its_own_fallback_branch(
        self, side: str
    ) -> None:
        """``virtual_bases_fact`` is read only by the final size/virtual-
        bases fallback branch -- its own ``PARTIAL`` must decline that one
        branch (the ``virtual-bases-fallback`` shape) but must NOT decline
        a transition already evidenced by an earlier branch (the
        both-nonempty-reorder and empty-to-nonempty-with-size-delta
        shapes, which return before this function ever reads
        ``virtual_bases_fact``) -- the mirror image of the bases_fact test
        above, and the Codex review finding's own reported scenario."""
        declined_shape = self._build(
            side=side,
            field="virtual_bases_fact",
            old_vtable=[],
            new_vtable=[],
            old_bases=[],
            new_bases=[],
            old_vbases=[],
            new_vbases=["V"],
            old_size=64,
            new_size=64,
        )
        assert not _vtable_transition_is_evidenced(NAME, *declined_shape, {}, {})

        unaffected_shapes = [
            self._build(
                side=side,
                field="virtual_bases_fact",
                old_vtable=[f"{NAME}::f()"],
                new_vtable=[f"{NAME}::g()"],
                old_bases=[],
                new_bases=[],
                old_vbases=[],
                new_vbases=[],
                old_size=64,
                new_size=64,
            ),
            self._build(
                side=side,
                field="virtual_bases_fact",
                old_vtable=[],
                new_vtable=[f"{NAME}::f()"],
                old_bases=[],
                new_bases=[],
                old_vbases=[],
                new_vbases=[],
                old_size=64,
                new_size=128,
            ),
        ]
        for old, new in unaffected_shapes:
            assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})

    def test_owned_virtual_signature_fallback_from_a_partial_side_also_declines(
        self,
    ) -> None:
        """Mirrors ``TestUnsupportedProducerClosesThePdbFabrication``'s own
        second fabrication path: a genuinely new virtual method (present in
        ``new_funcs``, absent from ``old_funcs``) would otherwise always
        evidence the transition through the owned-virtual-signature branch
        -- ``PARTIAL`` on either side's ``vtable_fact`` must decline even
        this branch, the one the module docstring calls "always evidenced
        when reliable"."""
        populated = _partial_record(vtable=[f"{NAME}::f()"])
        partial_side = _partial_record(vtable=[], partial_field="vtable")
        assert not _vtable_transition_is_evidenced(
            NAME, partial_side, populated, {}, _virtual()
        )

    def test_not_collected_side_by_side_with_partial_are_not_conflated(self) -> None:
        """Sanity check on the distinguishing property itself, mirroring
        the ``UNSUPPORTED``/``NOT_COLLECTED`` pin above: an omitted
        ``vtable=`` (``NOT_COLLECTED``) and an explicit ``Fact.partial()``
        are different statuses -- ``NOT_COLLECTED`` must stay exactly as
        unguarded as ``TestOmittedVtableStillDetectsARealAddition`` pins,
        or this closure would silently widen into the round-3 regression's
        shape under a different status name."""
        omitted = RecordType(name=NAME, kind="class", size_bits=32)
        partial = _partial_record(vtable=[], size_bits=32, partial_field="vtable")
        assert omitted.vtable_fact is not None
        assert partial.vtable_fact is not None
        assert omitted.vtable_fact.status is FactStatus.NOT_COLLECTED
        assert partial.vtable_fact.status is FactStatus.PARTIAL
        assert omitted.vtable_fact.status != partial.vtable_fact.status

    def test_vptr_offset_bits_fact_is_deliberately_not_gated(self) -> None:
        """``vptr_offset_bits_fact`` is NOT one of the three T9-gated
        fields -- this guard never consults it at all (see the module
        docstring's own "NOT consulted here" note), so a ``PARTIAL``
        *only* on that field must not decline a transition that is
        otherwise genuinely evidenced (both sides positively populated)."""
        old = RecordType(
            name=NAME,
            kind="class",
            size_bits=64,
            vtable=[f"{NAME}::f()"],
            vptr_offset_bits=0,
            vptr_offset_bits_fact=Fact.partial(0, producer="dwarf"),
        )
        new = RecordType(
            name=NAME,
            kind="class",
            size_bits=64,
            vtable=[f"{NAME}::g()"],
            vptr_offset_bits=0,
        )
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, {})


class TestOwnedVirtualSignaturesBackCompatWrapper:
    """``diff_types_vtable._owned_virtual_signatures`` is a thin back-compat
    wrapper over ``compare.vtable_evidence``'s own private helper of the
    same name (ADR-063 Track 2, 5B closure) -- kept purely so
    ``abicheck.diff_types._owned_virtual_signatures`` (a re-export by value)
    keeps resolving for any existing call site. Not called from within this
    module any more, so nothing else exercises it; pinned directly here."""

    def test_delegates_to_the_shared_implementation(self) -> None:
        assert _owned_virtual_signatures(NAME, _virtual()) == {f"_ZN8{NAME}1fEv"}

    def test_an_unrelated_owner_is_excluded(self) -> None:
        assert _owned_virtual_signatures("Unrelated", _virtual()) == set()


@pytest.mark.parametrize(
    ("name", "symbol"),
    [("operator int", "_ZNK8AbstractcviEv"), ("operator()", "_ZNK8AbstractclEv")],
)
def test_legacy_castxml_omission_needs_matching_virtual_declarations(
    name: str, symbol: str
) -> None:
    fn = Function(
        name=name,
        mangled=symbol,
        return_type="int",
        visibility=Visibility.PUBLIC,
        is_virtual=True,
        origin=ScopeOrigin.PUBLIC_HEADER,
    )
    funcs = {symbol: fn}
    legacy = _cls(["read", "write"])
    fresh = _cls(["read", symbol, "write"])
    for old, new in ((legacy, fresh), (fresh, legacy)):
        with declined_scope() as declines:
            assert not _vtable_transition_is_evidenced(NAME, old, new, funcs, funcs)
        assert [d.entity for d in declines] == [NAME]
        assert _vtable_transition_is_evidenced(NAME, old, new, {}, funcs)
        assert _vtable_transition_is_evidenced(NAME, old, new, funcs, {})
    for changed in (
        _cls(["write", symbol, "read"]),
        _cls([symbol, "read", "write"]),
        _cls(["read", "write", "write"]),
    ):
        assert _vtable_transition_is_evidenced(NAME, fresh, changed, funcs, funcs)
    assert _vtable_transition_is_evidenced(
        NAME, legacy, _cls(["write", symbol, "read"]), funcs, funcs
    )
    for other in (
        replace(fn, is_virtual=False),
        replace(fn, origin=ScopeOrigin.UNKNOWN),
    ):
        assert _vtable_transition_is_evidenced(
            NAME, legacy, fresh, {symbol: other}, funcs
        )
    assert _vtable_transition_is_evidenced(
        NAME,
        legacy,
        _cls(["read", symbol, "write"], virtual_bases=["Base"]),
        funcs,
        funcs,
    )
    ordinary = "_ZNK8Abstract15operator_helperEv"
    near_miss = {ordinary: replace(fn, mangled=ordinary, name="operator_helper")}
    assert _vtable_transition_is_evidenced(
        NAME, legacy, _cls(["read", ordinary, "write"]), near_miss, near_miss
    )
    other_symbol = "_ZNK8AbstractcvbEv"
    both = {
        **funcs,
        other_symbol: replace(fn, mangled=other_symbol, name="operator bool"),
    }
    assert _vtable_transition_is_evidenced(
        NAME, fresh, _cls(["read", symbol, other_symbol, "write"]), both, both
    )


@pytest.mark.parametrize(
    ("name", "symbol"),
    [("operator int", "_ZNK8AbstractcviEv"), ("operator()", "_ZNK8AbstractclEv")],
)
def test_castxml_operator_only_baseline_was_already_polymorphic(
    name: str, symbol: str
) -> None:
    """Legacy CastXML knew the operator even when its slot list was empty."""
    fn = Function(
        name=name,
        mangled=symbol,
        return_type="int",
        visibility=Visibility.PUBLIC,
        is_virtual=True,
        origin=ScopeOrigin.PUBLIC_HEADER,
    )

    def snap(slots: list[str], methods: list[Function]) -> AbiSnapshot:
        return AbiSnapshot(
            library="lib.so",
            version="1",
            from_headers=True,
            ast_producer="castxml",
            functions=methods,
            types=[
                _cls(slots),
                RecordType(name="Primary", kind="class", vtable=["read"]),
                RecordType(
                    name="Both",
                    kind="class",
                    bases=["Primary", NAME],
                    vtable=["read", *slots],
                ),
                RecordType(
                    name="Child",
                    kind="class",
                    bases=[NAME],
                    vtable=slots,
                    vptr_offset_bits=0 if slots else None,
                ),
            ],
        )

    current = snap([symbol], [fn])
    previous = snap([], [fn])
    for old, new in ((previous, current), (current, previous)):
        assert compare(old, new).changes == []
    for before in (
        [],
        [replace(fn, is_virtual=False)],
        [replace(fn, mangled=symbol.replace("8Abstract", "2ns8Abstract"))],
    ):
        changes = compare(snap([], before), current).changes
        assert any(
            c.symbol == NAME and c.kind.name == "VPTR_INTRODUCED" for c in changes
        )
        assert any(
            c.symbol == NAME and c.kind.name == "TYPE_VTABLE_CHANGED" for c in changes
        )
        if before and not before[0].is_virtual:
            # A previously non-virtual member becoming virtual is reported
            # on that member rather than each affected descendant.
            assert any(
                c.symbol == symbol and c.kind.name == "FUNC_VIRTUAL_ADDED"
                for c in changes
            )
        elif before:
            assert any(
                c.symbol == before[0].mangled and c.kind.name == "FUNC_REMOVED"
                for c in changes
            )
        else:
            assert any(
                c.symbol == "Both" and c.kind.name == "SECONDARY_VTABLE_GROUP_CHANGED"
                for c in changes
            )
