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

"""Shared graph node/edge-classification predicates (ADR-061 Phase 5 item 2).

Physically relocated from ``buildsource/source_graph_query.py`` (which was
classified ``compare`` in ``architecture/modules.yaml``) into ``model``,
following the identical precedent ``model/mangled_name.py`` already set for
``itanium_scope_components``/``msvc_scope_components``: this is pure,
dependency-free logic over ``model``'s own data (:class:`~abicheck.model.
graph_facts.GraphNode`, :class:`~abicheck.model.source_graph.
SourceGraphSummary`) needed by ``extract`` (``buildsource/poi.py``'s
changed-path public-impact walk) as well as by ``compare``/``policy``
callers (``cross_source_checks.py``, ``graph_reconcile.py``, ``compare/internal_leak.py``,
``impact/*``, ``surface.py``, ``post_processing_reachability.py``) --
``extract`` may not import ``compare``, but every layer may import
``model``. ``buildsource/source_graph_query.py`` re-exports every name here
by value for back-compat, matching ``diff_cxx_rules.py``'s own re-export of
the mangled-name helpers it no longer defines.

These predicates classify structure on an *already-built* graph (public vs.
internal, consumer-compiled or not) rather than deciding relevance,
suppression, or severity -- the reasoning ADR-061's own Phase 5 item 2
status notes already worked through when this module was still physically
in ``buildsource/`` and weighing ``compare`` against ``policy``. Moving it
into ``model`` does not revisit that "structure, not policy" conclusion; it
only recognizes that the predicates also carry zero dependency on anything
outside ``model``'s own vocabulary, which is the one additional fact that
was not asked at the time and is exactly what unblocks ``extract``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Set as AbstractSet

from .graph_facts import GraphEdge, GraphNode
from .source_graph import SourceGraphSummary, _symbol_node_id

#: Graph node kinds a type entity (as opposed to a function/variable
#: ``source_decl``) can carry. Mirrors ``crosscheck._DECL_NODE_KINDS`` minus ``source_decl``.
_TYPE_ENTITY_KINDS: frozenset[str] = frozenset({"record_type", "enum_type", "typedef"})

#: Graph node kinds that carry a declaration/type visibility we can classify as
#: public or internal. Shared with ``cross_source_checks.py``'s intra-version
#: ``public_to_internal_dependency`` check (ADR-041 P0 slice 2, fourth Codex
#: review) so the two never classify a node differently.
DECL_NODE_KINDS: frozenset[str] = frozenset({"source_decl"}) | _TYPE_ENTITY_KINDS

#: Node visibilities that put an entity *on* the public source surface. Mirrors
#: ``source_link._is_public`` (which the L5 graph's ``visibility`` attr is
#: derived from): ``generated`` means a generated header **under the public
#: roots** -- a public, consumer-visible entity -- so it is NOT an internal dependency.
PUBLIC_VISIBILITIES: frozenset[str] = frozenset({"public_header", "generated"})

#: Node visibilities that make an entity *internal* (not public surface): a
#: project-private header or an implementation ("source") file. System headers
#: are third-party (excluded), and ``generated`` is public (above).
INTERNAL_VISIBILITIES: frozenset[str] = frozenset({"private_header", "source"})

#: Visibilities that carry no provenance. The built-in call/type-graph
#: extractors create dependency-target nodes with **no** ``visibility`` attr
#: when the target isn't part of the linked L4 surface. Such a node is
#: internal *only when the project also declares it* (``decl_to_file``) or the
#: extractor marked it ``defined_in_project`` -- caller/reference presence
#: alone is unsound (a third-party header-inline symbol whose body is reached
#: also appears as a dependency target), so a bare node with no project
#: provenance is treated as a third-party/system target and not flagged.
UNANNOTATED_VISIBILITIES: frozenset[str] = frozenset({"", "unknown"})

#: Mangled-name prefixes / substrings that mark a standard-library or
#: compiler-internal decl. The call/type graphs resolve targets into ``std::``/
#: ``__gnu_cxx``/cxxabi helpers, which carry no visibility either; without this
#: an unannotated stdlib target would be mis-read as a project-internal
#: dependency and a public API merely using ``std::`` would light up. Mirrors
#: the stdlib/compiler filtering the dumper already applies to exported
#: symbols.
_SYSTEM_NAME_PREFIXES = (
    "_ZSt",
    "_ZNSt",
    "_ZNKSt",
    "_ZNSa",
    "_ZN9__gnu_cxx",
    "_ZNK9__gnu_cxx",
    "_ZN6__cxxabiv",
    "_Znw",
    "_Zna",
    "_Zdl",
    "_Zda",
    "__",
)
_SYSTEM_SCOPES = ("std::", "__gnu_cxx::", "__cxxabiv")
_TEMPLATE_ARGS_RE = re.compile(r"<[^<>]*>")


def owning_name(name: str) -> str:
    """The entity part of a demangled or qualified spelling: template
    arguments, parameter list, return type and a leading ``::`` removed, so
    ``std::string mylib::f(std::vector<int>)`` -> ``mylib::f``."""
    prev = None
    while prev != name:
        prev, name = name, _TEMPLATE_ARGS_RE.sub("", name)
    name = name.split("(", 1)[0].strip()
    if " " in name:
        name = name.rsplit(" ", 1)[1]
    return name.lstrip("*&").removeprefix("::")


def is_stdlib_owned_name(name: str) -> bool:
    """Whether the entity *name* spells is owned by the standard library or
    compiler runtime (``std::``, ``__gnu_cxx::``, ``__cxxabiv1::``).

    Ownership, not mention: ``mylib::Wrapper<std::string>`` and
    ``mylib::f(std::string)`` are the project's own entities. The one rule
    ``looks_like_system_name`` and ``source_link``'s stdlib-export
    classification share.
    """
    return owning_name(name).startswith(_SYSTEM_SCOPES)


def looks_like_system_name(name: str) -> bool:
    """Whether *name* is a standard-library / compiler-internal decl spelling."""
    if name.startswith("_Z") and name.startswith(_SYSTEM_NAME_PREFIXES):
        return True
    # Reserved identifiers (``__foo``) and stdlib scopes, judged on the entity
    # itself rather than on a return type or argument it mentions.
    return owning_name(name).startswith(("__", *_SYSTEM_SCOPES))


def decl_declaring_files(graph: SourceGraphSummary) -> dict[str, str]:
    """Map each decl/type id to its declaring file via ``SOURCE_DECLARES`` edges.

    A declaration redeclared in several headers maps to the smallest of
    :func:`decl_declaring_file_sets`' labels, never to whichever edge the
    graph happens to list first.
    """
    return {d: files[0] for d, files in decl_declaring_file_sets(graph).items()}


def decl_declaring_file_sets(
    graph: SourceGraphSummary, decl_ids: AbstractSet[str] | None = None
) -> dict[str, tuple[str, ...]]:
    """Every declaring-header label of each decl/type id, sorted.

    A declaration redeclared in several headers has one ``SOURCE_DECLARES``
    edge per header. Edge order is not a fact about the declaration: picking
    the first (or last) edge made the declaring file -- and with it graph
    reconciliation's unchanged-vs-moved outcome -- vary between runs over
    identical inputs. *decl_ids*, when given, restricts the result to those
    ids; each restricted entry equals the unrestricted one.
    """
    node_by_id = {n.id: n for n in graph.nodes}
    found: dict[str, set[str]] = {}
    for e in graph.edges:
        if e.kind != "SOURCE_DECLARES":
            continue
        if decl_ids is not None and e.dst not in decl_ids:
            continue
        header = node_by_id.get(e.src)
        if header is not None and header.label:
            found.setdefault(e.dst, set()).add(str(header.label))
    return {d: tuple(sorted(files)) for d, files in found.items()}


def representative_declaring_files(
    old_files: tuple[str, ...], new_files: tuple[str, ...]
) -> tuple[str, str]:
    """One declaring file per side of an old/new pair, independent of order.

    A file both sides declare the entity in is shared evidence that it did
    not move, so the smallest shared file represents both sides; otherwise
    each side's smallest file stands for it. ``""`` for a side with no
    declaring-file evidence at all.
    """
    shared = sorted(set(old_files) & set(new_files))
    if shared:
        return shared[0], shared[0]
    return (min(old_files) if old_files else ""), (min(new_files) if new_files else "")


def is_public_dependency_node(
    node_id: str, node_by_id: dict[str, GraphNode], exported_decls: set[str]
) -> bool:
    """Whether *node_id* is public: exported-symbol-mapped or public-header visible.

    Shared with ``cross_source_checks.py``'s ``_is_public_decl`` (ADR-041 P0 slice 2).
    Deliberately does not consider whether the node's own body is compiled
    into consumer code (see :func:`is_consumer_compiled_public_entry`) -- an
    exported-or-header-visible declaration is exactly the "public API
    surface" question ``cross_source_checks.py``'s advisory
    ``public_to_internal_dependency`` check (RISK-only, never gates
    suppression) wants to ask, regardless of where the declaration's body
    lives.
    """
    if node_id in exported_decls:
        return True
    node = node_by_id.get(node_id)
    if node is None or node.kind not in DECL_NODE_KINDS:
        return False
    return str(node.attrs.get("visibility", "")) in PUBLIC_VISIBILITIES


def is_consumer_compiled_public_entry(
    node_id: str, node_by_id: dict[str, GraphNode], exported_decls: set[str]
) -> bool:
    """Whether *node_id* is a public entry whose own body is compiled into
    consumer binaries -- the correct "entry" set for a *call-graph*
    reachability walk (Codex review, fresh evidence).

    :func:`is_public_dependency_node` alone over-reaches here: an ordinary,
    out-of-line exported function (e.g. ``api()`` defined in a ``.cpp``
    file) is public, but its *body* -- and therefore its own internal calls,
    e.g. to ``ns::detail::helper()`` -- is compiled into the **library's**
    binary only, never into any consumer's. A consumer links against
    ``api()``'s exported symbol alone; it never sees, references, or
    embeds ``helper()``. So walking the call graph from *every* exported
    function (as :func:`is_public_dependency_node` does) treats an ordinary
    internal implementation-detail call as if it were public-reachable,
    which either manufactures a spurious "still reachable" narrative on a
    genuinely safe-to-suppress internal change, or (via
    ``post_processing.MarkReachability``) blocks a broad internal-namespace
    suppression rule from ever applying to the common case -- most
    functions in most libraries are ordinary, out-of-line, non-template.

    The real criterion is whether the entry's own body is emitted into
    every including translation unit -- true for inline functions/methods
    and templates, false for an ordinary out-of-line definition -- captured
    by ``GraphNode.attrs["consumer_compiled_body"]``
    (:func:`build_source_graph`). A node without that attr at all defaults
    permissively to ``True`` -- matching the header-graph/type-node/generic
    case, where no signal either way is available -- **except** a node whose
    ``provenance`` is one of :data:`_NO_CONSUMER_COMPILED_SIGNAL_PROVENANCES`
    (Codex review, fresh evidence): ``augment_graph_with_calls``
    (``call_graph.py``) stamps its own fallback tag on a node it creates for
    a caller/callee identity with no other declaration node backing it -- a
    real, build-integrated project function reached only through the call
    graph itself, whose out-of-line body is not necessarily
    consumer-compiled. An inline public ``wrap()`` calling an ordinary
    out-of-line project function ``helper_a()`` (this fallback shape) which
    itself calls an internal ``ns::detail::helper()`` must stop expanding
    *at* ``helper_a()`` -- treating "no signal" as "safe" for this one node
    shape would silently reintroduce the exact over-reach this predicate
    exists to reject. ``graph_backends.py``'s Kythe/CodeQL ingestion
    (``ingest_kythe_entries``/``ingest_codeql_call_results``) creates the
    identical shape for an external-indexer edge: a bare ``source_decl``
    node stamped with provenance ``"kythe"``/``"codeql"`` and no
    ``consumer_compiled_body`` attr at all, since neither export format says
    whether the referenced declaration's body is inline/template -- an
    imported Kythe/CodeQL call chain through an ordinary out-of-line
    intermediate helper must stop there too, for the same reason.
    """
    if not is_public_dependency_node(node_id, node_by_id, exported_decls):
        return False
    return is_consumer_compiled_node(node_id, node_by_id)


#: ``provenance`` tag ``augment_graph_with_calls`` (``call_graph.py``) stamps on a fallback
#: node it creates for a caller/callee identity with no other declaration node backing it --
#: the one node shape known to lack a ``consumer_compiled_body`` attr while still representing
#: a genuine, build-integrated (out-of-line, not-necessarily-consumer-compiled) project
#: declaration, as opposed to "no signal available" (header-graph/type nodes, synthetic test
#: fixtures, ...) which stays permissive by default. Mirrored as a literal string rather than
#: imported from ``call_graph.py`` to avoid coupling this module to that one's own constant.
_CALL_GRAPH_FALLBACK_PROVENANCE = "call_graph"

#: Same shape as :data:`_CALL_GRAPH_FALLBACK_PROVENANCE`, for external
#: indexer backends (Codex review, fresh evidence): ``graph_backends.py``'s
#: ``ingest_kythe_entries``/``ingest_codeql_call_results``/
#: ``ingest_codeql_extends_results`` stamp exactly these two provenance
#: strings on a bare ``source_decl``/``record_type`` node with no
#: ``consumer_compiled_body`` attr -- Kythe entries and CodeQL query results
#: carry cross-reference edges only, never whether the referenced
#: declaration's body is inline/template, so an attr-less node reached only
#: through one of these backends is exactly as unproven as the call-graph
#: fallback shape and must not be treated as a safe stopping point by
#: default either.
_NO_CONSUMER_COMPILED_SIGNAL_PROVENANCES = frozenset(
    {
        _CALL_GRAPH_FALLBACK_PROVENANCE,
        "kythe",
        "codeql",
    }
)


def is_consumer_compiled_node(node_id: str, node_by_id: dict[str, GraphNode]) -> bool:
    """Whether *node_id*'s own body is compiled into consumer code, independent
    of whether it also qualifies as a *public* entry (see
    :func:`is_consumer_compiled_public_entry` for that combined check) -- the
    predicate a call-graph *traversal* needs at every intermediate node, not
    just at the entries it starts from (Codex review, fresh evidence: see
    :func:`is_consumer_compiled_public_entry`'s docstring for the fallback-node
    shapes this conservative exception protects against).
    """
    node = node_by_id.get(node_id)
    if node is None:
        return True
    if "consumer_compiled_body" in node.attrs:
        return bool(node.attrs["consumer_compiled_body"])
    return node.provenance not in _NO_CONSUMER_COMPILED_SIGNAL_PROVENANCES


#: Source-file suffixes (not headers): an internal-linkage entity defined in
#: one of these belongs to exactly one translation unit.
_TU_SOURCE_SUFFIXES = frozenset(
    {".c", ".cc", ".cpp", ".cxx", ".c++", ".cp", ".C", ".m", ".mm", ".cu"}
)


def is_tu_local_file(path: str) -> bool:
    """Whether *path* is a translation-unit source file, not a header."""
    dot = path.rfind(".")
    if dot < 0 or "/" in path[dot:]:
        return False
    suffix = path[dot:]
    return suffix in _TU_SOURCE_SUFFIXES or suffix.lower() in _TU_SOURCE_SUFFIXES


def itanium_has_internal_linkage(mangled: str) -> bool:
    """Whether an Itanium-mangled name encodes internal linkage.

    Two spellings: an anonymous namespace component (``_GLOBAL__N_``), and the
    ``L`` prefix the ABI puts before the unqualified name of a ``static``
    namespace-scope entity (``_ZL10cache_head``, ``_ZN2uiL10cache_headE``).
    Anything not starting ``_Z`` (C names, plain spellings) is ``False``:
    no linkage evidence, not proof of external linkage.
    """
    if not mangled.startswith("_Z"):
        return False
    if "_GLOBAL__N_" in mangled:
        return True
    i = 2
    nested = mangled.startswith("_ZN")
    if nested:
        i = 3
        while i < len(mangled) and mangled[i] in "rVKRO":
            i += 1
    while i < len(mangled):
        ch = mangled[i]
        if ch == "L" and i + 1 < len(mangled) and mangled[i + 1].isdigit():
            return True
        if not ch.isdigit() or not nested and i > 2:
            return False
        j = i
        while j < len(mangled) and mangled[j].isdigit():
            j += 1
        i = j + int(mangled[i:j])
    return False


def is_tu_local_node(node: GraphNode) -> bool:
    """Whether *node* is TU-local: internal linkage, defined in a source file.

    An entity in an anonymous namespace or declared ``static`` at file scope in
    a ``.cpp`` is private to that one translation unit; no other TU (and no
    consumer) can name it, so it is the defining function's own
    implementation, not a separately changeable internal component. Linkage
    evidence is the extractor's ``tu_local`` marker or an internal-linkage
    mangled identity; the defining file must be a source file, since an
    internal-linkage entity in a header is compiled into every includer.
    """
    def_file = str(node.attrs.get("def_file", ""))
    if not def_file or not is_tu_local_file(def_file):
        return False
    if node.attrs.get("tu_local"):
        return True
    ident = node.id.split("://", 1)[-1]
    return itanium_has_internal_linkage(ident)


def is_internal_dependency_node(
    node_id: str,
    node_by_id: dict[str, GraphNode],
    exported_decls: set[str],
    decl_to_file: dict[str, str],
) -> bool:
    """Whether *node_id* is a project-internal decl/type consumers cannot see.

    "Not declared by a public header" alone is not internal -- a third-party or
    standard-library type used as a field/parameter type is *also* not
    declared by any project header, and must not be conflated with a genuinely
    private project entity (ADR-041 P0 slice 2, fourth Codex review). Requires
    positive evidence instead: an explicit ``private_header``/``source``
    visibility, or -- for an unannotated node -- project-file provenance
    (``decl_to_file``/``defined_in_project``) plus a non-system-looking name.
    Shared with ``cross_source_checks.py``'s ``_is_internal_decl`` (same algorithm, same
    source of truth) so the intra-version and inter-version checks classify a
    node identically.
    """
    node = node_by_id.get(node_id)
    if node is None or node.kind not in DECL_NODE_KINDS:
        return False
    if node_id in exported_decls:
        return False
    if is_tu_local_node(node):
        return False
    vis = str(node.attrs.get("visibility", ""))
    if vis in INTERNAL_VISIBILITIES:
        return True
    if vis in UNANNOTATED_VISIBILITIES:
        has_provenance = node_id in decl_to_file or bool(
            node.attrs.get("defined_in_project")
        )
        if not has_provenance:
            return False
        return not looks_like_system_name(node.label or "")
    return False


def defining_members(graph: SourceGraphSummary, symbol: str) -> list[tuple[str, str]]:
    """``(archive label, member name)`` for every archive member *graph* records
    as defining *symbol* — the localization read view
    ("``cache_dispatch.o`` in ``libinternal_dispatch.a``").

    Returns every match rather than one: an archive set may genuinely define
    a symbol in more than one member, and picking one would be a guess.
    Empty when the pass never ran, the archive wasn't readable, or the
    symbol isn't index-backed — an absence of evidence, which a caller must
    not render as "defined nowhere".
    """
    target = _symbol_node_id(symbol)
    by_id = {n.id: n for n in graph.nodes}
    out: list[tuple[str, str]] = []
    for edge in graph.edges:
        if edge.kind != "OBJECT_DEFINES_SYMBOL" or edge.dst != target:
            continue
        member = by_id.get(edge.src)
        if member is None:
            continue
        archive = str((member.resolved or member.attrs).get("archive", ""))
        out.append((archive, member.label or ""))
    return sorted(set(out))


def label_map(graph: SourceGraphSummary) -> dict[str, str]:
    """Node id -> display label, falling back to the id for an unlabeled node."""
    return {n.id: (n.label or n.id) for n in graph.nodes}


def kind_map(graph: SourceGraphSummary) -> dict[str, str]:
    """Node id -> node kind."""
    return {n.id: n.kind for n in graph.nodes}


def format_dependency_path(
    graph: SourceGraphSummary,
    path: list[GraphEdge],
    *,
    labels: Mapping[str, str] | None = None,
) -> str:
    """Render a dependency path (a list of graph edges) as a human-readable chain.

    E.g. ``pub() --[DECL_CALLS_DECL]--> helper() --[DECL_HAS_TYPE]--> detail::Impl``.
    Returns ``""`` for an empty path (entry == target).
    """
    if not path:
        return ""
    if labels is None:
        labels = label_map(graph)
    parts = [labels.get(path[0].src, path[0].src)]
    for e in path:
        parts.append(f"--[{e.kind}]--> {labels.get(e.dst, e.dst)}")
    return " ".join(parts)
