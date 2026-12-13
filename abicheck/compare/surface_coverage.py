# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Which surface differences a set of findings explains (ADR-096 D2, slice S2).

``compare/surface_delta.py`` records every surface difference; this module
decides, for each one, whether some finding accounts for it, and by which
rule. A difference no rule explains is the residual ADR-096 D3 reports.

Rules, tried in order (the first that matches is recorded):

``named``
    A finding names an entity on the difference's identity chain (its
    mangled name, qualified name or leaf name).
``owner``
    A finding *about a record* (catalog entity ``type``) names the record
    that owns the difference's entity: a
    member function (``_ZN6Widget7recolorEv`` -> ``Widget``), a constructor
    or destructor placeholder, or class metadata (``_ZTV``/``_ZTI``/
    ``_ZTS``/``_ZTT``). A record finding (added, removed, layout, vtable)
    accounts for its members and the metadata emitted for it. Owners come
    from ``model``'s structural Itanium parsers; a symbol they cannot read
    (thunks, for one) gets no owner rather than a guessed one.
``kind_field``
    A finding's kind is declared to cover a field that carries no entity
    name (a whole ``elf.needed`` list), matched component by component. :data:`KIND_FIELD_COVERAGE` holds
    those declarations until ADR-096 moves them onto ``ChangeKindMeta``.

A difference no rule explains is then checked against the detectors' own
scope and is **out of scope** (rule ``scope``, with its
:data:`SCOPE_REASONS` entry) when it is about a type or typedef that
:func:`is_non_abi_surface_type` says is never the library's surface
(stdlib/runtime namespaces, compiler-internal and anonymous names), or is a
``typedef_abi_facts`` entry for an alias neither side declares in its
typedef surface (the fact table is recorded unfiltered; such an alias is
observable only through declarations that use it, which have their own
findings). A weak ELF symbol of a stdlib/runtime class template
instantiated over the library's types (``std::shared_ptr<impl>``) is out of
scope for the same reason: vague linkage, re-emitted by every consumer. A
header-extension fact collected on one side only and empty there is an
evidence-state change, not an entity change. Each is a disposition, not an explanation: it is
counted apart from both the explained and the residual, so a deliberate
exclusion stays visible and never masks a coverage gap (ADR-067's
record-before-disposing; ADR-096 D3 turns it into a finding later).

The standalone residual audit and ABIForge diagnostics use these rules
through the comparison workflow (ADR-096).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from abicheck.compare.naming_conventions import TYPEDEF_VERSION_STAMP
from abicheck.compare.surface_decl_scope import (
    is_deprecation_message_change,
    is_hidden_unexported_declaration,
    is_unemitted_inline_instantiation,
)
from abicheck.compare.surface_delta import SurfaceDifference, entity_names
from abicheck.compare.surface_names import (
    NameKey,
    key_matches,
    keys_of,
    name_key,
    strip_return_type,
)
from abicheck.compare.surface_reparam import is_reparam_successor, reparam_signatures
from abicheck.compare.surface_typedef_scope import (
    is_bare_typedef_index_collision,
    library_typedef_leaves,
)
from abicheck.demangle import demangle
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.dimensions import ChangeEntity
from abicheck.model.cxx_artifact_symbols import cxx_class_artifact_kind
from abicheck.model.elf_facts import BENIGN_OSABI
from abicheck.model.export_entity_name import entity_name_components
from abicheck.model.identity import EntityKind
from abicheck.model.owner_recovery import itanium_class_metadata_owner
from abicheck.model.symbol_ownership import owning_scope_components
from abicheck.model.synthetic_key import is_synthetic_dtor_key, synthetic_ctor_owner
from abicheck.name_classification import is_non_abi_surface_type

