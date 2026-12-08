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

"""Property-based tests for the *detector* pipeline (`abicheck.checker.compare`).

This file has three layers, weakest-to-strongest:

1. **Structural metamorphic properties** (idempotence, determinism, emitted-kind
   partition) over Hypothesis-generated snapshots. Cheap; catch crashes,
   non-determinism, and mis-partitioned output.

2. **Controlled-mutation *oracle* properties** — the core of the file. Instead
   of diffing two independently-random snapshots (which share no symbols, so
   `compare` only ever sees whole-symbol add/remove and never exercises the
   *modification* detectors), we build a randomized but **shared** context, then
   apply one **known** edit to a target symbol/type. Because we know the edit we
   know the answer, so we assert:
     * the expected `ChangeKind` is emitted,
     * the verdict lands in the right severity class,
     * the untouched context produces **no** changes (a false-positive guard).
   This turns "the line ran" into "the line produced the right result" — the
   property mutation testing rewards.

3. **Grounding in real serialized snapshots** — the same metamorphic properties
   run against committed snapshot fixtures (`tests/fixtures/**`), so the
   invariants are checked on data shaped by the real dumper, not only synthetic
   models. (Real *binaries* are covered by
   ``test_detector_properties_integration.py``.)
"""

from __future__ import annotations

import glob
from pathlib import Path

import pytest
from _detector_mutations import (
    ASYMMETRIC,
    CTX_PREFIX,
    MUTATIONS,
    build_snapshot,
    context_identifiers,
)
from hypothesis import HealthCheck, assume, given, settings, strategies as st

from abicheck.checker import compare
from abicheck.checker_policy import (
    API_BREAK_KINDS,
    BREAKING_KINDS,
    COMPATIBLE_KINDS,
    RISK_KINDS,
    ChangeKind,
    Verdict,
)
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    EnumMember,
    EnumType,
    Function,
    Param,
    RecordType,
    TypeField,
    Variable,
    Visibility,
)
from abicheck.serialization import load_snapshot

pytestmark = pytest.mark.slow

_POLICY_SETS = (BREAKING_KINDS, API_BREAK_KINDS, COMPATIBLE_KINDS, RISK_KINDS)
_BREAKING_VERDICTS = {Verdict.API_BREAK, Verdict.BREAKING}
_NON_BREAKING_VERDICTS = {
    Verdict.NO_CHANGE,
    Verdict.COMPATIBLE,
    Verdict.COMPATIBLE_WITH_RISK,
}

