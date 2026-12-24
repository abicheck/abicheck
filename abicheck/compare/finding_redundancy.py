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

"""Root-type redundancy: a finding that is a consequence of another.

When a type's layout changes, every function, variable or field whose
signature spells that type reports a derived change too. :func:`split_redundant`
folds each derived finding into the root-type change it names, annotating the
root with ``caused_count``/``affected_symbols`` and the derived finding with
``caused_by_type`` -- the finding moves to the redundant bucket, it is never
dropped (ADR-067: deduplication is a disposition, not a deletion).

Moved out of the legacy ``diff_filtering.py`` (ADR-061: identifying how two
raw changes relate is ``compare/``'s job).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarator_spelling import without_elaboration
from ..model.identity import EntityKind
from ..model.name_heuristics import NameHeuristicEffect, register_name_heuristic
from ..model.qualified_name_split import split_top_level_scopes
from ..model.snapshot import AbiSnapshot
from ..model.type_label import qualified_type_label
from .root_respelling import RootRespellings
from .spelling_pattern import WORD_TOKEN_RE

# Change kinds that represent root type/enum changes (for redundancy filtering).
ROOT_TYPE_CHANGE_KINDS: frozenset[ChangeKind] = frozenset(
    {
        ChangeKind.TYPE_SIZE_CHANGED,
        ChangeKind.TYPE_ALIGNMENT_CHANGED,
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_ADDED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.TYPE_BASE_CHANGED,
        ChangeKind.TYPE_VTABLE_CHANGED,
        ChangeKind.TYPE_REMOVED,
        ChangeKind.TYPE_BECAME_OPAQUE,
        ChangeKind.ENUM_MEMBER_REMOVED,
        ChangeKind.ENUM_MEMBER_ADDED,
        ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
        ChangeKind.ENUM_LAST_MEMBER_VALUE_CHANGED,
        ChangeKind.ENUM_UNDERLYING_SIZE_CHANGED,
        ChangeKind.ENUM_MEMBER_RENAMED,
        ChangeKind.UNION_FIELD_REMOVED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.TYPEDEF_BASE_CHANGED,
        ChangeKind.TYPE_KIND_CHANGED,
        ChangeKind.STRUCT_SIZE_CHANGED,
        ChangeKind.STRUCT_FIELD_OFFSET_CHANGED,
        ChangeKind.STRUCT_FIELD_REMOVED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_ALIGNMENT_CHANGED,
        ChangeKind.STRUCT_PACKING_CHANGED,
    }
)

# Change kinds that are always independent (never considered redundant).
ALWAYS_INDEPENDENT_KINDS: frozenset[ChangeKind] = frozenset(
    {
        ChangeKind.FUNC_REMOVED,
        ChangeKind.FUNC_ADDED,
        ChangeKind.FUNC_ADDED_ELF_ONLY,
        ChangeKind.FUNC_REMOVED_ELF_ONLY,
        ChangeKind.VAR_REMOVED,
        ChangeKind.VAR_REMOVED_ELF_ONLY,
        ChangeKind.VAR_ADDED,
        ChangeKind.SONAME_CHANGED,
        ChangeKind.SONAME_MISSING,
        ChangeKind.NEEDED_ADDED,
        ChangeKind.NEEDED_REMOVED,
        ChangeKind.RPATH_CHANGED,
        ChangeKind.RUNPATH_CHANGED,
        ChangeKind.SYMBOL_BINDING_CHANGED,
        ChangeKind.SYMBOL_BINDING_STRENGTHENED,
        ChangeKind.SYMBOL_TYPE_CHANGED,
        ChangeKind.SYMBOL_SIZE_CHANGED,
        ChangeKind.SYMBOL_VERSION_DEFINED_REMOVED,
        ChangeKind.SYMBOL_VERSION_DEFINED_ADDED,
        ChangeKind.SYMBOL_VERSION_REQUIRED_ADDED,
        ChangeKind.SYMBOL_VERSION_REQUIRED_REMOVED,
        ChangeKind.SYMBOL_VERSION_REQUIRED_ADDED_COMPAT,
        ChangeKind.RUNTIME_FLOOR_RAISED,
        ChangeKind.DT_RELR_INTRODUCED,
        ChangeKind.DT_RELR_REMOVED,
        ChangeKind.RPATH_TYPE_CHANGED,
        ChangeKind.HASH_STYLE_REMOVED,
        ChangeKind.TIME64_ABI_CHANGED,
        ChangeKind.IFUNC_INTRODUCED,
        ChangeKind.IFUNC_REMOVED,
        ChangeKind.COMMON_SYMBOL_RISK,
        ChangeKind.DWARF_INFO_MISSING,
        ChangeKind.TOOLCHAIN_FLAG_DRIFT,
        ChangeKind.COMPAT_VERSION_CHANGED,
        ChangeKind.MACHO_CPU_TYPE_CHANGED,
        ChangeKind.PE_FORWARDER_CHANGED,
        ChangeKind.PE_MACHINE_CHANGED,
        ChangeKind.VISIBILITY_LEAK,
        ChangeKind.FUNC_DELETED,
        ChangeKind.FUNC_DELETED_ELF_FALLBACK,
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.CONSTANT_ADDED,
        ChangeKind.CONSTANT_REMOVED,
    }
)

# Derived change kinds that may be caused by a root type change.
_DERIVED_CHANGE_KINDS: frozenset[ChangeKind] = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
    }
)


# Field-level change kinds where the symbol is "TypeName::fieldName".
# For these, the root type is the part before the *last* "::".
_FIELD_LEVEL_KINDS: frozenset[ChangeKind] = frozenset(
    {
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_ADDED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
        ChangeKind.STRUCT_FIELD_OFFSET_CHANGED,
        ChangeKind.STRUCT_FIELD_REMOVED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_REMOVED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_ADDED,
        ChangeKind.FIELD_BITFIELD_CHANGED,
        ChangeKind.FIELD_RENAMED,
        ChangeKind.FIELD_BECAME_CONST,
        ChangeKind.FIELD_LOST_CONST,
        ChangeKind.FIELD_BECAME_VOLATILE,
        ChangeKind.FIELD_LOST_VOLATILE,
        ChangeKind.FIELD_BECAME_MUTABLE,
        ChangeKind.FIELD_LOST_MUTABLE,
        ChangeKind.FIELD_ACCESS_CHANGED,
        ChangeKind.ANON_FIELD_CHANGED,
    }
)


def root_type_name(c: Change) -> str:
    """Extract the root type name from a change's symbol.

    For field-level changes (e.g. ``Container::flags``), strip the last
    ``::field`` component.  For all other changes (including namespaced
    types like ``ns::MyType``), keep the full symbol to avoid collapsing
    distinct types in the same namespace.

    A finding that carries its type's own ``qualified_name`` and whose symbol
    is that name (or that name plus ``::member``) is answered from it: a
    field-level kind is labelled with the bare type on some paths and with
    ``Type::field`` on others, so stripping the last component of
    ``ns::Type`` would otherwise yield the namespace ``ns``.
    """
    # Typedef findings can display a bare leaf while retaining the alias's
    # identity. A canonical signature may name a different type with that leaf.
    if (
        c.entity_id is not None
        and c.entity_id.kind is EntityKind.TYPEDEF
        and (label := qualified_type_label(c))
    ):
        return label
    qualified = c.qualified_name
    if qualified:
        q_parts = split_top_level_scopes(qualified)
        if split_top_level_scopes(c.symbol)[: len(q_parts)] == q_parts:
            return qualified
    if "::" in c.symbol and c.kind in _FIELD_LEVEL_KINDS:
        if "<" not in c.symbol:
            return c.symbol.rsplit("::", 1)[0]
        # A ``::`` inside template arguments separates no member.
        parts = split_top_level_scopes(c.symbol)
        if len(parts) > 1:
            return "::".join(parts[:-1])
    return c.symbol


def _mark_as_redundant(
    c: Change,
    matched_root: str,
    root_types: dict[str, Change],
    redundant: list[Change],
) -> None:
    """Classify *c* as redundant: annotate both *c* and its root change."""
    c.caused_by_type = matched_root
    root_change = root_types[matched_root]
    root_change.caused_count += 1
    if root_change.affected_symbols is None:
        root_change.affected_symbols = []
    sym = c.symbol
    if sym and sym not in root_change.affected_symbols:
        root_change.affected_symbols.append(sym)
    redundant.append(c)


def _collect_root_types(changes: list[Change]) -> dict[str, Change]:
    """Return a mapping of type_name → first root-type Change found in *changes*."""
    root_types: dict[str, Change] = {}
    for c in changes:
        if c.kind in ROOT_TYPE_CHANGE_KINDS:
            type_name = root_type_name(c)
            if type_name not in root_types:
                root_types[type_name] = c
    return root_types


def _root_pattern(name: str) -> re.Pattern[str]:
    """The word-boundary pattern for one root type name. Deliberately not
    memoised process-wide: a cross-comparison cache makes a second run look
    cheaper than the first, which the call-count gates read as growth."""
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])")


def _compile_root_patterns(root_types: dict[str, Change]) -> dict[str, re.Pattern[str]]:
    """Pre-compile word-boundary regex patterns for each root type name."""
    return {name: _root_pattern(name) for name in root_types}


_WORD_RUN = WORD_TOKEN_RE


class _RootIndex:
    """Which root type names a finding's spellings *can* mention.

    :func:`match_root_type` asks, root by root in ``root_types`` order,
    whether the root's word-bounded name occurs in the finding's spellings:
    roots x findings regex searches, plus one compile per root. A word-bounded
    occurrence of a name that starts with a word character makes the name's
    first word run (``[A-Za-z0-9_]+``) a *maximal* word run of the searched
    text -- the lookbehind bounds its start, and either the name's own next
    character or the lookahead bounds its end. So only roots whose first run
    is among the text's runs (or whose name starts with a non-word character,
    which this cannot pre-screen) are searched, still in ``root_types``
    order, and each pattern is compiled on first use. The answer is the one
    the exhaustive scan gives.
    """

    __slots__ = ("_order", "_by_run", "_unscreened", "_patterns", "templates")

    def __init__(self, root_types: dict[str, Change]) -> None:
        self._order: dict[str, int] = {}
        self._by_run: dict[str, list[str]] = {}
        self._unscreened: list[str] = []
        self._patterns: dict[str, re.Pattern[str]] = {}
        #: Roots whose arguments may be aliases, in order.
        self.templates = [name for name in root_types if "<" in name]
        for position, name in enumerate(root_types):
            self._order[name] = position
            run = _WORD_RUN.match(name)
            if run is None:
                self._unscreened.append(name)
            else:
                self._by_run.setdefault(run.group(), []).append(name)

    def pattern(self, name: str) -> re.Pattern[str]:
        pat = self._patterns.get(name)
        if pat is None:
            pat = self._patterns[name] = _root_pattern(name)
        return pat

    def candidates(
        self, c: Change, root_types: dict[str, Change], exclude: str | None
    ) -> list[str]:
        """The roots of *root_types* (minus *exclude*) *c* may name, in order."""
        found = set(self._unscreened)
        for text in (c.old_value, c.new_value, c.description):
            if text:
                for run in _WORD_RUN.findall(text):
                    names = self._by_run.get(run)
                    if names is not None:
                        found.update(names)
        order = self._order
        return sorted(
            (n for n in found if n != exclude and n in root_types),
            key=order.__getitem__,
        )


def _only_root_differs(c: Change, pattern: re.Pattern[str]) -> bool:
    """Whether the change of the root *pattern* names can account for *c*'s old -> new transition.

    A root's layout edit leaves every other part of a signature as it was, so
    both spellings must agree once the root's name and its elaboration are set
    aside. ``(R*) -> (R*, int)`` and ``(R*) -> (R**)`` name R on both sides,
    yet both are edits of the function itself and stay visible.
    A one-sided value carries no transition to compare.
    """
    if not (c.old_value and c.new_value):
        return True
    old, new = (
        without_elaboration(pattern.sub("\0", text))
        for text in (c.old_value, c.new_value)
    )
    return old == new


def _explaining_root(
    c: Change,
    root_types: dict[str, Change],
    root_index: _RootIndex,
    respellings: RootRespellings | None,
    exclude: str | None = None,
) -> str | None:
    """The root type whose change fully explains *c*, if any."""
    root: str | None = ROOT_TYPE_REFERENCE.apply(
        c, root_types=root_types, root_index=root_index, exclude=exclude
    )
    if root is not None and _only_root_differs(c, root_index.pattern(root)):
        return root
    if respellings is not None and c.old_value and c.new_value:
        for name in root_index.templates:
            if name != exclude and name in root_types:
                if respellings.explains(name, c.old_value, c.new_value):
                    return name
    return None


def _classify_root_pass(
    changes: list[Change],
    root_types: dict[str, Change],
    root_index: _RootIndex,
    kept: list[Change],
    redundant: list[Change],
    respellings: RootRespellings | None,
) -> None:
    """First pass: classify root-type changes, marking cross-referencing ones redundant.

    Mutates *root_types* (removes redundant roots), *kept*, and *redundant* in place.
    """
    removed_roots: set[str] = set()
    for c in changes:
        if c.kind not in ROOT_TYPE_CHANGE_KINDS:
            continue
        if c.kind in _DERIVED_CHANGE_KINDS:
            type_name = root_type_name(c)
            matched_root = _explaining_root(
                c, root_types, root_index, respellings, type_name
            )
            if matched_root is not None:
                _mark_as_redundant(c, matched_root, root_types, redundant)
                # Remove this root so derived changes won't point at a
                # root that is itself redundant.
                removed_roots.add(type_name)
                continue
        kept.append(c)
    for name in removed_roots:
        root_types.pop(name, None)


def _classify_derived_pass(
    changes: list[Change],
    root_types: dict[str, Change],
    root_index: _RootIndex,
    kept: list[Change],
    redundant: list[Change],
    respellings: RootRespellings | None,
) -> None:
    """Second pass: classify non-root changes, marking derived ones redundant."""
    for c in changes:
        if c.kind in ROOT_TYPE_CHANGE_KINDS:
            continue  # already handled in first pass
        if c.kind in ALWAYS_INDEPENDENT_KINDS or c.kind not in _DERIVED_CHANGE_KINDS:
            kept.append(c)
            continue
        # Check if this change references a (kept) root type
        matched_root = _explaining_root(c, root_types, root_index, respellings)
        if matched_root is not None:
            _mark_as_redundant(c, matched_root, root_types, redundant)
        else:
            kept.append(c)


def split_redundant(
    changes: list[Change],
    old: AbiSnapshot | None = None,
    new: AbiSnapshot | None = None,
) -> tuple[list[Change], list[Change]]:
    """Identify changes that are consequences of a root type change.

    Returns (kept, redundant) — redundant changes are still available for audit.
    Root changes are annotated with ``caused_count`` and ``derived_symbols``.
    With both snapshots, a root also explains a signature that spells it through
    the targets of its typedefs (:mod:`.root_respelling`).
    """
    root_types = _collect_root_types(changes)
    if not root_types:
        return changes, []

    # One index over the root names: each finding searches only the roots
    # its spellings can mention, compiling each pattern once, on first use.
    root_index = _RootIndex(root_types)
    respellings = RootRespellings(old, new) if old and new else None

    kept: list[Change] = []
    redundant: list[Change] = []

    # First pass: classify root type changes (some may be redundant
    # if they reference another root type — nested type propagation).
    _classify_root_pass(changes, root_types, root_index, kept, redundant, respellings)

    # Second pass: classify non-root changes
    _classify_derived_pass(
        changes, root_types, root_index, kept, redundant, respellings
    )

    return kept, redundant


def match_root_type(
    c: Change,
    root_types: dict[str, Change],
    compiled_patterns: dict[str, re.Pattern[str]] | None = None,
    *,
    root_index: _RootIndex | None = None,
    exclude: str | None = None,
) -> str | None:
    """Check if a derived change references a known root type.

    Returns the root type name if found, None otherwise.
    Uses word-boundary matching to avoid false positives where a type
    name is a prefix of another (e.g. ``Config`` must not match
    ``Config2``).

    Conservative: false negatives (showing too much) are safer than false
    positives (hiding real changes).

    When both ``old_value`` and ``new_value`` are present, the root type name
    must appear in *both* to match — not just either one. A change whose
    value moves to a wholly different type that merely shares a name with a
    root type (e.g. a covariant return override switching ``Circle*`` to
    ``Drawable*``, where "Circle" is coincidentally also a root type from an
    unrelated field change) is an independent finding, not a side effect of
    that root type's own layout change, and must not be swallowed just
    because the *old* value happens to mention it (case72). When only one of
    old/new is set (e.g. a pure addition/removal with no "before" or
    "after"), that one value is still sufficient, matching prior behavior.

    When *compiled_patterns* is provided, uses pre-compiled regex objects
    instead of recompiling per call (performance optimisation). With
    *root_index* (built over a superset of *root_types*), only the roots the
    finding's spellings can name are searched -- see :class:`_RootIndex`.
    *exclude* names one root of *root_types* to skip.
    """
    names: Iterable[str]
    if root_index is not None:
        names = root_index.candidates(c, root_types, exclude)
        pattern_of = root_index.pattern
    else:
        if compiled_patterns is None:
            compiled_patterns = _compile_root_patterns(root_types)
        patterns = compiled_patterns
        names = (n for n in root_types if n != exclude)

        def pattern_of(name: str) -> re.Pattern[str]:
            return patterns.get(name) or _root_pattern(name)

    for type_name in names:
        pat = pattern_of(type_name)
        if c.old_value and c.new_value:
            if pat.search(c.old_value) and pat.search(c.new_value):
                return type_name
            # Both sides are known and don't jointly confirm this root type — the description (which may just restate the same old/new transition text) must not override that, or the both-sides guard above no-ops whenever a covariant-return-style description echoes the old/new value's mention (case72).
            continue
        if c.old_value and pat.search(c.old_value):
            return type_name
        if c.new_value and pat.search(c.new_value):
            return type_name
        if pat.search(c.description):
            return type_name
    return None


#: Registered name heuristic (design-hardening Phase 5): searches a type
#: string for a declared type's *spelling* (word-boundary match), never its
#: identity, so it may only *lower* -- it folds a derived finding into the
#: root-type change it mentions. #1218 names the structural replacement.
ROOT_TYPE_REFERENCE = register_name_heuristic(
    "root_type_reference",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    description=(
        "a derived finding whose old/new spelling names a changed root type "
        "is folded into that root change"
    ),
    matcher=match_root_type,
    helpers=(_compile_root_patterns, _root_pattern),
)
