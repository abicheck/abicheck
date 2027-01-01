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

"""The compared public function *list* the template detectors select, and
its evidence-gap reconciliation.

``diff_templates`` selects a list straight off ``AbiSnapshot.functions``
rather than the mangled-keyed map ``diff_symbols`` builds, so it needs the
list-shaped side of :mod:`~abicheck.compare.surface_reconcile`. Owning both
the selector and the join here keeps that pairing in one place -- and in
``compare``, whose job matching two sides' entities is (ADR-061) -- instead
of in a detector module already at its debt baseline.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar, cast

from ..model.qualified_name_split import ANGLE

if TYPE_CHECKING:
    from collections.abc import Callable

from ..elf_symbol_filter import (
    FUNCTION_SYMBOL_TYPES,
    VARIABLE_SYMBOL_TYPES,
    exported_symbol_names,
)
from ..model import Function
from ..model.change import RemovedInstantiation
from ..model.comparison_memo import comparison_memo_active, comparison_memoized
from ..model.elf_facts import SymbolBinding
from ..model.execution_cache import memoized, per_object
from ..model.graph_identity import _normalize_graph_identity
from ..model.surface_facts import in_public_surface, is_abi_visible
from .surface_reconcile import (
    RECONCILED_ABI_VISIBLE,
    RECONCILED_CPO,
    RECONCILED_FUNCTION_MAPS,
    RECONCILED_PUBLIC_FUNCTION_LISTS,
    RECONCILED_PUBLIC_VARIABLE_LISTS,
    cached_reconciliation,
    reconcile_declaration_lists,
    store_reconciliation,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Variable

_ABI_TAG_RE = re.compile(r"\[abi:[^\]]*\]")

# An operator name's own ``<``/``>`` characters (``operator<<``,
# ``operator->``, ``operator<=>``) are not template brackets.
_OPERATOR_SYMBOL_RE = re.compile(r"\boperator\s*(?:<=>|<<=|>>=|<<|>>|<=|>=|->\*?|<|>)")


#: What the scan below stops at outside every list; inside one, ``ANGLE``.
_TOP_LEVEL_ANGLE = re.compile(_OPERATOR_SYMBOL_RE.pattern + r"|[<>]")


@memoized(maxsize=1 << 16)
def strip_template_args(name: str) -> str:
    """Drop every top-level ``<...>`` template-argument list from *name*,
    keeping an operator name's own ``<``/``>`` (``C<int>::operator<<`` ->
    ``C::operator<<``, never the ambiguous ``C::operator``)."""
    if "<" not in name:
        return name
    pos, out = 0, []
    while (m := _TOP_LEVEL_ANGLE.search(name, pos)) is not None:
        out.append(name[pos : m.start()])
        pos = m.end()
        token = m.group()
        if token == "<":
            depth = 1
            for angle in ANGLE.finditer(name, pos):
                depth += 1 if angle.group() == "<" else -1
                if depth == 0:
                    pos = angle.end()
                    break
            else:  # never closed: the rest is template arguments
                return "".join(out).rstrip()
        elif token != ">":
            out.append(token)
    out.append(name[pos:])
    return "".join(out).rstrip()


def callable_name(name: str) -> str:
    """*name*'s qualified callable name: template arguments, the parameter
    list and a leading return type dropped.

    A function template's demangled name carries its return type
    (``long kdta<int, long>(int)``), and that type can depend on a template
    argument, so two instantiations of one template only share this name
    (``kdta``). An ``operator`` name keeps its own spelling, spaces included
    (``ns::C::operator new``).
    """
    head = strip_template_args(name).split("(", 1)[0].strip()
    at = head.rfind("operator")
    if at >= 0:
        return head[head.rfind(" ", 0, at) + 1 :]
    return head.rsplit(" ", 1)[-1]


@memoized(maxsize=1 << 16)
def mask_operator_symbols(name: str) -> str:
    """*name* with each operator name's own ``<``/``>`` removed."""
    return _OPERATOR_SYMBOL_RE.sub("operator", name)


