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

"""Source ABI replay schemas (ADR-030 D4, D5, D10).

Two abicheck-owned normalized models:

- :class:`SourceAbiTu` — the per-translation-unit dump (``tu_source_abi/*.json``,
  D4) an extractor (castxml/Clang/Android) emits after parsing one TU/header
  under its real per-TU build context. External tool formats are raw provenance
  only; this normalized schema is the stable contract (ADR-028 D4).
- :class:`SourceAbiSurface` — the per-library linked surface
  (``source/source_abi.json``, D5) the linker produces by folding TU dumps
  against the library's exported symbols and public-header set.

Every source-only finding carries the explicit evidence boundary of D10 so a
source/API risk is never confused with an artifact-proven shipped-ABI break.
Nothing here parses binaries or runs external tools — the model is pure data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..model.graph_identity import closure_location_free_identity
from .model import LayerConfidence

#: Source-ABI schema version, independent of the pack/build/snapshot versions
#: (ADR-030 D8 cache key; ADR-028 D8 versioning). Bumped on any breaking change
#: to ``SourceAbiTu`` or ``SourceAbiSurface``.
SOURCE_ABI_VERSION: int = 1
INLINE_ASM_PAYLOAD = "inline_asm_payload"
IMPLICIT_FUNCTION_DECLARATION = "implicit_function_declaration"
CONSTEXPR_STRING_BYTES = "constexpr_string_bytes"
CONSTEXPR_INTEGER_VALUE = "constexpr_integer_value"
SYCL_STATIC_CONST = "sycl_static_const"
RECORD_ALIAS_TARGET = "record_alias_target"
VARIADIC_HELPER_PREFIX = "@"  # Deferred hidden ELF reader in per-TU facts.

#: Evidence-boundary labels stamped on every source-only finding (ADR-030 D10).
#: They keep a source/API compatibility risk distinct from an artifact-proven
#: shipped-binary ABI break and feed the evidence-coverage report (ADR-028 D7).
EVIDENCE_TIER_L4 = "L4_SOURCE_ABI"

#: Canonical fact-set identity (ADR-038 C.8). Every producer of ``SourceAbiTu``
#: records that emit this same *semantic* fact family (functions/methods,
#: mangled names/signatures, external-linkage variables, records/enums/
#: typedefs, default arguments, inline/template body hashes, constexpr
#: values, public macro values, source locations, visibility/ownership
#: evidence, USR identity, compile-context hash, diagnostics) stamps
#: ``fact_set.name``/``fact_set.version`` with these constants. There is
#: deliberately no lesser/optional variant — a producer either implements
#: this complete fact-set version or declares a family ``unsupported`` in its
#: ``coverage`` (never omits the family silently). Bump
#: ``SOURCE_ABI_FACT_SET_VERSION`` only when the *mandatory* family list
#: changes; producer/performance changes bump a producer's own version
#: instead (``SourceAbiTu.fact_set["producer_version"]``).
SOURCE_ABI_FACT_SET_NAME = "abicheck-clang-canonical"
SOURCE_ABI_FACT_SET_VERSION = 1

#: The mandatory fact families every canonical-fact-set producer must report
#: coverage for (ADR-038 C.8). ``source_edges``/``read_files`` are mandatory
#: to *report on* (state may legitimately be ``unsupported``) even though not
#: every producer collects them yet.
FACT_FAMILIES: tuple[str, ...] = (
    "functions",
    "variables",
    "types",
    "macros",
    "templates",
    "inline_bodies",
    "constexpr_values",
    "source_edges",
    "read_files",
)

#: Per-family collection-completeness states (ADR-038 C.8). Coverage
#: describes what happened during collection; it is never a user-selectable
#: request to collect less.
COVERAGE_STATES = frozenset(
    {"complete", "empty-confirmed", "partial", "unsupported", "failed"}
)

#: States that mean a mandatory family's absence must NOT be read as proof
#: nothing changed (recommendation P0 #6) -- an *unexpected* collection
#: problem on an otherwise-supported family. Deliberately excludes
#: ``unsupported``: unlike ``partial``/``failed`` (a family this producer
#: normally collects failed to this time), ``unsupported`` is a producer's
#: permanent, declared limitation (e.g. the Clang plugin never collects
#: ``read_files``) -- visible in the coverage report itself so it is never
#: a *silent* gap, but not a per-comparison anomaly worth a
#: SOURCE_FACT_COVERAGE_INCOMPLETE RISK finding on literally every
#: comparison that producer is ever used in (Codex review; see
#: test_incomplete_families for the intentional contract this asserts).
INCOMPLETE_COVERAGE_STATES = frozenset({"partial", "failed"})


def coverage_state_for_family(
    *, entities_present: bool, family_diagnostics_seen: bool, unsupported: bool = False
) -> str:
    """Derive one of :data:`COVERAGE_STATES` for a fact family (ADR-038 C.8).

    Pure decision table so every producer (the reference clang extractor, the
    Clang plugin, a future GCC/MSVC producer) reports coverage the same way
    rather than inventing its own states:

    - *unsupported*: the producer never attempts this family.
    - *family_diagnostics_seen*: collection was attempted but a recorded
      diagnostic shows it did not finish cleanly for at least one entity ->
      ``partial`` (something was still collected) or ``failed`` (nothing
      was).
    - otherwise: ``complete`` when at least one entity was collected,
      ``empty-confirmed`` when collection ran and legitimately found none.
    """
    if unsupported:
        return "unsupported"
    if family_diagnostics_seen:
        return "partial" if entities_present else "failed"
    return "complete" if entities_present else "empty-confirmed"


def default_fact_set(
    *,
    producer: str,
    producer_version: str,
    compiler_version: str = "",
    compiler_family: str = "clang",
) -> dict[str, Any]:
    """Build a canonical ``fact_set`` block (ADR-038 C.8).

    ``compiler_family`` defaults to ``"clang"`` for this function's original
    callers (the reference ``clang.py`` extractor, the Clang facts plugin —
    both literally invoke ``clang -ast-dump=json``). A producer with a
    different extraction recipe (e.g. the castxml extractor, whose bundled
    internal Clang is invoked in either a gcc- or msvc-emulation mode via
    ``--castxml-cc-<id>``, not the direct-clang AST-dump path) passes its own
    real family so ``check_fact_set_compatibility``'s rule 2/3 comparisons
    (``compiler_family_mismatch``, and the recipe-overridable rule set) see
    an accurate signal instead of a borrowed ``"clang"`` label two genuinely
    different recipes would then wrongly agree on.
    """
    return {
        "name": SOURCE_ABI_FACT_SET_NAME,
        "version": SOURCE_ABI_FACT_SET_VERSION,
        "producer": producer,
        "producer_version": producer_version,
        "compiler_family": compiler_family,
        "compiler_version": compiler_version,
    }


def _confidence(raw: Any) -> LayerConfidence:
    try:
        return LayerConfidence(raw if raw is not None else "unknown")
    except ValueError:
        return LayerConfidence.UNKNOWN


def _as_bool(raw: Any, default: bool) -> bool:
    """Forward-compat boolean parse: a hand-edited pack may carry the string
    ``"false"``, which ``bool(...)`` would misread as True (evidence/CLAUDE.md
    "never abort/misload a hand-edited pack")."""
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        token = raw.strip().lower()
        if token in ("true", "1", "yes", "on"):
            return True
        if token in ("false", "0", "no", "off", ""):
            return False
    return default


def _string_dict(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items()}


def _variadic_cases(raw: Any) -> dict[str, dict[str, str]]:
    return (
        {str(k): _string_dict(v) for k, v in raw.items() if isinstance(v, dict)}
        if isinstance(raw, dict)
        else {}
    )


def _edge_list(raw: Any) -> list[dict[str, Any]]:
    """Defensive parse for a ``source_edges`` field (CodeRabbit review):
    ``list(None)`` raises and ``list("...")`` yields character entries, so a
    malformed/forward-versioned persisted value must not abort loading or
    poison the graph with junk entries -- only well-formed dict rows survive.
    """
    if not isinstance(raw, list):
        return []
    return [dict(edge) for edge in raw if isinstance(edge, dict)]


@dataclass
class SourceLocation:
    """Where a source entity was declared, with provenance origin (ADR-030 D4)."""

    path: str = ""
    line: int = 0
    #: PUBLIC_HEADER | PRIVATE_HEADER | SYSTEM_HEADER | GENERATED | SOURCE | UNKNOWN
    origin: str = "UNKNOWN"

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "origin": self.origin}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SourceLocation:
        return cls(
            path=str(d.get("path", "")),
            line=int(d.get("line", 0) or 0),
            origin=str(d.get("origin", "UNKNOWN")),
        )


@dataclass
class SourceEntity:
    """One normalized source declaration/definition (ADR-030 D4 entity schema).

    ``signature_hash`` captures the type-level signature (params/return), so a
    pure default-argument change leaves it stable while ``value`` differs.
    ``body_hash`` captures inline/template bodies. ``value`` carries the
    normalized value for macros and ``constexpr`` constants and the normalized
    default-argument string for functions.
    """

    id: str
    #: function|method|record|enum|typedef|union|variable|macro|template|inline|constexpr
    kind: str = ""
    qualified_name: str = ""
    mangled_name: str = ""
    signature_hash: str = ""
    body_hash: str = ""
    type_hash: str = ""
    value: str = ""
    #: Stable/producer-specific identity names observed for this declaration.
    #: Examples: source_qualified, mangled, usr, canonical_usr.
    names: dict[str, str] = field(default_factory=dict)
    #: Source-side semantic relationships, such as template pattern ownership.
    relations: dict[str, str] = field(default_factory=dict)
    #: Provenance/ownership hints observed at extraction time. Policy layers
    #: decide how to classify these; producers only emit evidence.
    ownership: dict[str, str] = field(default_factory=dict)
    source_location: SourceLocation | None = None
    #: public_header|private_header|system_header|generated|unknown
    visibility: str = "unknown"
    api_relevant: bool = True
    confidence: LayerConfidence = LayerConfidence.UNKNOWN

    def comparable_inline_bodies(self, other: SourceEntity) -> tuple[str, str]:
        """Include basic-asm payloads when both snapshots recorded them."""
        left = self.relations.get(INLINE_ASM_PAYLOAD)
        right = other.relations.get(INLINE_ASM_PAYLOAD)
        if left and right:
            return f"{self.body_hash}+asm:{left}", f"{other.body_hash}+asm:{right}"
        return self.body_hash, other.body_hash

    def comparable_constexpr_values(self, other: SourceEntity) -> tuple[str, str]:
        """Use structured literal values when both source facts carry them."""
        left = self.relations.get(CONSTEXPR_STRING_BYTES)
        right = other.relations.get(CONSTEXPR_STRING_BYTES)
        if left and right:
            return f"0x{left}", f"0x{right}"
        left = self.relations.get(CONSTEXPR_INTEGER_VALUE)
        right = other.relations.get(CONSTEXPR_INTEGER_VALUE)
        return (
            (left, right)
            if left is not None and right is not None
            else (self.value, other.value)
        )

    def changed_typedef_targets(self, other: SourceEntity) -> tuple[str, str] | None:
        """Report distinct typedef targets, preferring two resolved identities.

        Clang spells an unnamed target with its file, line and column, so
        ``typedef struct {...} *P`` moved down a line has another hash and
        value; where it is declared is not what it names.
        """
        left = self.relations.get(RECORD_ALIAS_TARGET)
        right = other.relations.get(RECORD_ALIAS_TARGET)
        old_target, new_target = (
            (left, right) if left and right else (self.type_hash, other.type_hash)
        )
        if old_target == new_target:
            return None
        old_value, new_value = self.value or old_target, other.value or new_target
        if (
            not (left and right)
            and old_value != new_value
            and closure_location_free_identity(old_value)
            == closure_location_free_identity(new_value)
        ):
            return None
        return (
            (old_value, new_value)
            if old_value != new_value
            else (old_target, new_target)
        )

    def identity(self) -> str:
        """Stable cross-version identity that keeps C++ overloads distinct.

        The mangled name when available — it encodes the full signature, so
        overloads sharing one ``qualified_name`` (``f(int)`` vs ``f(double)``)
        get distinct keys, and it stays stable across body/default-argument
        changes (which the diff detects via ``body_hash``/``value``).

        When no mangled name is present, fold in the type-level
        ``signature_hash`` so unmangled overloads stay distinct. castxml omits a
        mangled name for some declarations — notably constructors — so
        overloaded public constructors (``Widget(int)`` and ``Widget(double)``,
        both bare-named ``Widget``) would otherwise collapse onto one key and
        silently drop an overload from the linked surface / diff. The signature
        hash is stable across body/default-argument edits, so those
        modifications are still matched (and detected via ``body_hash``/
        ``value``); a true signature change reads as add+remove, exactly as a
        mangled-name change would. Entities with no signature (macros,
        ``constexpr`` constants, types) fall back to the bare qualified name.

        The identity deliberately does **not** include the declaring header
        path: castxml reports an absolute build path, which differs between two
        checkout/build roots (old vs new) even for an unchanged declaration, so
        baking it in would make every unmangled identity build-root-dependent
        and emit false ``source_decl_binary_symbol_mismatch`` findings. The
        residual cost is that two unmangled, same-signature declarations sharing
        a bare name in different scopes (``a::Widget(int)`` vs ``b::Widget(int)``)
        collapse onto one key — a rare case, accepted until a backend that
        carries fully-qualified names (Clang, phase 5) replaces the bare name.
        The symbol-mapping diff reconciles by exported symbol (not identity), so
        it stays correct across build roots regardless.
        """
        if self.mangled_name:
            return self.mangled_name
        if self.signature_hash:
            return f"{self.qualified_name}#{self.signature_hash}"
        return self.qualified_name

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "qualified_name": self.qualified_name,
            "mangled_name": self.mangled_name,
            "signature_hash": self.signature_hash,
            "body_hash": self.body_hash,
            "type_hash": self.type_hash,
            "value": self.value,
            "names": dict(self.names),
            "relations": dict(self.relations),
            "ownership": dict(self.ownership),
            "source_location": (
                self.source_location.to_dict() if self.source_location else None
            ),
            "visibility": self.visibility,
            "api_relevant": self.api_relevant,
            "confidence": self.confidence.value,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SourceEntity:
        loc = d.get("source_location")
        return cls(
            id=str(d["id"]),
            kind=str(d.get("kind", "")),
            qualified_name=str(d.get("qualified_name", "")),
            mangled_name=str(d.get("mangled_name", "")),
            signature_hash=str(d.get("signature_hash", "")),
            body_hash=str(d.get("body_hash", "")),
            type_hash=str(d.get("type_hash", "")),
            value=str(d.get("value", "")),
            names=_string_dict(d.get("names")),
            relations=_string_dict(d.get("relations")),
            ownership=_string_dict(d.get("ownership")),
            source_location=SourceLocation.from_dict(loc)
            if isinstance(loc, dict)
            else None,
            visibility=str(d.get("visibility", "unknown")),
            api_relevant=_as_bool(d.get("api_relevant"), True),
            confidence=_confidence(d.get("confidence")),
        )


@dataclass
class SourceAbiTu:
    """Per-TU source ABI dump produced by an extractor (ADR-030 D4).

    The normalized schema is authoritative; the raw extractor output (castxml
    XML, Clang ``.sdump``, Android ``.lsdump``) is preserved under ``raw/`` for
    provenance only (ADR-028 D4, ADR-030 D9).
    """

    schema_version: int = SOURCE_ABI_VERSION
    tu_id: str = ""  # "cu://src/foo.cpp#cfg:abc123"
    target_id: str = ""  # "target://libfoo"
    extractor: dict[str, str] = field(
        default_factory=dict
    )  # {"name": .., "version": ..}
    compile_context_hash: str = ""  # "sha256:..." (ADR-030 D8 cache key input)
    source: str = ""
    public_header_roots: list[str] = field(default_factory=list)
    declarations: list[SourceEntity] = field(default_factory=list)
    types: list[SourceEntity] = field(default_factory=list)
    functions: list[SourceEntity] = field(default_factory=list)
    variables: list[SourceEntity] = field(default_factory=list)
    macros: list[SourceEntity] = field(default_factory=list)
    templates: list[SourceEntity] = field(default_factory=list)
    inline_bodies: list[SourceEntity] = field(default_factory=list)
    constexpr_values: list[SourceEntity] = field(default_factory=list)
    source_edges: list[dict[str, Any]] = field(default_factory=list)
    #: External C definitions, keyed by linker name. An empty value records a
    #: definition whose unnamed-argument protocol is outside the modeled shape.
    variadic_reads: dict[str, str] = field(default_factory=dict)
    #: Read types keyed by external symbol and fixed parameter index/value.
    variadic_cases: dict[str, dict[str, str]] = field(default_factory=dict)
    #: Direct call summaries by linker name and selector. An empty function
    #: map records an unsupported definition and must not imply no effects.
    parameter_effects: dict[str, dict[str, str]] = field(default_factory=dict)
    #: Returned values indexed by bounded selector histories from initial state.
    scalar_histories: dict[str, dict[str, str]] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)
    #: Linker names of private/protected members declared in public headers.
    non_public_members: list[str] = field(default_factory=list)
    #: Every file the extractor actually read for this TU — the source plus all
    #: transitively included headers (public, private, generated, forced). The
    #: per-TU cache (ADR-030 D8) hashes these so an edit to *any* included header
    #: invalidates a stale dump, not just an edit to the configured public roots.
    read_files: list[str] = field(default_factory=list)
    #: Canonical fact-set identity (ADR-038 C.8): ``{name, version, producer,
    #: producer_version, compiler_family, compiler_version}``. Empty on a pack
    #: from an older/hand-edited producer (forward-compat) — comparison code
    #: must treat an empty ``fact_set`` as "unknown", never as "matches".
    fact_set: dict[str, Any] = field(default_factory=dict)
    #: Per-family collection-completeness state (one of ``COVERAGE_STATES``),
    #: keyed by the families in ``FACT_FAMILIES`` (ADR-038 C.8). Empty on a
    #: pack from a producer that predates coverage reporting.
    coverage: dict[str, str] = field(default_factory=dict)

    def all_entities(self) -> list[SourceEntity]:
        """Flatten every entity list, preserving the per-kind grouping order."""
        out: list[SourceEntity] = []
        for bucket in (
            self.declarations,
            self.types,
            self.functions,
            self.variables,
            self.macros,
            self.templates,
            self.inline_bodies,
            self.constexpr_values,
        ):
            out.extend(bucket)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "tu_id": self.tu_id,
            "target_id": self.target_id,
            "extractor": dict(self.extractor),
            "compile_context_hash": self.compile_context_hash,
            "source": self.source,
            "public_header_roots": list(self.public_header_roots),
            "declarations": [e.to_dict() for e in self.declarations],
            "types": [e.to_dict() for e in self.types],
            "functions": [e.to_dict() for e in self.functions],
            "variables": [e.to_dict() for e in self.variables],
            "macros": [e.to_dict() for e in self.macros],
            "templates": [e.to_dict() for e in self.templates],
            "inline_bodies": [e.to_dict() for e in self.inline_bodies],
            "constexpr_values": [e.to_dict() for e in self.constexpr_values],
            "source_edges": list(self.source_edges),
            **(
                {"variadic_reads": dict(self.variadic_reads)}
                if self.variadic_reads
                else {}
            ),
            "diagnostics": list(self.diagnostics),
            **(
                {"parameter_effects": self.parameter_effects}
                if self.parameter_effects
                else {}
            ),
            **(
                {"scalar_histories": self.scalar_histories}
                if self.scalar_histories
                else {}
            ),
            **(
                {"variadic_cases": _variadic_cases(self.variadic_cases)}
                if self.variadic_cases
                else {}
            ),
            "read_files": list(self.read_files),
            "fact_set": dict(self.fact_set),
            "coverage": dict(self.coverage),
            **({"non_public_members": m} if (m := self.non_public_members) else {}),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SourceAbiTu:
        def _ents(key: str) -> list[SourceEntity]:
            return [SourceEntity.from_dict(e) for e in d.get(key, [])]

        # Defensive: a newer/hand-edited pack may carry ``read_files: null`` or a
        # stray string; ``list(...)`` on those raises or yields a char list, which
        # would poison cache dependency tracking (CodeRabbit review). Coerce to a
        # clean list of non-empty strings.
        rf_raw = d.get("read_files")
        read_files = [str(p) for p in rf_raw if p] if isinstance(rf_raw, list) else []
        npm = d.get("non_public_members")
        fs_raw = d.get("fact_set")
        fact_set = dict(fs_raw) if isinstance(fs_raw, dict) else {}

        return cls(
            schema_version=int(d.get("schema_version", SOURCE_ABI_VERSION)),
            tu_id=str(d.get("tu_id", "")),
            target_id=str(d.get("target_id", "")),
            extractor=dict(d.get("extractor", {})),
            compile_context_hash=str(d.get("compile_context_hash", "")),
            source=str(d.get("source", "")),
            public_header_roots=list(d.get("public_header_roots", [])),
            declarations=_ents("declarations"),
            types=_ents("types"),
            functions=_ents("functions"),
            variables=_ents("variables"),
            macros=_ents("macros"),
            templates=_ents("templates"),
            inline_bodies=_ents("inline_bodies"),
            constexpr_values=_ents("constexpr_values"),
            source_edges=_edge_list(d.get("source_edges")),
            variadic_reads=_string_dict(d.get("variadic_reads")),
            variadic_cases=_variadic_cases(d.get("variadic_cases")),
            parameter_effects=_variadic_cases(d.get("parameter_effects")),
            scalar_histories=_variadic_cases(d.get("scalar_histories")),
            diagnostics=list(d.get("diagnostics", [])),
            read_files=read_files,
            non_public_members=[str(m) for m in npm] if isinstance(npm, list) else [],
            fact_set=fact_set,
            coverage=_string_dict(d.get("coverage")),
        )


#: The keys a linked surface's ``roots``/``mappings``/``unmatched`` may hold.
#: ``from_dict`` copies only the keys a document states, and ``to_dict``
#: writes only the keys a surface holds.
_SURFACE_ROOT_KEYS: tuple[str, ...] = (
    "exported_symbols",
    "public_header_declarations",
    "forced_public",
    "non_public_members",
)
_SURFACE_MAPPING_KEYS: tuple[str, ...] = (
    "source_decl_to_binary_symbol",
    "source_type_to_debug_type",
    "public_header_to_target",
    "synthesized_symbol_to_owner",
    "template_instantiation_symbol_to_decl",
    "allocator_interposer_symbol_to_owner",
    "non_public_symbol_to_reason",
)
_SURFACE_UNMATCHED_KEYS: tuple[str, ...] = (
    "symbols_without_decl",
    "decls_without_symbol",
)


@dataclass
class SourceAbiSurface:
    """Linked per-library source ABI surface — ``source/source_abi.json`` (D5).

    The linker (``source_link.link_source_abi``) merges per-TU facts against the
    library's exported binary symbols and public-header set. The diff
    (``source_diff.diff_source_abi``) compares two of these surfaces to produce
    source/API findings (D6). ``reachable_source_surface`` keeps the D5 buckets;
    ``constexpr`` entities ride in ``declarations`` and the diff dispatches on
    ``SourceEntity.kind``.
    """

    schema_version: int = SOURCE_ABI_VERSION
    library: str = ""
    target_id: str = ""
    roots: dict[str, list[str]] = field(
        default_factory=lambda: {
            "exported_symbols": [],
            "public_header_declarations": [],
            "forced_public": [],
        }
    )
    reachable_declarations: list[SourceEntity] = field(default_factory=list)
    reachable_types: list[SourceEntity] = field(default_factory=list)
    reachable_macros: list[SourceEntity] = field(default_factory=list)
    reachable_templates: list[SourceEntity] = field(default_factory=list)
    reachable_inline_bodies: list[SourceEntity] = field(default_factory=list)
    #: Deduplicated ``source_edges`` folded across every linked TU (ADR-038
    #: C.9 / latest-main Clang plugin review, PR1): call/reference/type-shape
    #: relationships collected during the *same* L4 frontend invocation that
    #: produced the entities above, in the same ``{edge, src, dst, provenance,
    #: confidence, attrs}`` shape as ``SourceAbiTu.source_edges`` (which itself
    #: mirrors ``source_graph.GraphEdge.to_dict()``). ``build_source_graph``
    #: folds these into the L5 graph so a plugin/replay producer's edges are
    #: no longer serialized-but-unused dead data.
    source_edges: list[dict[str, Any]] = field(default_factory=list)
    variadic_reads: dict[str, str] = field(default_factory=dict)
    variadic_cases: dict[str, dict[str, str]] = field(default_factory=dict)
    parameter_effects: dict[str, dict[str, str]] = field(default_factory=dict)
    scalar_histories: dict[str, dict[str, str]] = field(default_factory=dict)
    #: decl_to_binary_symbol maps qualified_name -> exported symbol ("" when the
    #: declaration has no exported symbol, i.e. a public decl that is not shipped)
    mappings: dict[str, Any] = field(
        default_factory=lambda: {
            "source_decl_to_binary_symbol": {},
            "source_type_to_debug_type": {},
            "public_header_to_target": {},
            "synthesized_symbol_to_owner": {},
            "template_instantiation_symbol_to_decl": {},
            "allocator_interposer_symbol_to_owner": {},
            "non_public_symbol_to_reason": {},
        }
    )
    odr_conflicts: list[dict[str, Any]] = field(default_factory=list)
    #: Two declarations that collapsed onto one ``SourceEntity.identity()``
    #: key despite being genuinely different (ADR-041 P1 #5): the accepted
    #: collision risk that docstring documents ("two unmangled, same-
    #: signature declarations sharing a bare name in different scopes...
    #: collapse onto one key") is *detected* here, never silently
    #: eliminated -- ``identity()`` itself is deliberately unchanged (baking
    #: a plugin-only USR into the primary identity would make matching
    #: producer-dependent: an old baseline collected via castxml/plain
    #: clang carries no USR at all, so every entity's identity would gain or
    #: lose a USR suffix the moment collection switches producers, turning
    #: unrelated collection changes into spurious add+remove pairs across
    #: the whole surface). Recorded only
    #: when both entities carry evidence that proves them distinct
    #: (:mod:`.declaration_collisions`): two clang USRs, or two
    #: internal-linkage functions with different files and bodies. Evidence
    #: on one side alone proves nothing. Each entry has ``identity`` and
    #: ``qualified_name``, and ``usr_a``/``usr_b`` or ``file_a``/``file_b``.
    identity_collisions: list[dict[str, Any]] = field(default_factory=list)
    unmatched: dict[str, list[str]] = field(
        default_factory=lambda: {"symbols_without_decl": [], "decls_without_symbol": []}
    )
    coverage: dict[str, Any] = field(default_factory=dict)
    #: Independent DPC++ device source projections, keyed by device target.
    sycl_device_targets: dict[str, SourceAbiSurface] = field(
        default_factory=dict, kw_only=True
    )

    def reachable_buckets(self) -> dict[str, list[SourceEntity]]:
        return {
            "declarations": self.reachable_declarations,
            "types": self.reachable_types,
            "macros": self.reachable_macros,
            "templates": self.reachable_templates,
            "inline_bodies": self.reachable_inline_bodies,
        }

    def to_dict(self) -> dict[str, Any]:
        data = self._projection_dict()
        devices = {
            name: surface._projection_dict()
            for name, surface in sorted(self.sycl_device_targets.items())
        }
        # Preserve the original single-target SPIR64 wire field.
        if (spir64 := devices.pop("spir64", None)) is not None:
            data["sycl_spir64"] = spir64
        if devices:
            data["sycl_device_targets"] = devices
        return data

    def _projection_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "library": self.library,
            "target_id": self.target_id,
            "roots": {k: list(v) for k, v in self.roots.items()},
            # Only the keys this surface holds: a document that omits a key
            # (an older producer) must re-encode without it, not with a
            # default `[]`/`{}` the document never said (storage invariant 3).
            "reachable_source_surface": {
                name: [e.to_dict() for e in bucket]
                for name, bucket in self.reachable_buckets().items()
            },
            "source_edges": list(self.source_edges),
            **(
                {"variadic_reads": dict(self.variadic_reads)}
                if self.variadic_reads
                else {}
            ),
            "mappings": {
                k: dict(self.mappings[k])
                for k in _SURFACE_MAPPING_KEYS
                if k in self.mappings
            },
            **(
                {"parameter_effects": self.parameter_effects}
                if self.parameter_effects
                else {}
            ),
            **(
                {"scalar_histories": self.scalar_histories}
                if self.scalar_histories
                else {}
            ),
            **(
                {"variadic_cases": _variadic_cases(self.variadic_cases)}
                if self.variadic_cases
                else {}
            ),
            "odr_conflicts": list(self.odr_conflicts),
            "identity_collisions": list(self.identity_collisions),
            "unmatched": {k: list(v) for k, v in self.unmatched.items()},
            "coverage": dict(self.coverage),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SourceAbiSurface:
        result = cls._from_projection(d)
        devices = d.get("sycl_device_targets", {})
        projections = (
            list(devices.items())
            if isinstance(devices, dict)
            else [("(unspecified)", None)]
        )
        if "sycl_spir64" in d:
            projections.append(("spir64", d["sycl_spir64"]))
        malformed: dict[str, str] = {}
        for name, raw in projections:
            if not isinstance(name, str):
                continue
            if (surface := cls._read_device_projection(raw)) is not None:
                result.sycl_device_targets[name] = surface
                malformed.pop(name, None)
            elif name not in result.sycl_device_targets:
                malformed[name] = "malformed stored source projection"
        if malformed:
            unavailable = result.coverage.get("sycl_device_unavailable")
            reasons = dict(unavailable) if isinstance(unavailable, dict) else {}
            result.coverage["sycl_device_unavailable"] = {**reasons, **malformed}
        return result

    @classmethod
    def _read_device_projection(cls, raw: object) -> SourceAbiSurface | None:
        """Decode optional evidence without masking the host or other targets."""
        if not isinstance(raw, dict) or any(
            not isinstance(raw.get(key, {}), dict)
            for key in (
                "coverage",
                "roots",
                "mappings",
                "unmatched",
                "reachable_source_surface",
            )
        ):
            return None
        entities = raw.get("reachable_source_surface", {})
        if any(
            not isinstance(entities.get(key, []), list)
            for key in ("declarations", "types", "macros", "templates", "inline_bodies")
        ):
            return None
        try:
            return cls._from_projection(raw)
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            return None

    @classmethod
    def _from_projection(cls, d: dict[str, Any]) -> SourceAbiSurface:
        surface = d.get("reachable_source_surface", {})

        def _ents(key: str) -> list[SourceEntity]:
            return [SourceEntity.from_dict(e) for e in surface.get(key, [])]

        # Only the keys the document states: an absent root, mapping or
        # unmatched bucket stays absent, so a re-encode does not add one the
        # producer never wrote. Readers use `.get(key, default)`.
        roots_raw = d.get("roots", {})
        roots = {k: list(roots_raw[k]) for k in _SURFACE_ROOT_KEYS if k in roots_raw}
        mappings_raw = d.get("mappings", {})
        mappings = {
            k: dict(mappings_raw[k]) for k in _SURFACE_MAPPING_KEYS if k in mappings_raw
        }
        unmatched_raw = d.get("unmatched", {})
        unmatched = {
            k: list(unmatched_raw[k])
            for k in _SURFACE_UNMATCHED_KEYS
            if k in unmatched_raw
        }
        return cls(
            schema_version=int(d.get("schema_version", SOURCE_ABI_VERSION)),
            library=str(d.get("library", "")),
            target_id=str(d.get("target_id", "")),
            roots=roots,
            reachable_declarations=_ents("declarations"),
            reachable_types=_ents("types"),
            reachable_macros=_ents("macros"),
            reachable_templates=_ents("templates"),
            reachable_inline_bodies=_ents("inline_bodies"),
            source_edges=_edge_list(d.get("source_edges")),
            variadic_reads=_string_dict(d.get("variadic_reads")),
            variadic_cases=_variadic_cases(d.get("variadic_cases")),
            parameter_effects=_variadic_cases(d.get("parameter_effects")),
            scalar_histories=_variadic_cases(d.get("scalar_histories")),
            mappings=mappings,
            odr_conflicts=list(d.get("odr_conflicts", [])),
            identity_collisions=_edge_list(d.get("identity_collisions")),
            unmatched=unmatched,
            coverage=dict(d.get("coverage", {})),
        )
