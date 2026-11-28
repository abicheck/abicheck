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

"""The fact/capability registry's schema (ADR-063 D7, Phase 5): the
``FactLifecycle``/``FactDefinition``/``FactRegistry`` vocabulary and the
case-(a)/case-(b) unconverted-field allowlists, split out of
``fact_registry.py`` (which re-exports everything here, plus
``FACT_REGISTRY`` itself, unchanged) once that module's own literal
``FACT_REGISTRY = FactRegistry([...])`` entry list crossed this repo's
800-line new-file cap. One-directional: ``fact_registry_entries.py`` (the
entry list) and ``fact_registry.py`` (the facade) both import from this
module; this module imports from neither, so there is no cycle.

Generalizes ``model/change_catalog/assembled.py``'s single-declaration ``ChangeKindMeta``
pattern (already required for every ``ChangeKind``) from change *kinds* to
*facts*: every ``Fact[T]``-typed model field is declared exactly once —
value type, producing backends, persistence/identity/comparability/
suppressibility/reportability, and lifecycle state — instead of the
"add a field, touch nine files" cost the ELF-binding incident (PR #734)
is the canonical example of.

**Scope, stated precisely (D7's own amendment).** This registry's initial
population is the *availability-bearing* subset D7 names: a field where
the plain resting value ("", ``None``, ``[]``, ``False``) cannot by itself
distinguish "not collected" from "confirmed absent" — exactly ``Fact[T]``'s
own reason for existing. An ordinary, always-present fact (an entity's
name, a type's size) has no such ambiguity and is out of this phase's
scope — registering the full, unambiguous field population is a real,
separately-justified future extension, not attempted here.

See ``docs/contribute/plans/one-semantic-pipeline.md``'s Phase 5 section
for the full design discussion this module implements, including the
review-corrected eligibility rule ("field-based with an optional
availability source", not "one of the three annotation shapes Phase 0
happened to use").

**Why this lives in `model/` (Codex review).** `model/AGENTS.md`'s own
Purpose section says this package "answers 'what is this fact' and never
'how was it produced'" — and ``FactDefinition.producing_backends`` looks,
read narrowly, like exactly that second question. It is admitted under
the same test ``change_catalog/`` already passes there (see that file's
own "second deliberate, ADR-063 D7-sanctioned exception" entry):
``producing_backends`` is closed, fixed-vocabulary *data*
(:data:`KNOWN_PRODUCING_BACKENDS`), not the *code* that extracts a fact —
this module has zero first-party imports beyond ``model/`` itself. The
real extraction logic stays in ``extract/``; this registry only records
which of the flags ``AbiSnapshot.ast_producer``/``platform`` already
carry elsewhere in this same package apply to a given fact.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from enum import Enum

__all__ = [
    "KNOWN_UNCONVERTED_ELIGIBLE_FACTS",
    "KNOWN_PRODUCING_BACKENDS",
    "REFERENCE_FLAG_COVERAGE",
    "FactDefinition",
    "FactLifecycle",
    "FactRegistry",
]


class FactLifecycle(Enum):
    """D7's explicit fact lifecycle: ``MODELLED -> ... -> PUBLIC``.

    A capability is documented or exposed as a CLI option only once it
    reaches ``PUBLIC`` — the stage that closes the repeated "shape shipped,
    wiring followed later" pattern AGENTS.md records for the L3->L2 fold.
    ``CONSUMED`` means a detector branches on the fact's ``FactStatus``
    (``compare_facts``/``both_facts_present``/a direct status check) rather
    than the legacy present-or-default collapse; such an entry names those
    detectors in :attr:`FactDefinition.consumed_by`, and
    ``scripts/fact_registry_completeness.py`` checks each one resolves and
    reads the fact (ADR-063 sub-phase 5B). ``REPORTED``/``PUBLIC`` have no
    member yet.
    """

    MODELLED = "modelled"
    PRODUCED = "produced"
    NORMALIZED = "normalized"
    PERSISTED = "persisted"
    CONSUMED = "consumed"
    REPORTED = "reported"
    PUBLIC = "public"


#: Total order, least-advanced first — mirrors ``model/availability.py``'s
#: own ``STATUS_ORDER``/``CONFIDENCE_ORDER`` convention (a tuple stating the
#: order explicitly, not relying on declaration order alone).
LIFECYCLE_ORDER: tuple[FactLifecycle, ...] = (
    FactLifecycle.MODELLED,
    FactLifecycle.PRODUCED,
    FactLifecycle.NORMALIZED,
    FactLifecycle.PERSISTED,
    FactLifecycle.CONSUMED,
    FactLifecycle.REPORTED,
    FactLifecycle.PUBLIC,
)

#: Real fact producers this codebase's own ``ast_producer``/platform
#: vocabulary already uses (``AbiSnapshot.ast_producer`` for the two
#: header-AST backends, ``AbiSnapshot.platform`` for the three binary
#: formats, plus the DWARF/PDB/BTF/CTF debug-format producers D9 names).
#: ``FactRegistry`` validates every entry's ``producing_backends`` against
#: this set — a typo'd or invented backend name fails at import time
#: rather than silently documenting a producer that doesn't exist.
#:
#: Deliberately excludes ``"hybrid"`` (Codex review), even though
#: ``AbiSnapshot.ast_producer`` can legitimately read that value
#: (``--ast-frontend hybrid``, ``dumper_hybrid.merge_snapshots()``):
#: ``"hybrid"`` is a snapshot-level *merge mode*, not a third fact
#: producer alongside castxml/clang — the real per-fact producer on such a
#: snapshot is still ``"castxml"`` or ``"clang"`` (whichever the merge
#: kept for that declaration), recorded per-declaration by
#: ``fact_provenance.py``. Mirrors ``backend_capabilities.py``'s own
#: identical stance for its own hybrid column: derived from the two real
#: backends' own capability, never hand-typed as a third one. A fact
#: legitimately producible under a hybrid merge is fully described by
#: naming the real backend(s) that produce it — ``("castxml", "clang")``
#: already covers a hybrid snapshot's own castxml-sourced or
#: clang-backfilled value for that fact.
KNOWN_PRODUCING_BACKENDS: frozenset[str] = frozenset(
    {
        "castxml",
        "clang",
        "gcc-experimental",
        "dwarf",
        "pdb",
        "btf",
        "ctf",
        "elf",
        "pe",
        "macho",
    }
)


@dataclass(frozen=True)
class FactDefinition:
    """All metadata for one availability-bearing model fact, in one place.

    ``owner``/``field`` together name the *legacy* field
    (``RecordType``/``is_final``); the ``Fact[T]`` sibling this entry
    describes is always ``f"{field}_fact"`` on the same dataclass — a
    derived name, not a second field to keep in sync (mirroring
    ``ChangeKindMeta.kind`` naming the ``ChangeKind`` enum value it
    describes rather than duplicating the enum member itself).
    """

    owner: str
    field: str
    value_type: str
    producing_backends: tuple[str, ...]
    persisted: bool
    identity_relevant: bool
    comparable: bool
    suppressible: bool
    reportable: bool
    lifecycle: FactLifecycle
    notes: str = ""
    #: ``"module:function"`` detectors that branch on this fact's
    #: ``FactStatus``. Required from ``CONSUMED`` upward, forbidden below it.
    consumed_by: tuple[str, ...] = dataclass_field(default=(), kw_only=True)

    @property
    def id(self) -> str:
        """``"<owner>.<field>"`` — this entry's unique registry key."""
        return f"{self.owner}.{self.field}"

    @property
    def fact_attr(self) -> str:
        """The ``Fact[T]``-typed sibling attribute name on ``owner``."""
        return f"{self.field}_fact"

    def __post_init__(self) -> None:
        if not self.owner or not self.field:
            raise ValueError("FactDefinition requires non-empty owner and field")
        if not self.producing_backends:
            raise ValueError(
                f"{self.id}: producing_backends must name at least one real "
                f"producer — a fact with no producer cannot ever reach "
                f"FactStatus.PRESENT"
            )
        consumed = LIFECYCLE_ORDER.index(self.lifecycle) >= LIFECYCLE_ORDER.index(
            FactLifecycle.CONSUMED
        )
        if consumed != bool(self.consumed_by):
            raise ValueError(
                f"{self.id}: consumed_by must name the consuming detector(s) "
                f"exactly when lifecycle is CONSUMED or later "
                f"(lifecycle={self.lifecycle.value}, consumed_by={self.consumed_by!r})"
            )
        unknown = set(self.producing_backends) - KNOWN_PRODUCING_BACKENDS
        if unknown:
            raise ValueError(
                f"{self.id}: producing_backends names unknown backend(s) "
                f"{sorted(unknown)}; valid backends are "
                f"{sorted(KNOWN_PRODUCING_BACKENDS)}"
            )