_HSETTINGS = settings(
    max_examples=75,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


# ---------------------------------------------------------------------------
# ABI-shaped strategies (richer than a flat name/type pair)
# ---------------------------------------------------------------------------

_ident = st.text(
    min_size=1, max_size=8, alphabet=st.characters(whitelist_categories=("L", "N"))
)
_types = st.sampled_from(
    ["int", "void", "char*", "double", "long", "unsigned int", "float", "bool"]
)


@st.composite
def _function(draw: st.DrawFn) -> Function:
    name = draw(_ident)
    return Function(
        name=name,
        mangled=f"_Z{len(name)}{name}{draw(st.integers(0, 99))}",
        return_type=draw(_types),
        params=draw(st.lists(st.builds(Param, name=_ident, type=_types), max_size=3)),
        visibility=draw(st.sampled_from(list(Visibility))),
        is_virtual=draw(st.booleans()),
        is_noexcept=draw(st.booleans()),
    )


@st.composite
def _record(draw: st.DrawFn) -> RecordType:
    return RecordType(
        name=draw(_ident),
        kind=draw(st.sampled_from(["struct", "class", "union"])),
        size_bits=draw(st.sampled_from([0, 32, 64, 128, 256])),
        fields=draw(
            st.lists(st.builds(TypeField, name=_ident, type=_types), max_size=4)
        ),
        vtable=draw(st.lists(_ident, max_size=3)),
    )


@st.composite
def _enum(draw: st.DrawFn) -> EnumType:
    return EnumType(
        name=draw(_ident),
        members=draw(
            st.lists(
                st.builds(EnumMember, name=_ident, value=st.integers(-50, 50)),
                max_size=4,
            )
        ),
        underlying_type=draw(st.sampled_from(["int", "unsigned int", "long"])),
    )


@st.composite
def _snapshot(draw: st.DrawFn, version: str) -> AbiSnapshot:
    return AbiSnapshot(
        library="libprop.so.1",
        version=version,
        functions=draw(st.lists(_function(), max_size=5)),
        variables=draw(
            st.lists(
                st.builds(
                    Variable,
                    name=_ident,
                    mangled=_ident.map(lambda s: f"_ZV{s}"),
                    type=_types,
                    visibility=st.sampled_from(list(Visibility)),
                ),
                max_size=3,
            )
        ),
        types=draw(st.lists(_record(), max_size=3)),
        enums=draw(st.lists(_enum(), max_size=2)),
    )


_pairs = st.tuples(_snapshot(version="1.0"), _snapshot(version="2.0"))


# ---------------------------------------------------------------------------
# Layer 1 — structural metamorphic properties
# ---------------------------------------------------------------------------


@given(snap=_snapshot(version="1.0"))
@_HSETTINGS
def test_compare_is_idempotent(snap: AbiSnapshot) -> None:
    """Comparing a snapshot against itself is always a clean NO_CHANGE."""
    result = compare(snap, snap)
    assert result.verdict == Verdict.NO_CHANGE
    assert result.changes == []


@given(pair=_pairs)
@_HSETTINGS
def test_compare_is_deterministic(pair: tuple[AbiSnapshot, AbiSnapshot]) -> None:
    """compare() is a pure function of its inputs: same inputs, same changes."""
    old, new = pair
    first = compare(old, new)
    second = compare(old, new)
    assert [c.kind for c in first.changes] == [c.kind for c in second.changes]
    assert first.verdict == second.verdict


@given(pair=_pairs)
@_HSETTINGS
def test_emitted_kinds_are_partitioned(pair: tuple[AbiSnapshot, AbiSnapshot]) -> None:
    """Every kind the pipeline emits is in exactly one policy set."""
    old, new = pair
    for change in compare(old, new).changes:
        membership = sum(change.kind in s for s in _POLICY_SETS)
        assert membership == 1, (
            f"{change.kind.name} appears in {membership} policy sets (must be 1)"
        )


# ---------------------------------------------------------------------------
# Layer 1b — ambiguous-bare-name matching safety (PR #608 generalization)
# ---------------------------------------------------------------------------
#
# PR #608 fixed a class of false positive: two unrelated RecordTypes sharing a
# short/leaf declaration name (but distinct namespace-qualified identities)
# getting cross-matched across old/new snapshots, fabricating spurious
# findings (or missing real ones) for the wrong type. The bug's signature was
# always the same regardless of which detector hit it: whichever same-bare-
# name entity a naive `{t.name: t for t in types}` dict happened to keep
# (last-write-wins) determined the result, so the diff depended on *snapshot
# list insertion order* -- a property that must never hold for a correct
# comparison. This property generalizes the fix's regression coverage beyond
# the specific detectors patched by hand (diff_types.py, then diff_symbols.py
# once this same class of bug was found live there too): it doesn't know or
# care which detector fires, only that the result is order-independent.


@st.composite
def _ambiguous_bare_name_pair(draw: st.DrawFn) -> tuple[AbiSnapshot, AbiSnapshot]:
    """Two distinct namespace-qualified ``RecordType``s sharing one bare leaf
    name, each independently varied between old and new, plus a random
    shuffle of insertion order on both sides.
    """
    leaf = draw(_ident)
    ns_a, ns_b = "nsA", "nsB"

    def _field() -> st.SearchStrategy[TypeField]:
        # A field is sometimes an anonymous-union/struct member (drives
        # diff_symbols._diff_anon_fields) and its access level varies (drives
        # diff_symbols._diff_access_levels) -- both detectors independently
        # built their own bare-name old/new RecordType maps before this PR.
        return st.builds(
            TypeField,
            name=st.one_of(_ident, st.just("__anon0")),
            type=_types,
            access=st.sampled_from(list(AccessLevel)),
        )

    def _variant(qualified: str) -> RecordType:
        return RecordType(
            name=leaf,
            qualified_name=qualified,
            kind=draw(st.sampled_from(["struct", "class"])),
            size_bits=draw(st.sampled_from([32, 64, 128])),
            fields=draw(st.lists(_field(), max_size=3, unique_by=lambda f: f.name)),
        )

    old_a, new_a = _variant(f"{ns_a}::{leaf}"), _variant(f"{ns_a}::{leaf}")
    old_b, new_b = _variant(f"{ns_b}::{leaf}"), _variant(f"{ns_b}::{leaf}")

    old_types = [old_a, old_b]
    new_types = [new_a, new_b]
    if draw(st.booleans()):
        old_types.reverse()
    if draw(st.booleans()):
        new_types.reverse()

    return (
        AbiSnapshot(library="libtest.so.1", version="1.0", types=old_types),
        AbiSnapshot(library="libtest.so.1", version="2.0", types=new_types),
    )


def _change_fingerprint(result: object) -> frozenset[tuple[str, str]]:
    return frozenset((c.kind.value, c.description) for c in result.changes)  # type: ignore[attr-defined]


@given(pair=_ambiguous_bare_name_pair())
@_HSETTINGS
def test_same_leaf_name_matching_is_order_independent(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """Two distinct namespace-qualified types sharing a bare leaf name must
    diff identically no matter what order they appear in ``snap.declarations.types`` --
    correct old/new matching is keyed by identity, never by list position.
    A detector keying its matching map by bare name alone (the PR #608 bug
    class) makes the result insertion-order-dependent, since a naive
    last-write-wins dict silently picks whichever same-bare-name entity was
    inserted last; this property catches that regardless of *which*
    detector does it, without needing a scenario tailored to each one.
    """
    old, new = pair
    baseline = _change_fingerprint(compare(old, new))

    old_reordered = AbiSnapshot(
        library=old.library,
        version=old.version,
        types=list(reversed(old.declarations.types)),
    )
    new_reordered = AbiSnapshot(
        library=new.library,
        version=new.version,
        types=list(reversed(new.declarations.types)),
    )
    reordered = _change_fingerprint(compare(old_reordered, new_reordered))

    assert baseline == reordered


@st.composite
def _ambiguous_bare_name_enum_pair(draw: st.DrawFn) -> tuple[AbiSnapshot, AbiSnapshot]:
    """Same shape as :func:`_ambiguous_bare_name_pair` but for ``EnumType``
    (PR #608 follow-up: ``EnumType.qualified_name`` + ``diff_types.py``'s
    ``_diff_enums``/``_diff_enum_renames``/``_diff_enum_deprecated`` gained
    the identical ambiguity-safe matching ``RecordType`` detectors already
    had).
    """
    leaf = draw(_ident)
    ns_a, ns_b = "nsA", "nsB"

    def _member() -> st.SearchStrategy[EnumMember]:
        return st.builds(
            EnumMember, name=_ident, value=st.integers(min_value=0, max_value=10)
        )

    def _variant(qualified: str) -> EnumType:
        return EnumType(
            name=leaf,
            qualified_name=qualified,
            members=draw(st.lists(_member(), max_size=3, unique_by=lambda m: m.name)),
        )

    old_a, new_a = _variant(f"{ns_a}::{leaf}"), _variant(f"{ns_a}::{leaf}")
    old_b, new_b = _variant(f"{ns_b}::{leaf}"), _variant(f"{ns_b}::{leaf}")

    old_enums = [old_a, old_b]
    new_enums = [new_a, new_b]
    if draw(st.booleans()):
        old_enums.reverse()
    if draw(st.booleans()):
        new_enums.reverse()

    return (
        AbiSnapshot(library="libtest.so.1", version="1.0", enums=old_enums),
        AbiSnapshot(library="libtest.so.1", version="2.0", enums=new_enums),
    )


@given(pair=_ambiguous_bare_name_enum_pair())
@_HSETTINGS
def test_same_leaf_name_enum_matching_is_order_independent(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """Enum counterpart of ``test_same_leaf_name_matching_is_order_independent``."""
    old, new = pair
    baseline = _change_fingerprint(compare(old, new))

    old_reordered = AbiSnapshot(
        library=old.library,
        version=old.version,
        enums=list(reversed(old.declarations.enums)),
    )
    new_reordered = AbiSnapshot(
        library=new.library,
        version=new.version,
        enums=list(reversed(new.declarations.enums)),
    )
    reordered = _change_fingerprint(compare(old_reordered, new_reordered))

    assert baseline == reordered


# ---------------------------------------------------------------------------
# Layer 2 — controlled-mutation oracle properties (randomized context)
# ---------------------------------------------------------------------------
#
# The mutation catalogue and its oracles live in ``_detector_mutations`` and are
# shared with the deterministic ``test_detector_oracle.py``. Here we wrap each
# mutation in a Hypothesis-randomized but *identical* context, so the oracle is
# checked to hold for arbitrary surroundings (not just one fixed context).


@st.composite
def _context(draw: st.DrawFn) -> dict:
    """A random set of unrelated public symbols, prefixed so they never collide
    with a mutation's target identifiers."""
    n = draw(st.integers(0, 3))
    funcs = [
        Function(
            name=f"{CTX_PREFIX}f{i}",
            mangled=f"_Z{CTX_PREFIX}f{i}v",
            return_type=draw(_types),
            visibility=Visibility.PUBLIC,
        )
        for i in range(n)
    ]
    types = [
        RecordType(
            name=f"{CTX_PREFIX}T{i}",
            kind="struct",
            size_bits=draw(st.sampled_from([32, 64, 128])),
        )
        for i in range(draw(st.integers(0, 2)))
    ]
    return {"functions": funcs, "types": types}


@given(
    context=_context(), idx=st.integers(0, len(MUTATIONS) - 1), tag=st.integers(0, 9999)
)
@_HSETTINGS
def test_known_mutation_yields_expected_kind_and_verdict(
    context: dict, idx: int, tag: int
) -> None:
    """For any surrounding context, a known edit produces its known ChangeKind
    and a verdict in the right severity class — and never disturbs the context."""
    old_extra, new_extra, expected_kind, is_breaking = MUTATIONS[idx](tag)
    old = build_snapshot("1.0", context, old_extra)
    new = build_snapshot("2.0", context, new_extra)

    result = compare(old, new)
    emitted = {c.kind for c in result.changes}

    assert expected_kind in emitted, (
        f"{MUTATIONS[idx].__name__}: expected {expected_kind.name}, got "
        f"{sorted(k.name for k in emitted)}"
    )
    if is_breaking:
        assert result.verdict in _BREAKING_VERDICTS, (
            f"{expected_kind.name} should be breaking, verdict was {result.verdict.name}"
        )
    else:
        assert result.verdict in _NON_BREAKING_VERDICTS, (
            f"{expected_kind.name} should be non-breaking, verdict was {result.verdict.name}"
        )

    # False-positive guard: the untouched, identical context must stay silent.
    offenders = {c.symbol for c in result.changes} & context_identifiers(context)
    assert not offenders, f"context symbols spuriously flagged: {offenders}"


@given(
    context=_context(), idx=st.integers(0, len(MUTATIONS) - 1), tag=st.integers(0, 9999)
)
@_HSETTINGS
def test_known_mutation_is_direction_symmetric(
    context: dict, idx: int, tag: int
) -> None:
    """A *modification* must surface in both directions (this is the real
    asymmetry guard — the independent-pair version mostly tests add/remove)."""
    assume(MUTATIONS[idx].__name__ not in ASYMMETRIC)
    old_extra, new_extra, _kind, _ = MUTATIONS[idx](tag)
    old = build_snapshot("1.0", context, old_extra)
    new = build_snapshot("2.0", context, new_extra)
    forward = {c.symbol for c in compare(old, new).changes}
    backward = {c.symbol for c in compare(new, old).changes}
    assert forward == backward


# ---------------------------------------------------------------------------
# Layer 3 — grounding in real serialized snapshots
# ---------------------------------------------------------------------------

_FIXTURE_ROOT = Path(__file__).parent / "fixtures"


def _loadable_fixtures() -> list[Path]:
    out: list[Path] = []
    for pat in ("action/*.json", "schema/*.json"):
        for p in sorted(glob.glob(str(_FIXTURE_ROOT / pat))):
            # A fixture that does not deserialize into a full snapshot schema
            # (bad JSON, missing/typed-wrong keys, unreadable file) is simply
            # not a candidate — skip it. Exception types are named explicitly
            # so an unexpected failure still surfaces instead of being swallowed.
            if _is_loadable_snapshot(Path(p)):
                out.append(Path(p))
    return out


def _is_loadable_snapshot(path: Path) -> bool:
    """Return True iff *path* deserializes into a full snapshot schema."""
    try:
        load_snapshot(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return True


_REAL_SNAPSHOTS = _loadable_fixtures()


@pytest.mark.parametrize("path", _REAL_SNAPSHOTS, ids=lambda p: p.name)
def test_real_snapshot_self_compare_is_no_change(path: Path) -> None:
    """Idempotence on real serialized snapshots, not just synthetic models."""
    snap = load_snapshot(path)
    result = compare(snap, snap)
    assert result.verdict == Verdict.NO_CHANGE
    assert result.changes == []


@pytest.mark.parametrize("path", _REAL_SNAPSHOTS, ids=lambda p: p.name)
def test_real_snapshot_compare_is_deterministic(path: Path) -> None:
    snap = load_snapshot(path)
    other = load_snapshot(path)
    a = [c.kind for c in compare(snap, other).changes]
    b = [c.kind for c in compare(snap, other).changes]
    assert a == b


@pytest.mark.parametrize(
    "pair",
    [
        (a, b)
        for a in _REAL_SNAPSHOTS
        for b in _REAL_SNAPSHOTS
        if a != b and a.parent == b.parent
    ],
    ids=lambda pr: f"{pr[0].stem}->{pr[1].stem}",
)
def test_real_snapshot_touched_symbols_symmetric(pair: tuple[Path, Path]) -> None:
    """Direction-symmetry of touched symbols on real snapshot pairs."""
    a, b = (load_snapshot(p) for p in pair)
    forward = {c.symbol for c in compare(a, b).changes}
    backward = {c.symbol for c in compare(b, a).changes}
    assert forward == backward


# --- Evidence-absence invariants (generalized, not example-shaped) -----------
#
# A finding must rest on evidence. `RecordType.vtable` is a plain list and so
# cannot express "not captured", which let an asymmetric DWARF capture look
# like a whole vtable appearing -- BREAKING, with no `_ZTV` symbol anywhere and
# no layout movement. These state the rule over *arbitrary* generated classes
# rather than one fixture, in both directions: the artifact is never reported,
# and a genuine polymorphism change always is.


@st.composite
def _vtable_capture_pair(draw: st.DrawFn) -> tuple[AbiSnapshot, AbiSnapshot]:
    """One class, identical in every respect except a vtable list one side lost.

    The shape of an asymmetric capture: same size, same virtual bases, one
    side's own virtual-method DIEs simply absent.
    """
    name = draw(_ident)
    size = draw(st.sampled_from([32, 64, 128, 256]))
    vbases = draw(st.lists(_ident, max_size=2, unique=True))
    slots = draw(st.lists(_ident, min_size=1, max_size=4, unique=True))
    captured = RecordType(
        name=name,
        kind="class",
        size_bits=size,
        vtable=list(slots),
        virtual_bases=list(vbases),
    )
    missing = RecordType(
        name=name,
        kind="class",
        size_bits=size,
        vtable=[],
        virtual_bases=list(vbases),
    )
    old, new = (missing, captured) if draw(st.booleans()) else (captured, missing)
    return (
        AbiSnapshot(library="l", version="1", types=[old]),
        AbiSnapshot(library="l", version="2", types=[new]),
    )


@given(pair=_vtable_capture_pair())
@_HSETTINGS
def test_vtable_capture_asymmetry_is_never_reported(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """No `type_vtable_changed` when nothing but the capture differs.

    Holds in both directions -- losing the capture is as much a non-event as
    gaining it -- which is why the strategy shuffles which side is which.
    """
    old, new = pair
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.TYPE_VTABLE_CHANGED not in kinds


@st.composite
def _became_polymorphic_pair(draw: st.DrawFn) -> tuple[AbiSnapshot, AbiSnapshot]:
    """A class that genuinely gains its first virtual function.

    It also gains a vptr, so it grows -- that size movement is precisely the
    independent evidence the capture-artifact shape lacks.
    """
    name = draw(_ident)
    size = draw(st.sampled_from([32, 64, 128]))
    growth = draw(st.sampled_from([32, 64]))
    slots = draw(st.lists(_ident, min_size=1, max_size=4, unique=True))
    return (
        AbiSnapshot(
            library="l",
            version="1",
            types=[RecordType(name=name, kind="class", size_bits=size, vtable=[])],
        ),
        AbiSnapshot(
            library="l",
            version="2",
            types=[
                RecordType(
                    name=name, kind="class", size_bits=size + growth, vtable=list(slots)
                )
            ],
        ),
    )


@given(pair=_became_polymorphic_pair())
@_HSETTINGS
def test_a_real_polymorphism_gain_is_always_reported(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """The under-call guard: the evidence rule must not swallow real breaks."""
    old, new = pair
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.TYPE_VTABLE_CHANGED in kinds


@st.composite
def _both_captured_vtable_pair(draw: st.DrawFn) -> tuple[AbiSnapshot, AbiSnapshot]:
    """Two *different*, both-non-empty vtables on an otherwise identical class."""
    name = f"Public_{draw(_ident)}"
    size = draw(st.sampled_from([64, 128]))
    a = draw(st.lists(_ident, min_size=1, max_size=3, unique=True))
    b = draw(st.lists(_ident, min_size=1, max_size=3, unique=True))
    assume(a != b)
    return (
        AbiSnapshot(
            library="l",
            version="1",
            types=[RecordType(name=name, kind="class", size_bits=size, vtable=a)],
        ),
        AbiSnapshot(
            library="l",
            version="2",
            types=[RecordType(name=name, kind="class", size_bits=size, vtable=b)],
        ),
    )


@given(pair=_both_captured_vtable_pair())
@_HSETTINGS
def test_both_sides_captured_still_diffs_normally(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """When both sides captured a vtable there is no missing evidence to reason
    about, so the guard must stay out of the way entirely.

    Deliberately asserts only that the evidence guard did not swallow the
    difference -- `_diff_type_vtable`'s own override-reuse exemption (case185)
    may still legitimately clear a slot-for-slot rename, so this checks the
    weaker, real invariant: *something* is reported, or the exemption applied.
    """
    old, new = pair
    result = compare(old, new)
    kinds = {c.kind for c in result.changes}
    if ChangeKind.TYPE_VTABLE_CHANGED not in kinds:
        # The only sanctioned reason to stay silent here.
        assert len(old.declarations.types[0].vtable) == len(
            new.declarations.types[0].vtable
        )


# --- Cross-detector evidence-gap consistency (generalized, not example-shaped)
#
# diff_types._vtable_transition_is_evidenced and
# diff_layout._check_layout_unverifiable both key off the identical "one side
# has real layout evidence, the other has none" condition. TYPE_VTABLE_CHANGED
# is deliberately kept BREAKING for it (see the evidence-absence properties
# above); LAYOUT_UNVERIFIABLE reports the same gap as calm, non-escalating
# RISK. Landing on the same type in the same report read as two detectors
# disagreeing about one piece of evidence -- these state the fix's invariant
# over *arbitrary* generated classes rather than the hand-picked examples in
# test_vtable_severity.py: whenever both conditions hold for the same type,
# LAYOUT_UNVERIFIABLE stays a fully reported top-level finding (never folded
# out of `changes`, never altered) and is additionally annotated with
# `correlated_change_kind == "type_vtable_changed"`, and TYPE_VTABLE_CHANGED's
# own severity is never touched by the annotation. An earlier design folded
# the redundant finding into `redundant_changes` instead -- reverted because
# whether that removal was "safe" depended on configuration chosen after
# compare() already returned (a PolicyFile override, a severity-scheme exit
# code, a later pipeline step), which no compare()-time removal decision can
# ever get right for every consumer (see AGENTS.md's "Findings emitted from
# absent evidence" entry).


@st.composite
def _ambiguous_vtable_with_layout_gap_pair(
    draw: st.DrawFn,
) -> tuple[AbiSnapshot, AbiSnapshot]:
    """A class whose vtable transition rests on unresolved evidence (unknown
    ``size_bits`` on either side, no other independent signal) AND whose
    layout descriptor is asymmetric (present on exactly one side) -- the
    exact evidence-gap shape ``AnnotateLayoutUnverifiableCoveredByVtableChanged``
    exists to cross-reference.

    Varies which layout-descriptor field carries the asymmetric evidence
    (``base_offsets``/``data_size_bits``/``vptr_offset_bits``) and which side
    (old/new) has it, so the property isn't pinned to one hand-picked shape.
    """
    # Keep the record in the public surface for every generated spelling.
    # A bare name such as `impl` or `internal` is filtered as internal.
    name = f"Public{draw(_ident)}"
    # old_slots is always empty: _vtable_transition_rests_on_unresolved_evidence's
    # first branch ("both vtables populated -> real evidence, not this case")
    # must never trigger here, or the property's premise (this finding is the
    # ambiguous one) no longer holds for that generated example.
    old_slots: list[str] = []
    new_slots = draw(st.lists(_ident, min_size=1, max_size=3, unique=True))
    descriptor_field = draw(
        st.sampled_from(["base_offsets", "data_size_bits", "vptr_offset_bits"])
    )
    descriptor_on_new = draw(st.booleans())

    def _descriptor_kwargs(has_descriptor: bool) -> dict[str, object]:
        if not has_descriptor:
            return {}
        if descriptor_field == "base_offsets":
            return {"base_offsets": {"Base": 0}}
        if descriptor_field == "data_size_bits":
            return {"data_size_bits": 8}
        return {"vptr_offset_bits": 0}

    old_rec = RecordType(
        name=name,
        kind="class",
        vtable=list(old_slots),
        size_bits=None,
        **_descriptor_kwargs(not descriptor_on_new),
    )
    new_rec = RecordType(
        name=name,
        kind="class",
        vtable=list(new_slots),
        size_bits=None,
        **_descriptor_kwargs(descriptor_on_new),
    )
    return (
        AbiSnapshot(library="l", version="1", types=[old_rec]),
        AbiSnapshot(library="l", version="2", types=[new_rec]),
    )


@given(pair=_ambiguous_vtable_with_layout_gap_pair())
@_HSETTINGS
def test_layout_unverifiable_always_correlated_when_vtable_change_shares_its_gap(
    pair: tuple[AbiSnapshot, AbiSnapshot],
) -> None:
    """The general form of the fix: TYPE_VTABLE_CHANGED stays BREAKING and
    visible; the co-occurring LAYOUT_UNVERIFIABLE for the identical gap also
    stays fully visible in `changes` (never folded into redundant_changes,
    never dropped), annotated with a cross-reference back to the covering
    finding -- across arbitrarily generated classes and descriptor shapes,
    not just the hand-picked examples in test_vtable_severity.py."""
    old, new = pair
    result = compare(old, new)
    changes_by_kind = {c.kind: c for c in result.changes}
    assert ChangeKind.TYPE_VTABLE_CHANGED in changes_by_kind
    assert result.verdict == Verdict.BREAKING
    assert ChangeKind.LAYOUT_UNVERIFIABLE in changes_by_kind

    redundant_kinds = {c.kind for c in result.redundant_changes}
    assert ChangeKind.LAYOUT_UNVERIFIABLE not in redundant_kinds

    layout_change = changes_by_kind[ChangeKind.LAYOUT_UNVERIFIABLE]
    assert layout_change.correlated_change_kind == ChangeKind.TYPE_VTABLE_CHANGED.value