#: Why a ``scope`` difference is not a coverage gap, by cause.
SCOPE_REASONS: Mapping[str, str] = {
    "outside_public_surface": (
        "type or enum the policy layer's public-surface closure does not reach "
        "on either side (declared in a header but taken, returned or embedded "
        "by no public declaration); public-surface scoping excludes it"
    ),
    "non_abi_type": (
        "type outside the library's own ABI surface (stdlib/runtime namespace, "
        "compiler-internal or anonymous name); the type and typedef detectors "
        "exclude it with the same predicate"
    ),
    "undeclared_typedef_fact": (
        "ABI fact or header origin recorded for a typedef neither side "
        "declares in its typedef "
        "surface; the alias is reachable only through the declarations that "
        "use it, which carry their own findings"
    ),
    "dependency_template_instantiation": (
        "added or removed weak (vague-linkage) ELF symbol whose owning class "
        "is a stdlib/runtime class template instantiation, e.g. "
        "std::shared_ptr<impl>; "
        "every consumer that uses the template emits its own copy, so the "
        "symbol is the dependency's code, not this library's surface"
    ),
    "benign_elf_osabi": (
        "the ELF OS/ABI byte moved between values interchangeable on Linux "
        "(SYSV/NONE and GNU/LINUX): the GNU toolchain stamps GNU as a side "
        "effect of any GNU extension, and the platform detector deliberately "
        "reports no change for it"
    ),
    "specialization_not_instantiated": (
        "a class-template specialization the new header merely stopped "
        "instantiating while the template is still declared; it is not a "
        "removed type (compare/template_instance_absence), and an export the "
        "binary lost has its own finding"
    ),
    "hidden_unexported_declaration": (
        "a function or variable added or removed whose declaration the header "
        "backend resolved to hidden visibility, with no export in the binary "
        "and no public-contract evidence (an internal or dependency header's "
        "declaration); the symbol detectors report neither side of it"
    ),
    "bare_typedef_index_collision": (
        "an entry of a typedef index keyed by the bare alias name (typedefs, "
        "typedef_origins) whose name no library typedef in the qualified "
        "index changed: the bare key merges same-named aliases, most of them "
        "standard-library member typedefs, so the entry moved with one of "
        "those and no library alias changed"
    ),
    "inline_instantiation_not_emitted": (
        "an inline, unexported instance of a template (a function template's "
        "or a class template specialization's member) whose object code the "
        "library stopped or started emitting; every consumer that uses it "
        "emits its own copy, and the template is compared as a declaration"
    ),
    "deprecation_message_only": (
        "a declaration deprecated on both sides whose deprecation message "
        "text changed; the deprecation state the deprecation detectors read "
        "is the same"
    ),
    "evidence_collection_changed": (
        "a header-extension fact is collected on one side only, with no "
        "entries on the side that holds it, or a list of the entities a fact "
        "went unobserved for changed; the producer started or stopped "
        "observing the fact, and no entity's value changed"
    ),
}

#: The ``kind:`` prefixes ``surface_delta`` puts on an entity-id label.
_ENTITY_KINDS = frozenset(kind.value for kind in EntityKind)

#: ``declarations`` maps keyed by a typedef's (qualified) name, as the field
#: path prefix that precedes the name.
_TYPEDEF_NAME_MAPS = (
    "typedefs",
    "typedefs_qualified",
    "typedef_abi_facts",
    "typedef_entity_ids",
    "extensions.abicheck.typedef_origins",
)

#: Typedef indexes recorded for every alias the extractor saw, unfiltered
#: by the library's declared typedef surface.
_UNFILTERED_TYPEDEF_INDEXES = frozenset(
    {"typedef_abi_facts", "extensions.abicheck.typedef_origins"}
)


#: Header-extension maps keyed by a record's qualified name.
_RECORD_NAME_MAPS = (
    "extensions.abicheck.record_call_traits",
    "extensions.abicheck.binary_purity.records",
    "extensions.abicheck.binary_purity.unobserved",
)