class FactRegistry:
    """Registry of :class:`FactDefinition` entries, keyed by ``.id``.

    Usage::

        entry = FACT_REGISTRY.get("RecordType.is_final")
        every = FACT_REGISTRY.entries
    """

    def __init__(self, entries: list[FactDefinition]) -> None:
        self._entries: dict[str, FactDefinition] = {}
        for e in entries:
            if e.id in self._entries:
                raise ValueError(f"Duplicate fact registry entry for {e.id!r}")
            self._entries[e.id] = e

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, fact_id: str) -> bool:
        return fact_id in self._entries

    def get(self, fact_id: str) -> FactDefinition | None:
        return self._entries.get(fact_id)

    @property
    def entries(self) -> dict[str, FactDefinition]:
        return dict(self._entries)


#: Case (a): fields guarded by a snapshot-level ``*_facts_reliable`` boolean
#: flag on ``AbiSnapshot`` (``model/snapshot.py``) — the flag's own resting
#: value (``True``) can't distinguish "this run's producer is trustworthy"
#: from "a persisted pre-fix snapshot's blanket wrong placeholder", so only
#: the flag (not the field's own value) carries availability here. Built by
#: reading every ``*_facts_reliable`` flag's own docstring in
#: ``model/snapshot.py`` against the real gating detector for each field it
#: names (docs/contribute/plans/one-semantic-pipeline.md Phase 5 Design
#: section's own required inventory) — not derived from the flag's name by
#: pattern-matching, since the real many-to-one relationships (one flag
#: gating six fields) aren't name-derivable. Key: flag name. Value: every
#: ``(owner, field)`` pair that flag's own docstring names as covered.
REFERENCE_FLAG_COVERAGE: dict[str, tuple[tuple[str, str], ...]] = {
    "header_cv_facts_reliable": (
        ("TypeField", "is_const"),
        ("TypeField", "is_volatile"),
        ("TypeField", "is_mutable"),
    ),
    # Gates six fields, not the two ("Function.deprecated"/"is_scoped") its
    # own docstring narrates by name — every "deprecated" surface kind
    # (Function/Variable/TypeField/RecordType/EnumType) routes through the
    # same fact_provenance.fact_producer gate, keyed by a ":deprecated"
    # suffix shared across all five, plus EnumType.is_scoped.
    "clang_deprecation_facts_reliable": (
        ("Function", "deprecated"),
        ("Variable", "deprecated"),
        ("TypeField", "deprecated"),
        ("RecordType", "deprecated"),
        ("EnumType", "deprecated"),
        ("EnumType", "is_scoped"),
    ),
    "clang_field_initializer_facts_reliable": (("TypeField", "default"),),
    "clang_vtable_facts_reliable": (
        ("RecordType", "vtable"),
        ("RecordType", "vptr_offset_bits"),
    ),
    "clang_restrict_facts_reliable": (("Param", "is_restrict"),),
    "clang_va_list_facts_reliable": (("Param", "is_va_list"),),
    "castxml_var_access_facts_reliable": (("Variable", "access"),),
    "param_kind_facts_reliable": (("Param", "kind"),),
    "inline_facts_reliable": (("Function", "is_inline"),),
}


