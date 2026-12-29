# Copyright 2026 Nikolay Petrov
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

"""Candidate evidence for declaration rename/move reconciliation (ADR-048 D2).

:mod:`.graph_reconcile` pairs a removed node with an added one only when both
are candidates. A candidate is a user-declared entity: a declarable kind, and
a name that is not a fundamental type. Match tiers in :mod:`.graph_reconcile`
check for contradictory evidence here before accepting a pair.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping

from ..model.entity_identity import CanonicalIdentity
from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.graph_facts import GraphNode
from ..model.graph_identity import closure_location_free_identity
from ..model.specialization_spelling import specialized_template

#: Node kinds a rename/move reconciliation applies to — declarations and
#: types (the same set ``source_graph.DECL_NODE_KINDS`` already uses for
#: visibility classification); file/build/link-graph nodes are structural
#: build facts, not "the same entity renamed" candidates.
RECONCILABLE_KINDS: frozenset[str] = frozenset(
    {"source_decl", "record_type", "enum_type", "typedef"}
)


#: Layout facts a record node carries when the header graph recorded them.
_LAYOUT_ATTRS: tuple[str, ...] = ("size_bits", "alignment_bits")


def specialization_conflicts(old: CanonicalIdentity, new: CanonicalIdentity) -> bool:
    """A slot can switch specializations while the template keeps its name.

    Header-derived type nodes can lack layout facts. Compare the qualified
    template names even then, ignoring line shifts in lambda arguments as
    the rename classifier does.
    """
    if old.kind != "record_type" or "<" not in old.qualified_name:
        return False
    before = closure_location_free_identity(old.qualified_name)
    after = closure_location_free_identity(new.qualified_name)
    if before == after:
        return False
    owner = specialized_template(before)
    return owner is not None and owner == specialized_template(after)


def layout_contradicts(old: GraphNode, new: GraphNode) -> bool:
    """Whether two nodes' recorded layouts differ, so they cannot be one declaration.

    A rename or move never changes a record's size or alignment. Only a fact both
    sides recorded is compared: a layout one side did not collect proves nothing.
    """
    for attr in _LAYOUT_ATTRS:
        old_value = old.attrs.get(attr)
        new_value = new.attrs.get(attr)
        if old_value is not None and new_value is not None and old_value != new_value:
            return True
    return False


def is_reconcilable_candidate(node: GraphNode) -> bool:
    """Whether *node* can ever be a rename/move candidate.

    Two gates, both required. The kind must be a user-declarable kind
    (:data:`RECONCILABLE_KINDS`). And the node must name a user-declared
    entity, not a fundamental type: ``int``, ``float _Complex``, ``__int128``,
    ``const char *`` and their vector/SIMD forms have no declaration and no
    declaring file. A structural-context tier would otherwise pair any two of
    them that sit in the same parent position (``_Complex float`` ->
    ``_Complex double`` as a parameter of the same function), and report that
    as "the same declaration, renamed" -- a different size called a rename.
    The check reads the spelling the node is labelled and qualified by, since
    the producer stamps no declaration attribute on a builtin node.
    """
    if node.kind not in RECONCILABLE_KINDS:
        return False
    for spelling in (node.label, node.attrs.get("qualified_name")):
        if isinstance(spelling, str) and is_fundamental_type_spelling(spelling):
            return False
    return True


def has_structural_context(context: Iterable[tuple[str, str, str]]) -> bool:
    """Require more than inbound references to establish a structural position.

    Header graphs can emit a node only when a declaration references it.
    Changing a default argument from one enum constant to another can therefore
    remove one node and add the other without either declaration changing.
    """
    return any(
        direction != "in" or relation.partition(":")[0] != "DECL_REFERENCES_DECL"
        for direction, relation, _ in context
    )


def _is_unqualified_identity(ident: CanonicalIdentity) -> bool:
    """True when *ident* carries no more disambiguating evidence than a
    bare short name: no scope-qualified name (no ``::``) and no
    arity-distinguishing param types (the normalized-signature arity
    segment is ``"0"``). Used to decide whether the "qualified:"/plain
    signature aliases are trustworthy Tier-2 evidence or are, in
    substance, exactly as weak as a "name:" alias (see
    :func:`strong_aliases`).
    """
    if "::" in ident.qualified_name:
        return False
    sig_parts = ident.normalized_signature.split("\x1f")
    return len(sig_parts) < 3 or sig_parts[2] == "0"


def strong_aliases(ident: CanonicalIdentity) -> set[str]:
    """The subset of *ident*'s aliases trustworthy for Tier-2 alias
    matching in :func:`~.graph_reconcile.reconcile_added_removed`.

    A bare "name:<short>" alias is always excluded (ADR-045: an ambiguous
    fallback key must resolve to no match). When the identity itself is
    unqualified (see :func:`_is_unqualified_identity`) -- e.g. a
    header-only-graph ``source_decl`` node seeded with only a bare
    label/name and no explicit ``qualified_name`` attr -- the
    "qualified:"/plain signature aliases carry that exact same weak
    evidence (``resolve_identity_for_node`` silently derives
    ``qualified_name`` from the bare label), so they are excluded too
    (Codex review, fresh evidence).
    """
    if _is_unqualified_identity(ident):
        return {
            a
            for a in ident.aliases
            if not a.startswith(("name:", "qualified:", "sig:"))
        }
    return {a for a in ident.aliases if not a.startswith("name:")}


def ids_by_strong_alias(
    identities: Mapping[str, CanonicalIdentity], matched: Collection[str]
) -> dict[str, list[str]]:
    """The node ids of *identities* outside *matched*, under each strong alias."""
    found: dict[str, list[str]] = {}
    for node_id, ident in identities.items():
        if node_id not in matched:
            for alias in strong_aliases(ident):
                found.setdefault(alias, []).append(node_id)
    return found