@memoized(maxsize=1 << 16)
def template_angle_depth(text: str) -> int:
    """How many template-argument lists are still open at the end of *text*.

    A ``(`` found at a positive depth belongs to a template argument --
    clang's ``(lambda at h.hpp:1:2)``/``(unnamed struct at ...)`` spellings,
    a function-type argument ``F<int(double)>`` -- never to the declaration's
    own parameter list. Parenthesised spans are skipped whole, so a ``<``/``>``
    comparison inside one cannot unbalance the count.
    """
    depth = paren = 0
    for ch in mask_operator_symbols(text):
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif paren:
            continue
        elif ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
    return depth


__all__ = [
    "qualified_name_lookup",
    "qualified_name_table",
    "mask_operator_symbols",
    "strip_template_args",
    "template_angle_depth",
    "abi_visible_functions",
    "alias_identity",
    "public_functions",
    "reconciled_abi_visible_functions",
    "public_variables",
    "reconciled_cpo_surfaces",
    "reconciled_public_variables",
    "reconciled_public_function_maps",
    "reconciled_public_functions",
]


def public_functions(snap: AbiSnapshot) -> list[Function]:
    """Return the subset of public functions in *snap*."""
    return [f for f in snap.declarations.functions if in_public_surface(f)]


def reconciled_public_functions(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[Function], list[Function]]:
    """Both sides' public function lists, evidence-gap-reconciled.

    :func:`public_functions` builds each side's list from that side's own
    facts, and one of them -- ``in_public_contract`` -- is only *established*
    when that run's producer was given a public-header set. So two captures
    of an unchanged library, one with that set and one without, disagree
    about every promised-but-unexported instantiation, and
    ``diff_templates.detect_internal_template_leaks`` reads the disagreement
    as an OLD instantiation NEW no longer emits: a false breaking
    ``INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API`` (Codex review, P1).

    Routed through the shared list-shaped join rather than a local guard, so
    no second copy of the rule exists -- see
    :mod:`abicheck.compare.surface_reconcile` for why the repair belongs to
    the surface and not to each disposition site.

    Memoised per pair (like :func:`reconciled_abi_visible_functions`): about
    two dozen detectors ask for it. Callers get fresh list copies.
    """
    cached = _cached(old, new, RECONCILED_PUBLIC_FUNCTION_LISTS)
    if cached is None:
        cached = _store(
            old,
            new,
            RECONCILED_PUBLIC_FUNCTION_LISTS,
            _reconciled_public_functions(old, new),
        )
    return list(cached[0]), list(cached[1])