#: Case (a)/(b) fields the Phase 5 design section names as in scope
#: (availability-ambiguous, documented as such in a field-adjacent comment)
#: but **not yet converted** to a ``Fact[T]`` sibling — an allowlist-and-
#: shrink baseline, the identical convention ``fact_field_readers.
#: KNOWN_UNMIGRATED_READERS``/``IMPORT_CYCLE_ALLOWLIST`` already establish
#: elsewhere in this codebase.
#:
#: **Both halves are now empty: ADR-063 Phase 5's field-by-field conversion
#: is complete.** Every field that scan is able to find eligible — case (a)
#: (guarded by a ``*_facts_reliable`` flag, i.e. every pair
#: :data:`REFERENCE_FLAG_COVERAGE` names) and case (b) (already tri-state at
#: its own declared type, with a documented backend/schema-dependence
#: comment) — carries a ``Fact[T]`` sibling and exactly one
#: ``FactDefinition``. These two tuples are deliberately kept (rather than
#: deleted along with their last entry) because ``scripts/
#: fact_registry_completeness.py`` checks them in *both* directions: a
#: newly-added eligible field that nobody converted fails the gate
#: outright, and re-listing it here — the shrink-only baseline's one
#: legitimate use — is a reviewed decision that must be visible in a diff,
#: not an absent constant a future contributor would have to reinvent. An
#: entry that no longer matches a real, still-unconverted field fails the
#: same check, so neither half can quietly go stale.
# Function.is_inline (ADR-081, guarded by the stale 'inline' family) was the last
# case-(a) field left unconverted; it now carries a Fact[bool] sibling
# (schema v60, storage/fact_codec.py), so nothing is listed here.
_CASE_A_UNCONVERTED: tuple[tuple[str, str], ...] = ()

#: Case (b) — see the note above; emptied in Phase 5's seventh batch
#: (schema v37), when the last five binary-format fields on ``ElfMetadata``/
#: ``PeMetadata``/``MachoMetadata`` were converted (``model/elf_facts.py``/
#: ``pe_facts.py``/``macho_facts.py``). Case (a) followed in batches eight
#: through ten (schema v39-v41).
_CASE_B_UNCONVERTED: tuple[tuple[str, str], ...] = ()

KNOWN_UNCONVERTED_ELIGIBLE_FACTS: frozenset[tuple[str, str]] = frozenset(
    _CASE_A_UNCONVERTED + _CASE_B_UNCONVERTED
)