def _name_map_entry(
    diff: SurfaceDifference, families: tuple[str, ...]
) -> tuple[str, str] | None:
    """``(map, entity name)`` when *diff* is an entry of one of *families*."""
    if diff.entity != ("declarations",) or not diff.field_path:
        return None
    for family in families:
        prefix = family + "."
        if diff.field_path[: len(prefix)] == prefix:
            name = diff.field_path[len(prefix) :].split(".", 1)[0]
            return (family, name) if name else None
    return None


def _typedef_map_entry(diff: SurfaceDifference) -> tuple[str, str] | None:
    """``(map, typedef name)`` when *diff* is an entry of a typedef-name map."""
    return _name_map_entry(diff, _TYPEDEF_NAME_MAPS)


#: Kind -> the ``(section, field path)`` locations it explains, for
#: differences that carry no entity name. A location covers itself and every
#: field below it. Every entry is a field the kind's detector reads.
KIND_FIELD_COVERAGE: Mapping[str, tuple[tuple[str, str], ...]] = {
    "soname_changed": (("binary", "elf.soname"),),
    "needed_added": (("binary", "elf.needed"),),
    "needed_removed": (("binary", "elf.needed"),),
    "needed_order_changed": (("binary", "elf.needed"),),
    "symbol_version_required_added": (("binary", "elf.versions_required"),),
    "symbol_version_required_added_compat": (("binary", "elf.versions_required"),),
    "symbol_version_required_removed": (("binary", "elf.versions_required"),),
    "runtime_floor_raised": (("binary", "elf.versions_required"),),
    "imported_symbol_added": (("binary", "elf.imports"),),
    "imported_symbol_removed": (("binary", "elf.imports"),),
    "rpath_changed": (("binary", "elf.rpath"),),
    "runpath_changed": (("binary", "elf.runpath"),),
    "rpath_type_changed": (("binary", "elf.rpath"), ("binary", "elf.runpath")),
    # The batch finding names no entity; what it changes is every moved
    # record's qualified spelling.
    "inline_namespace_moved": (
        ("types", "types.qualified_name"),
        ("types", "types.qualified_name_fact.value"),
    ),
}

#: Kinds whose batch finding explains a field only when the change is a
#: respelling of the same entity (``_is_scope_respelling``), never a fact's
#: status or an unrelated value in the same field.
_RESPELLING_KINDS = frozenset({"inline_namespace_moved"})


@dataclass(frozen=True)
class Coverage:
    """How one surface difference is explained, or that it is not."""

    difference: SurfaceDifference
    rule: str | None  # "named" | "owner" | "kind_field" | "scope" | None
    scope_reason: str | None = None  # a SCOPE_REASONS key when rule == "scope"

    @property
    def explained(self) -> bool:
        return self.rule is not None and self.rule != "scope"

    @property
    def out_of_scope(self) -> bool:
        return self.rule == "scope"

    @property
    def residual(self) -> bool:
        return self.rule is None


def record_finding_names(changes: Iterable[Any]) -> frozenset[str]:
    """Names of the findings about a record (catalog entity ``type``).

    Only these may explain a difference through the record that owns it: a
    removed C function that happens to be called ``Widget`` says nothing
    about ``api::Widget``'s members.
    """
    records = [
        c for c in changes if REGISTRY.entity_for(_kind_value(c)) is ChangeEntity.TYPE
    ]
    return finding_names(records)


def _kind_value(change: Any) -> str:
    return str(getattr(change.kind, "value", change.kind))


def finding_names(changes: Iterable[Any]) -> frozenset[str]:
    """Every name a set of findings refers to an entity by.

    A qualified name is kept as spelled: ``a::Widget`` must not explain a
    difference in ``b::Widget``. Only a name the finding itself gives
    without scope matches any entity of that leaf name, because the
    finding carries nothing to tell those entities apart.
    """
    return _finding_name_sets(changes)[0]