def _reconciled_public_functions(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[Function], list[Function]]:
    return _reconcile(
        public_functions(old),
        public_functions(new),
        old_all=old.declarations.functions,
        new_all=new.declarations.functions,
        key=lambda f: f.mangled or f.name,
        # Same second tier as the keyed variant below, and needed for the
        # same reason: a change can move the mangled key itself (an ABI-tag
        # gain or loss *is* a mangling change, `_Z3fooB3barv` ->
        # `_Z3foov`), leaving the exact-key lookup with no peer to admit
        # (Codex review, P2).
        alias_key=alias_identity,
        old_exported=exported_symbol_names(
            getattr(old, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
        new_exported=exported_symbol_names(
            getattr(new, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
    )


def reconciled_public_function_maps(
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> tuple[dict[str, Function], dict[str, Function]]:
    """:func:`reconciled_public_functions`, as the mangled-keyed maps the
    type-spelling and integer-model detectors join on.

    They select with the same ``in_public_surface`` predicate as the template
    detectors, then key the result themselves -- so the evidence asymmetry
    costs them the same pair, and with it a real finding: a
    ``char *`` -> ``char8_t *`` return change on a promised-but-unexported
    function reported ``CHAR8T_MIGRATION`` only when both sides happened to
    carry contract evidence, and an ``int`` -> ``long`` group likewise lost
    ``INTEGER_MODEL_CHANGED`` (Codex review, P2).

    The mangled name is used for the reconciliation join as well as for the
    returned maps, so the two cannot disagree about what counts as the same
    declaration. Later wins on a duplicate key, matching the dict
    comprehensions this replaces.
    """
    cached: tuple[dict[str, Function], dict[str, Function]] | None = _cached(
        old, new, RECONCILED_FUNCTION_MAPS
    )
    if cached is not None:
        return cached
    reconciled_old, reconciled_new = _reconcile(
        public_functions(old),
        public_functions(new),
        old_all=old.declarations.functions,
        new_all=new.declarations.functions,
        key=lambda f: f.mangled,
        # The mangled key is exactly what a realistic change here moves, so
        # the declared name is the second tier -- the same "single peer or
        # nothing" rule the detectors' own demangled-name fallback applies to
        # their leftovers.
        alias_key=alias_identity,
        old_exported=exported_symbol_names(
            getattr(old, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
        new_exported=exported_symbol_names(
            getattr(new, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
    )
    return _store(
        old,
        new,
        RECONCILED_FUNCTION_MAPS,
        (
            {f.mangled: f for f in reconciled_old},
            {f.mangled: f for f in reconciled_new},
        ),
    )


def public_variables(snap: AbiSnapshot) -> list[Variable]:
    """Return the subset of public variables in *snap*."""
    return [v for v in snap.declarations.variables if in_public_surface(v)]


def reconciled_public_variables(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[Variable], list[Variable]]:
    """:func:`reconciled_public_functions` for data symbols.

    The CPO detector compares a function population against a *variable*
    one, so reconciling only the functions would leave the same asymmetry
    reachable through the other half of its own comparison.

    No alias tier: two differing mangled names are two different exports,
    and a display-name join would pair declarations that are not the same
    entity -- the same reasoning ``SymbolIdentityIndex`` records for
    declining a variable alias tier.

    Memoised per pair; callers get fresh list copies.
    """
    cached = _cached(old, new, RECONCILED_PUBLIC_VARIABLE_LISTS)
    if cached is None:
        cached = _store(
            old,
            new,
            RECONCILED_PUBLIC_VARIABLE_LISTS,
            _reconciled_public_variables(old, new),
        )
    return list(cached[0]), list(cached[1])


def _reconciled_public_variables(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[Variable], list[Variable]]:
    return _reconcile(
        public_variables(old),
        public_variables(new),
        old_all=old.declarations.variables,
        new_all=new.declarations.variables,
        key=lambda v: v.mangled or v.name,
        old_exported=exported_symbol_names(
            getattr(old, "elf", None), VARIABLE_SYMBOL_TYPES
        ),
        new_exported=exported_symbol_names(
            getattr(new, "elf", None), VARIABLE_SYMBOL_TYPES
        ),
    )


def reconciled_cpo_surfaces(
    old: AbiSnapshot,
    new: AbiSnapshot,
    *,
    identity: Callable[[Any], str],
) -> tuple[list[Function], list[Variable], list[Function], list[Variable]]:
    """Both sides' function and variable populations for the CPO detector,
    reconciled *across* kinds as well as within them.

    That detector's whole subject is a declaration changing kind -- a
    customization point that was a function becoming an object, or the
    reverse -- so its two populations are joined by qualified name, not by
    kind. Same-kind reconciliation cannot restore the evidence-poor side's
    declaration there: the function pass never looks in ``new.variables``
    and the variable pass never looks in ``old.functions``, so under either
    asymmetry the transition read as a bare removal plus addition and
    ``CPO_KIND_CHANGED`` was lost (Codex review, P2).

    The cross-kind pass reuses the same admission rule, parameterized over
    the two declaration types rather than copied, and resolves on the same
    ambiguity-safe "single peer or nothing" tier used everywhere else here.

    *identity* is supplied by the caller rather than chosen here, and it must
    be the detector's own: a bare ``Function.name``/``Variable.name`` is not
    an identity across namespaces -- castxml does not namespace-qualify a
    variable's name at all, so two declarations of ``foo`` in different
    namespaces collide on it, and the first-seen rule then resolves the
    collision by *list order* rather than by identity (Codex review, P2).
    An order-dependent merge is a defect in its own right here, whatever a
    given caller currently exercises: ``AGENTS.md`` records six review rounds
    spent on exactly that failure in the last shared merge primitive this
    repository grew.

    Memoised per pair *and* per *identity* callable (a different identity is
    a different question); callers get fresh list copies.
    """
    entry = _cached(old, new, RECONCILED_CPO)
    if entry is None or entry[0] is not identity:
        entry = _store(
            old,
            new,
            RECONCILED_CPO,
            (identity, _reconciled_cpo_surfaces(old, new, identity=identity)),
        )
    of, ov, nf, nv = entry[1]
    return list(of), list(ov), list(nf), list(nv)


def _reconciled_cpo_surfaces(
    old: AbiSnapshot,
    new: AbiSnapshot,
    *,
    identity: Callable[[Any], str],
) -> tuple[list[Function], list[Variable], list[Function], list[Variable]]:
    old_funcs, new_funcs = reconciled_public_functions(old, new)
    old_vars, new_vars = reconciled_public_variables(old, new)
    # Both cross-kind passes key every declaration of both sides -- the
    # public lists, the full lists and the alias index -- through the same
    # *identity*, which re-derives the qualified name each time (~4 keyings
    # per declaration). It is a pure function of the declaration, so derive
    # it once per declaration for this pair.
    identity = per_object(identity)
    cross_old_funcs, cross_new_vars = _reconcile(
        old_funcs,
        new_vars,
        old_all=old.declarations.functions,
        new_all=new.declarations.variables,
        key=identity,
        alias_key=identity,
        old_exported=exported_symbol_names(
            getattr(old, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
        new_exported=exported_symbol_names(
            getattr(new, "elf", None), VARIABLE_SYMBOL_TYPES
        ),
    )
    cross_old_vars, cross_new_funcs = _reconcile(
        old_vars,
        new_funcs,
        old_all=old.declarations.variables,
        new_all=new.declarations.functions,
        key=identity,
        alias_key=identity,
        old_exported=exported_symbol_names(
            getattr(old, "elf", None), VARIABLE_SYMBOL_TYPES
        ),
        new_exported=exported_symbol_names(
            getattr(new, "elf", None), FUNCTION_SYMBOL_TYPES
        ),
    )
    return (cross_old_funcs, cross_old_vars, cross_new_funcs, cross_new_vars)


def _needs_demangle(name: str, mangled: str) -> bool:
    """Whether :func:`qualified_declaration_name` must demangle *mangled*."""
    return (
        "::" not in name
        and not ("<" in name and not name.startswith("operator"))
        and mangled.startswith("_Z")
    )


_Old = TypeVar("_Old", Function, "Variable")
_New = TypeVar("_New", Function, "Variable")


def _reconcile(
    old_list: Sequence[_Old],
    new_list: Sequence[_New],
    *,
    old_all: Sequence[_Old],
    new_all: Sequence[_New],
    **kwargs: Any,
) -> tuple[list[_Old], list[_New]]:
    """`reconcile_declaration_lists`, after demangling every declaration its
    identity functions may ask about in **one** batch.

    Those identities (:func:`alias_identity`, :func:`cpo_identity`) resolve
    names one declaration at a time through :func:`qualified_declaration_name`,
    and each first-time name used to cost its own ``c++filt`` process --
    ~950 of them, 4.3 s of an 18.7 s synthetic compare. Batching up front
    turns every later lookup into a `demangle_batch` cache hit; the names and
    their demangled forms are unchanged.
    """
    from ..demangle import demangle_batch

    pending = [
        d.mangled
        for group in (old_all, new_all)
        for d in group
        if d.mangled and _needs_demangle(d.name, d.mangled)
    ]
    if pending:
        demangle_batch(pending)
    return reconcile_declaration_lists(
        old_list, new_list, old_all=old_all, new_all=new_all, **kwargs
    )


def qualified_declaration_name(name: str, mangled: str) -> str:
    """A declaration's namespace-qualified name.

        Moved here from ``diff_templates`` because it is an *identity* rule and
        this module is what keys surfaces on it. castxml does not
        namespace-qualify a variable's name, so the qualified spelling has to be
        recovered from the mangling; two ``foo``s in different namespaces are
        otherwise one key, and a first-seen merge then resolves the collision by
        list order rather than by identity (Codex review, P2).

    ``<`` still reads as "this is a template spelling, take it as given" --
        dropping that entirely changes what several template detectors see, and
        two of their tests say so -- but not when the name *starts* with
        ``operator``: ``operator<``, ``operator<=`` and ``operator<<`` are
        unqualified names that merely contain the character, so ``A::operator<``
        and ``B::operator<`` both reduced to one alias and reconciliation paired
        two unrelated declarations (Codex review, P1). A qualified operator
        carries ``::`` and is caught by the first test.

        Every call site's declarations are demangled in one batch first
        (:func:`_reconcile`), so the lookup here is a `demangle_batch` cache
        hit; the result is a pure function of the two spellings.
    """
    if _needs_demangle(name, mangled):
        from ..demangle import demangle_one_batched

        demangled = demangle_one_batched(mangled)
        return name if demangled is None else demangled
    return name


def qualified_name_table(snap: AbiSnapshot) -> dict[int, str]:
    """Every function's and variable's :func:`qualified_declaration_name`
    in *snap*, keyed by declaration identity, computed once per comparison.

    Five template detectors and the default-template-argument detector each
    walked the same reconciled lists and re-derived the same qualified name
    per declaration -- with the reconciliation joins, ~13 derivations per
    declaration on the ``add_remove`` workload. Held in the comparison memo
    (:mod:`abicheck.model.comparison_memo`), which pins *snap* and so every
    declaration whose ``id`` the table keys on. The names themselves are
    already resident in the demangle cache; the table adds one dict entry
    per declaration for the comparison's lifetime.
    """

    def build() -> dict[int, str]:
        from ..demangle import demangle_batch

        decls = snap.declarations
        # One c++filt run for the whole table, as `_reconcile` does: built
        # before any reconciliation warmed the cache, each first-time name
        # cost its own process (7,500 on a 2,500-class library, ~6% of the
        # compare).
        pending = [
            d.mangled
            for group in (decls.functions, decls.variables)
            for d in group
            if d.mangled
        ]
        if pending:
            demangle_batch(pending)
        return {
            id(d): qualified_declaration_name(d.name, d.mangled)
            for group in (decls.functions, decls.variables)
            for d in group
        }

    return comparison_memoized("template_surface.qualified_name_table", snap, build)


def qualified_name_lookup(snap: AbiSnapshot) -> Callable[[Function | Variable], str]:
    """A ``decl -> qualified name`` reader over *snap*'s
    :func:`qualified_name_table`, fetched once for the caller's whole loop.

    Fetch it once per loop, not per declaration: the comparison-memo lookup
    costs more than the demangle-cache hit it replaces. Outside a comparison
    memo scope there is nowhere to keep the table, so the reader computes
    each name directly rather than building a table nobody keeps. A
    declaration that is not one of *snap*'s own (a synthesized or foreign
    object) falls back to computing it too, so the answer never depends on
    whether the table covers *decl*.
    """
    table = qualified_name_table(snap) if comparison_memo_active() else {}

    def lookup(decl: Function | Variable, _pin: AbiSnapshot = snap) -> str:
        # *_pin* keeps *snap* -- and so every declaration the table keys by
        # ``id`` -- alive as long as this reader, so a recycled ``id`` can
        # never be served another declaration's name.
        hit = table.get(id(decl))
        return (
            hit
            if hit is not None
            else qualified_declaration_name(decl.name, decl.mangled)
        )

    return lookup


def cpo_identity(
    decl: Function | Variable, *, function_stem: Callable[[str], str]
) -> str:
    """The CPO detector's identity: the qualified name, reduced to the stem
    that identifies the *customization point* rather than one spelling of it.

    It has to agree across kinds, which the raw qualified name does not: a
    function demangles to ``ns1::foo()`` and the variable it became to
    ``ns1::foo``, so keying on the qualified name alone pairs neither. The
    detector already reduces a function to that stem for its own comparison;
    *function_stem* is that same reduction, passed in rather than
    reimplemented so the join and the comparison cannot drift apart.

    Never the bare declared name: castxml does not namespace-qualify a
    variable's name, so two ``foo``s in different namespaces would collide
    on one key and a first-seen merge would then resolve the collision by
    list order (Codex review, P2).
    """
    qname = qualified_declaration_name(decl.name, decl.mangled) or decl.name
    return function_stem(qname) if isinstance(decl, Function) else qname


def abi_visible_functions(snap: AbiSnapshot) -> list[Function]:
    """The functions in *snap* that participate in the binary contract."""
    return [f for f in snap.declarations.functions if is_abi_visible(f)]


_T = TypeVar("_T")


def _cached(old: AbiSnapshot, new: AbiSnapshot, slot: str) -> Any:
    """The result already computed for exactly this pair, if any.

    The same per-pair memo `surface_reconcile` applies to the two
    mangled-keyed surfaces, for the surfaces this module owns: several
    detectors ask for each of them, and building one resolves an identity
    for every declaration in both full maps. Without this the PR-vs-base
    performance gate measured `add_remove` 33-37% slower -- the second time
    in this change that recomputing a shared join per detector showed up
    there rather than in any test.
    """
    return cached_reconciliation(old, new, slot)


def _store(old: AbiSnapshot, new: AbiSnapshot, slot: str, result: _T) -> _T:
    return cast("_T", store_reconciliation(old, new, slot, cast("Any", result)))


def reconciled_abi_visible_functions(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[Function], list[Function]]:
    """:func:`reconciled_public_functions` for the detectors that select on
    :func:`~abicheck.model.surface_facts.is_abi_visible`.

    That predicate is the union "exported *or* promised", so it inherits the
    same gap: a promised-but-unexported declaration is ABI-visible only on
    the side whose run established the promise. The const-overload and SYCL
    overload-set detectors compare *sets* of such declarations, so the
    asymmetry read as a removed overload -- a false `REMOVED_CONST_OVERLOAD`
    and a false `SYCL_OVERLOAD_SET_REMOVED` on identical declarations (Codex
    review, P1).
    """
    cached: tuple[list[Function], list[Function]] | None = _cached(
        old, new, RECONCILED_ABI_VISIBLE
    )
    if cached is not None:
        return cached
    return _store(
        old,
        new,
        RECONCILED_ABI_VISIBLE,
        _reconcile(
            abi_visible_functions(old),
            abi_visible_functions(new),
            old_all=old.declarations.functions,
            new_all=new.declarations.functions,
            key=lambda f: f.mangled or f.name,
            alias_key=alias_identity,
            old_exported=exported_symbol_names(
                getattr(old, "elf", None), FUNCTION_SYMBOL_TYPES
            ),
            new_exported=exported_symbol_names(
                getattr(new, "elf", None), FUNCTION_SYMBOL_TYPES
            ),
        ),
    )


def alias_identity(decl: Function | Variable) -> str:
    """The ambiguity-safe second tier's identity: a declaration's
    *namespace-qualified* stem.

    The bare declared name is not an identity. Header-AST backends commonly
    store only the leaf, so `A::foo` and `B::foo` are one key -- and since
    each is unique under it, the tier's "single peer or nothing" rule pairs
    two unrelated declarations rather than declining. Measured: an
    evidence-poor `A::foo(char *)` beside an evidence-backed
    `B::foo(char8_t *)` reconciled as one declaration and reported a false
    `CHAR8T_MIGRATION` with a `BREAKING` verdict, where the honest answer is
    a removal and an addition (Codex review, P1).

    The signature is dropped but the namespace kept, because those are the
    two things this tier needs at once: it exists to pair a declaration
    whose *mangling* changed (`A::foo(char *)` -> `A::foo(char8_t *)`, one
    entity), and it must not pair declarations that differ by more than
    that.

    Itanium ABI tags are stripped for the same reason the signature is:
    they live in the *mangling* (`_Z3fooB3barv` demangles to
    `foo[abi:bar]()`), so keeping them would make a tag gain or loss look
    like a different entity -- and pairing exactly that pair is what lets
    the ABI-tag detector see a tag change at all rather than a removal plus
    an addition.

    The truncation is deliberately cruder than the display stems
    `diff_templates` computes: it cuts at the first parenthesis, so
    `A::operator()` and `A::operator()(int)` share an identity. That is
    correct for this purpose -- they are the same entity name in the same
    namespace -- and it keeps the rule a leaf that needs no part of the
    template machinery.
    """
    qualified = qualified_declaration_name(decl.name, decl.mangled) or decl.name
    head, sep, _ = qualified.partition("(")
    stem = head.rstrip() if sep else qualified
    return _ABI_TAG_RE.sub("", stem)


# ---------------------------------------------------------------------------
# Removed template instantiations (INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API)
# ---------------------------------------------------------------------------

#: One removed-or-kept instantiation's comparable identity: ``(identity, signature)``.
InstantiationSig = tuple[str, tuple[str, int, str]]

#: Linkage strength used to report one binding for a mixed removed set. ``WEAK``
#: ranks strictly lowest because it is the only value a consumer's ``binding:
#: weak`` policy dismisses, so a mixed set never reports ``"weak"``. Ties break
#: on the value string, so the result never depends on snapshot ordering.
REMOVED_BINDING_STRENGTH: dict[SymbolBinding, int] = {
    SymbolBinding.GLOBAL: 3,
    SymbolBinding.UNIQUE: 3,
    SymbolBinding.OTHER: 2,
    SymbolBinding.LOCAL: 2,
    SymbolBinding.WEAK: 1,
}


def function_signature(f: Function) -> tuple[str, int, str]:
    """Comparable ``(return type, arity, parameter types)`` for *f*."""
    norm = _normalize_graph_identity
    return (
        norm(f.return_type),
        len(f.params),
        "|".join(norm(p.type) for p in f.params),
    )


def instantiation_set(
    funcs: Iterable[Function],
    identity_of: Callable[[Function], str],
) -> set[InstantiationSig]:
    """``(identity, signature)`` pairs for *funcs*."""
    return {(identity_of(f), function_signature(f)) for f in funcs}


def removed_instantiations(
    old_by_stem: dict[str, list[Function]],
    stem: str,
    new_sigs: set[InstantiationSig],
    identity_of: Callable[[Function], str],
) -> list[tuple[Function, str]]:
    """``(old Function, identity)`` for each old-side instantiation of *stem*
    whose pair is absent from *new_sigs*. The pairs are exactly
    ``old_sigs - new_sigs``, the set the leak fact confirms on, with the
    Function objects kept alongside."""
    removed: list[tuple[Function, str]] = []
    for f in old_by_stem.get(stem, []):
        pair = (identity_of(f), function_signature(f))
        if pair not in new_sigs:
            removed.append((f, pair[0]))
    return removed


def aggregate_removed_binding(removed: Sequence[tuple[Function, str]]) -> str | None:
    """``Change.symbol_binding`` for a removed set.

    Fails closed: ``None`` when the set is empty or any member's binding is
    unknown. ``"weak"`` only when every member is WEAK; otherwise the strongest
    binding present (see :data:`REMOVED_BINDING_STRENGTH`).
    """
    if not removed:
        return None
    bindings: list[SymbolBinding] = []
    for f, _ in removed:
        b = f.elf_binding
        if b is None or b not in REMOVED_BINDING_STRENGTH:
            return None
        bindings.append(b)
    if all(b is SymbolBinding.WEAK for b in bindings):
        return SymbolBinding.WEAK.value
    strongest = max(bindings, key=lambda b: (REMOVED_BINDING_STRENGTH[b], b.value))
    return strongest.value


def removed_instantiation_records(
    removed: Sequence[tuple[Function, str]],
) -> tuple[RemovedInstantiation, ...]:
    """The uncapped, deterministically ordered records for *removed* (exact
    duplicates collapsed)."""
    records = {
        RemovedInstantiation(
            mangled=f.mangled,
            demangled=identity,
            binding=f.elf_binding.value if f.elf_binding else None,
        )
        for f, identity in removed
    }
    return tuple(
        sorted(records, key=lambda r: (r.mangled, r.demangled, r.binding or ""))
    )