def _finding_name_sets(
    changes: Iterable[Any],
) -> tuple[frozenset[str], frozenset[str]]:
    """``(names, exact-only spellings)`` of a set of findings.

    ``symbol`` and ``qualified_name`` spell one subject: when one is a less
    qualified form of the other, the shorter spelling would match any scope
    by name key, so it is kept only for an exact label match (an extern-C
    ``dispatch`` still names the ELF symbol ``dispatch``). ``caused_by_type``
    and every ``affected_symbols`` entry name entities of their own and are
    all kept.
    """
    names: set[str] = set()
    exact: set[str] = set()
    for c in changes:
        subject = [str(v) for v in (c.symbol, getattr(c, "qualified_name", None)) if v]
        kept = _most_qualified(subject)
        names.update(kept)
        exact.update(s for s in subject if s not in kept)
        names.update(
            str(v) for v in (c.caused_by_type, *(c.affected_symbols or ())) if v
        )
    return frozenset(names), frozenset(exact - names)


def _most_qualified(spellings: list[str]) -> list[str]:
    """*spellings* without one whose key is a proper suffix of another's.

    A finding that gives both ``Widget`` and ``a::Widget`` names
    ``a::Widget``; its bare spelling must not also explain ``b::Widget``.
    """
    keys = {s: name_key(s) for s in spellings}
    longer = [k for k in keys.values() if k]
    return [
        s
        for s, k in keys.items()
        if not any(len(o) > len(k) and o[len(o) - len(k) :] == k for o in longer)
    ]


def _owner_of(label: str) -> str | None:
    """The record that owns the entity *label* names, or ``None``."""
    owner = synthetic_ctor_owner(label)
    if owner:
        return owner
    if is_synthetic_dtor_key(label):
        return label[1:].split("(", 1)[0] or None
    metadata = itanium_class_metadata_owner(label)
    if metadata:
        return metadata
    # The declared name keeps a template owner's arguments
    # (``ns::box<float>``); the structural scope reader spells it raw.
    declared = _demangled_key(label)
    if len(declared) > 1:
        return "::".join(declared[:-1])
    scope = owning_scope_components(label)
    if scope:
        return "::".join(scope)
    return _thunk_owner(label)


def _thunk_owner(label: str) -> str | None:
    """The class a ``_ZTh``/``_ZTv``/``_ZTc`` thunk adjusts into, or ``None``.

    The thunk's operand is the target member's encoding, which
    :func:`entity_name_components` peels structurally; its scope is the
    owning class. A template-specialization owner stays ``None``, as in
    :func:`itanium_class_metadata_owner`, because no finding names the
    specialization by its bare spelling.
    """
    if cxx_class_artifact_kind(label) != "thunk":
        return None
    name = entity_name_components(label)
    if name is None or not name.nested or len(name.components) < 2:
        return None
    owner = name.components[:-1]
    if any(pos < len(owner) for pos in name.template_positions):
        return None
    return "::".join(owner)


def owner_names(diff: SurfaceDifference) -> frozenset[str]:
    """Names of the records owning *diff*'s entities, as spelled."""
    path_parts = [p for p in diff.field_path.split(".") if p] if diff.field_path else []
    # A name-keyed map (``elf_rtti_access._ZTI6Circle``) puts the entity in
    # the field path.
    labels = (*diff.entity[2:], *path_parts)
    owners = {o for o in (_owner_of(label) for label in labels) if o}
    return frozenset(owners | _generated_member_owner_spellings(diff, owners))


def _family(name: str) -> str:
    key = name_key(name)
    return key[-1].split("<", 1)[0] if key else ""


def _generated_member_owner_spellings(
    diff: SurfaceDifference, owners: Collection[str]
) -> set[str]:
    """The header spelling of a compiler-generated member's owner.

    The demangled owner spells template arguments as the mangler does
    (inline namespaces, defaulted trailing arguments, ``char const*``); a
    finding spells them as the header does. A generated copy/move member's
    parameter is its own class, recorded in the header's spelling, so a
    parameter type of the same template family as the demangled owner is
    the same record spelled the finding's way.
    """
    if diff.field_path or not owners:
        return set()
    record = diff.new if diff.old is None else diff.old
    if (
        not isinstance(record, Mapping)
        or record.get("is_compiler_generated") is not True
    ):
        return set()
    families = {_family(o) for o in owners} - {""}
    spellings: set[str] = set()
    for param in record.get("params") or ():
        if not isinstance(param, Mapping):
            continue
        fact = param.get("type_identities_fact")
        values = fact.get("value") if isinstance(fact, Mapping) else None
        for identity in values or ():
            if isinstance(identity, str) and _family(identity) in families:
                spellings.add(identity)
    return spellings


def _bare_label(label: str) -> str:
    kind, sep, rest = label.partition(":")
    return rest if sep and kind and rest and rest[0] != ":" else label


def _label_key(label: str) -> NameKey:
    if is_synthetic_dtor_key(label):
        key = name_key(label[1:])
        return (*key[:-1], "~" + key[-1]) if key else ()
    return name_key(_bare_label(label))


def _demangled_key(label: str) -> NameKey:
    """The declared name of an Itanium-mangled entity label, or ``()``.

    A finding often names a function or variable as declared
    (``audio::kMaxChannels``) where the difference is keyed by its symbol
    (``_ZN5audioL12kMaxChannelsE``). Class artifacts (vtable, typeinfo,
    thunks) demangle to prose; their owner rule covers them.
    """
    if cxx_class_artifact_kind(label) is not None:
        return ()
    text = demangle(label)
    return name_key(strip_return_type(text)) if text and text != label else ()


#: Fields whose value is a type spelling: a finding about that type (a
#: removed typedef the declaration used) explains the spelling change.
_TYPE_SPELLING_FIELDS = frozenset({"type", "return_type"})


def _type_spelling_keys(diff: SurfaceDifference) -> frozenset[NameKey]:
    if diff.field_path.rsplit(".", 1)[-1] not in _TYPE_SPELLING_FIELDS:
        return frozenset()
    return keys_of(v for v in (diff.old, diff.new) if isinstance(v, str) and v)


def entity_keys(diff: SurfaceDifference) -> frozenset[NameKey]:
    """Name keys of *diff*'s entity chain and name-keyed path entries.

    A member below a record composes with it (``enum:Color`` / ``members``
    / ``BLUE`` gives ``Color::BLUE``), so a finding that names the member
    relative to its record matches it.
    """
    keys: set[NameKey] = set()
    chain: NameKey = ()
    # entity = (section, family, label, family, label, ...)
    for label in diff.entity[2::2]:
        key = _label_key(label)
        if not key:
            continue
        keys.add(key)
        chain = (*chain, key[-1]) if chain and len(key) == 1 else key
        keys.add(chain)
        demangled = _demangled_key(label)
        if demangled:
            keys.add(demangled)
    path_parts = [p for p in diff.field_path.split(".") if p] if diff.field_path else []
    keys.update(k for k in (_label_key(p) for p in path_parts) if k)
    return frozenset(keys)


def finding_keys(changes: Iterable[Any]) -> frozenset[NameKey]:
    """Name keys of every name a set of findings uses (see ``surface_names``)."""
    return keys_of(finding_names(changes))


def _field_components(diff: SurfaceDifference) -> list[str]:
    """The difference's location below its section, one key per component."""
    parts: list[str] = []
    for piece in (*diff.entity[1:2], diff.field_path):
        parts.extend(p for p in piece.split(".") if p)
    return parts


def _is_scope_respelling(diff: SurfaceDifference) -> bool:
    """Old and new spell the same leaf name in different scopes."""
    if not (isinstance(diff.old, str) and isinstance(diff.new, str)):
        return False
    old, new = name_key(diff.old), name_key(diff.new)
    return bool(old) and bool(new) and old != new and old[-1] == new[-1]


def _kind_covers(kinds: frozenset[str], diff: SurfaceDifference) -> bool:
    location = _field_components(diff)
    for kind in kinds:
        if kind in _RESPELLING_KINDS and not _is_scope_respelling(diff):
            continue
        for section, field in KIND_FIELD_COVERAGE.get(kind, ()):
            covered = field.split(".")
            if diff.section == section and location[: len(covered)] == covered:
                return True
    return False


def scope_subject(diff: SurfaceDifference) -> str | None:
    """The type or typedef name *diff* is about, or ``None`` for any other
    entity: a ``types`` record's label, or the key of a typedef-name map."""
    if diff.section == "types" and len(diff.entity) > 2:
        # ``kind:scope::leaf`` (surface_delta's entity-id label) or a bare name.
        label = diff.entity[2]
        kind, sep, rest = label.partition(":")
        return rest if sep and rest and kind in _ENTITY_KINDS else label
    if diff.entity[:2] == ("declarations", "enums") and len(diff.entity) > 2:
        kind, sep, rest = diff.entity[2].partition(":")
        return rest if sep and rest and kind in _ENTITY_KINDS else diff.entity[2]
    entry = _typedef_map_entry(diff) or _name_map_entry(diff, _RECORD_NAME_MAPS)
    return entry[1] if entry else None


def _is_weak_dependency_instantiation(
    diff: SurfaceDifference, *, exclude_stdlib_namespaces: bool
) -> bool:
    """A weak ELF symbol whose owning class template is a non-ABI type."""
    if diff.entity[:2] != ("binary", "elf.symbols") or len(diff.entity) < 3:
        return False
    sides = [side for side in (diff.old, diff.new) if isinstance(side, Mapping)]
    if not sides or any(side.get("binding") != "weak" for side in sides):
        return False
    name = entity_name_components(diff.entity[2])
    # The owning class is the second component (``std::shared_ptr``) and must
    # carry a template-argument list: a non-template stdlib class such as
    # ``std::exception`` is not an instantiation.
    if name is None or len(name.components) < 2 or 1 not in name.template_positions:
        return False
    owner = "::".join(name.components[:2])
    return is_non_abi_surface_type(
        owner, exclude_stdlib_namespaces=exclude_stdlib_namespaces
    )


#: Header-extension fields that list which entities a fact was *not*
#: observed for: per-entity evidence availability, not an entity's value.
EVIDENCE_AVAILABILITY_EXTENSIONS: frozenset[tuple[str, ...]] = frozenset(
    {("abicheck", "noexcept_unobserved")}
)


def _is_evidence_collection_change(diff: SurfaceDifference) -> bool:
    """Absent ("not collected") against present-but-empty below an extension,
    or a change to an extension that records where a fact went unobserved."""
    if diff.field_path.split(".", 1)[0] != "extensions":
        return False
    path = diff.field_path.split(".")[1:]
    if any(path[: len(ext)] == list(ext) for ext in EVIDENCE_AVAILABILITY_EXTENSIONS):
        return True
    if (diff.old is None) == (diff.new is None):
        return False
    present = diff.new if diff.old is None else diff.old
    return isinstance(present, (Mapping, list)) and not present


def _traits_explained_by_ctor(
    diff: SurfaceDifference, ctor_owner_keys: frozenset[NameKey]
) -> bool:
    """A record's call traits (``record_call_traits``) follow from its
    special members: a finding about one of its constructors explains a
    change in them. Only this record-keyed table, never the record's other
    facts."""
    if not ctor_owner_keys:
        return False
    entry = _name_map_entry(diff, ("extensions.abicheck.record_call_traits",))
    return entry is not None and name_key(entry[1]) in ctor_owner_keys


def _keys_in(name: str | None, keys: frozenset[NameKey]) -> bool:
    return name is not None and name_key(name) in keys


def _is_benign_osabi_change(diff: SurfaceDifference) -> bool:
    return (
        diff.entity == ("binary",)
        and diff.field_path == "elf.osabi"
        and diff.old in BENIGN_OSABI
        and diff.new in BENIGN_OSABI
    )


def _scope_reason(
    diff: SurfaceDifference,
    *,
    exclude_stdlib_namespaces: bool,
    typedef_surface: Collection[str] | None,
    nonpublic_types: Collection[str] | None = None,
    specialization_keys: frozenset[NameKey] = frozenset(),
    nonpublic_keys: frozenset[NameKey] = frozenset(),
    qualified_typedef_leaves: frozenset[str] | None = None,
) -> str | None:
    if _is_weak_dependency_instantiation(
        diff, exclude_stdlib_namespaces=exclude_stdlib_namespaces
    ):
        return "dependency_template_instantiation"
    if _is_evidence_collection_change(diff):
        return "evidence_collection_changed"
    if _is_benign_osabi_change(diff):
        return "benign_elf_osabi"
    if (
        specialization_keys
        and diff.new is None
        and (
            _keys_in(scope_subject(diff), specialization_keys)
            or any(_keys_in(o, specialization_keys) for o in owner_names(diff))
        )
    ):
        return "specialization_not_instantiated"
    if _is_unexported_member_of_nonpublic_record(diff, nonpublic_keys):
        return "outside_public_surface"
    if is_hidden_unexported_declaration(diff):
        return "hidden_unexported_declaration"
    if is_unemitted_inline_instantiation(diff):
        return "inline_instantiation_not_emitted"
    if is_deprecation_message_change(diff):
        return "deprecation_message_only"
    subject = scope_subject(diff)
    if subject is None:
        return None
    if is_non_abi_surface_type(
        subject, exclude_stdlib_namespaces=exclude_stdlib_namespaces
    ):
        return "non_abi_type"
    if (
        typedef_surface is not None
        and (entry := _typedef_map_entry(diff)) is not None
        and entry[0] in _UNFILTERED_TYPEDEF_INDEXES
        and subject not in typedef_surface
    ):
        return "undeclared_typedef_fact"
    if (
        nonpublic_types is not None
        and _typedef_map_entry(diff) is None
        and subject in nonpublic_types
    ):
        return "outside_public_surface"
    entry = _typedef_map_entry(diff)
    if is_bare_typedef_index_collision(entry, qualified_typedef_leaves):
        return "bare_typedef_index_collision"
    return None


def _is_unexported_member_of_nonpublic_record(
    diff: SurfaceDifference, nonpublic_keys: frozenset[NameKey]
) -> bool:
    """A whole function record, not exported, owned by a record the public
    surface reaches on neither side: the member is as private as its owner."""
    if not nonpublic_keys or diff.field_path:
        return False
    if diff.entity[:2] != ("declarations", "functions"):
        return False
    record = diff.new if diff.old is None else diff.old
    if diff.old is not None and diff.new is not None:
        return False
    if not isinstance(record, Mapping):
        return False
    exported = record.get("binary_exported_fact")
    label = diff.entity[2] if len(diff.entity) > 2 else ""
    # A synthetic key names a member that has no symbol of its own.
    synthetic = bool(synthetic_ctor_owner(label)) or is_synthetic_dtor_key(label)
    if not synthetic and not (
        isinstance(exported, Mapping) and exported.get("value") is False
    ):
        return False
    return any(name_key(o) in nonpublic_keys for o in owner_names(diff))


def _sentinel_successors(
    differences: list[SurfaceDifference], changes: list[Any]
) -> frozenset[str]:
    """Added version-stamped typedefs a ``typedef_version_sentinel`` rotation
    already reports -- typedef-map entries only: the finding names only the
    removed sentinel, but the
    rotation it records is both halves -- the same pairing
    ``compare.typedef_additions`` uses to withhold ``typedef_added``."""
    rotated = [
        str(c.symbol)
        for c in changes
        if _kind_value(c) == "typedef_version_sentinel" and c.symbol
    ]
    if not rotated:
        return frozenset()
    out: set[str] = set()
    for diff in differences:
        entry = _typedef_map_entry(diff)
        if entry is None or diff.old is not None:
            continue
        name = entry[1]
        bare = name.rsplit("::", 1)[-1]
        if any(
            TYPEDEF_VERSION_STAMP.confirmed(gone, (gone, frozenset({bare})))
            for gone in rotated
        ):
            out.add(name)
    return frozenset(out)


def classify_coverage(
    differences: Iterable[SurfaceDifference],
    changes: Iterable[Any],
    *,
    exclude_stdlib_namespaces: bool = True,
    typedef_surface: Collection[str] | None = None,
    nonpublic_types: Collection[str] | None = None,
    uninstantiated_specializations: Collection[str] | None = None,
) -> list[Coverage]:
    """Each difference with the first rule that explains it, else ``scope``
    when the detectors exclude its type, else ``None`` (residual).

    *exclude_stdlib_namespaces* is the detectors' own switch: ``False`` when
    the library is the C++ runtime, whose ``std::`` types are its surface.
    *typedef_surface* is every alias either side declares (``typedefs`` and
    ``typedefs_qualified`` keys); ``None`` skips the fact-table rule.
    *nonpublic_types* is every type name the policy layer's public-surface
    closure knows on some side (``all_types``) and reaches on neither
    (``public_types``); a name it does not know is never presumed private.
    ``None`` -- a surface was not resolvable -- skips the public-surface
    rule. *uninstantiated_specializations* names the old class-template
    specializations ``TemplateInstanceAbsence`` judges merely no longer
    instantiated; a removal of one, or of a member it owns, is out of
    scope."""
    change_list = list(changes)
    named, exact_only = _finding_name_sets(change_list)
    named_keys = keys_of(named)
    record_keys = keys_of(record_finding_names(change_list))
    ctor_owner_keys = keys_of(o for o in (synthetic_ctor_owner(n) for n in named) if o)
    specialization_keys = keys_of(uninstantiated_specializations or ())
    nonpublic_keys = keys_of(nonpublic_types or ())
    kinds = frozenset(_kind_value(c) for c in change_list)
    diff_list = list(differences)
    successors = _sentinel_successors(diff_list, change_list)
    reparams = reparam_signatures(change_list)
    # The bare index is judged against the qualified one only when the
    # qualified index moved at all: a snapshot without it says nothing.
    typedef_leaves = (
        library_typedef_leaves(
            _typedef_map_entry,
            diff_list,
            exclude_stdlib_namespaces=exclude_stdlib_namespaces,
        )
        if any(
            (e := _typedef_map_entry(d)) is not None and e[0] == "typedefs_qualified"
            for d in diff_list
        )
        else None
    )
    out: list[Coverage] = []
    for diff in diff_list:
        entry = _typedef_map_entry(diff) if successors else None
        if (
            entity_names(diff) & named
            or exact_only.intersection(diff.entity[2:])
            or (entry is not None and entry[1] in successors)
            or is_reparam_successor(diff, reparams)
        ) or any(
            key_matches(k, named_keys)
            for k in (*entity_keys(diff), *_type_spelling_keys(diff))
        ):
            rule: str | None = "named"
        elif any(
            key_matches(name_key(o), record_keys) for o in owner_names(diff)
        ) or _traits_explained_by_ctor(diff, ctor_owner_keys):
            rule = "owner"
        elif _kind_covers(kinds, diff):
            rule = "kind_field"
        else:
            reason = _scope_reason(
                diff,
                exclude_stdlib_namespaces=exclude_stdlib_namespaces,
                typedef_surface=typedef_surface,
                nonpublic_types=nonpublic_types,
                specialization_keys=specialization_keys,
                nonpublic_keys=nonpublic_keys,
                qualified_typedef_leaves=typedef_leaves,
            )
            out.append(Coverage(diff, "scope" if reason else None, reason))
            continue
        out.append(Coverage(diff, rule))
    return out


__all__ = [
    "KIND_FIELD_COVERAGE",
    "SCOPE_REASONS",
    "Coverage",
    "classify_coverage",
    "entity_keys",
    "finding_keys",
    "finding_names",
    "owner_names",
    "record_finding_names",
    "scope_subject",
]
