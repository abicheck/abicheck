# SPDX-License-Identifier: Apache-2.0
"""Versioned storage for a neutral header observation (ADR-097 D3)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from enum import Enum
from typing import Any

from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.availability import FactStatus
from ..model.declaration_headers import HeaderAttributedMap
from ..model.declarations import Function, Param, Variable
from ..model.elf_facts import SymbolBinding
from ..model.entities import DirectBase, EnumMember, EnumType, RecordType, TypeField
from ..model.explicit_instantiation import ExplicitInstantiation
from ..model.export_index import ExportMatch
from ..model.extraction_scope import EntityOwnership
from ..model.fact import Fact
from ..model.header_observation import HeaderAstFields
from ..model.header_spelling import FunctionSpelling, SpellingChoice, VariableSpelling
from ..model.header_surface_inputs import CxxFileEvidence, ExportLookup, SpellingLookup
from ..model.identity import (
    Anonymous,
    EntityId,
    EntityKind,
    InlineNamespace,
    LocalToFunction,
    Namespace,
    Record,
)
from ..model.inline_reach import InlineReach
from ..model.member_kind import MemberKind
from ..model.native_record_layout import (
    NativeRecordLayout,
    VirtualTableGroup,
    VirtualTableSlot,
)
from ..model.semantic_ir import SemanticIR
from ..model.vocabulary import (
    AccessLevel,
    ElfVisibility,
    ParamKind,
    ScopeOrigin,
    Visibility,
)
from .ast_cache_location import AST_DISK_CACHE, ast_cache_store
from .cross_process_lock import single_flight
from .json_stream import LazyItems, LazySequence
from .semantic_ir_codec import semantic_ir_from_document, semantic_ir_to_document

__all__ = ["load_or_observe"]

_CACHE_BACKEND = "header-observation-v3"

# The payload is private to one extractor build. Unlike the public snapshot
# codec, it retains internal fields needed to bind under another export table.
# A fixed registry keeps cache reads data-only. Every unknown shape is a miss.
_RECORDS = (
    AbiFundamental,
    InlineReach,
    Anonymous,
    CxxFileEvidence,
    EntityId,
    EntityOwnership,
    EnumMember,
    EnumType,
    ExportLookup,
    Fact,
    Function,
    FunctionSpelling,
    InlineNamespace,
    LocalToFunction,
    Namespace,
    Param,
    Record,
    RecordType,
    SpellingChoice,
    SpellingLookup,
    TypeField,
    Variable,
    VariableSpelling,
)
_ENUMS = (
    AccessLevel,
    ElfVisibility,
    EntityKind,
    ExplicitInstantiation,
    ExportMatch,
    FactStatus,
    FundamentalEncoding,
    Indirection,
    MemberKind,
    ParamKind,
    ScopeOrigin,
    SymbolBinding,
    Visibility,
)
_RECORD_NAMES = {cls.__name__: cls for cls in _RECORDS}
_ENUM_NAMES = {cls.__name__: cls for cls in _ENUMS}
_RECORD_FIELDS = {
    cls: tuple(member.name for member in fields(cls) if member.init) for cls in _RECORDS
}
_OBSERVATION_FIELDS = tuple(
    member.name for member in fields(HeaderAstFields) if member.name != "semantic_ir"
)
_DECLARATION_TYPES = {
    "functions": Function,
    "variables": Variable,
    "types": RecordType,
    "enums": EnumType,
}
_PARALLEL_FIELDS = (
    ("function_export_lookups", "functions", ExportLookup),
    ("variable_export_lookups", "variables", ExportLookup),
    ("function_spelling_choices", "functions", SpellingChoice),
    ("variable_spelling_choices", "variables", SpellingChoice),
    ("function_dependencies", "functions", bool),
)


def _encode(value: Any) -> Any:
    cls = type(value)
    if cls in (str, bool, int, float) or value is None:
        return value
    if cls is list:
        return [_encode(item) for item in value]
    if cls is HeaderAttributedMap:
        return {"attributed": [_encode(dict(value)), _encode(value.declaring_headers)]}
    if cls is dict:
        return {"map": [[_encode(k), _encode(v)] for k, v in value.items()]}
    if cls in (NativeRecordLayout, VirtualTableGroup, VirtualTableSlot):
        return {cls.__name__: [_encode(item) for item in value]}
    if cls is DirectBase:
        return {"base": [_encode(item) for item in value]}
    if cls is tuple:
        return {"tuple": [_encode(item) for item in value]}
    if cls is frozenset:
        return {"set": [_encode(item) for item in sorted(value)]}
    if isinstance(value, Enum) and cls in _ENUMS:
        return {"enum": [cls.__name__, value.name]}
    if names := _RECORD_FIELDS.get(cls):
        return {
            "record": [cls.__name__, [_encode(getattr(value, name)) for name in names]]
        }
    raise TypeError(f"unsupported header observation value: {cls.__name__}")


def _decode(value: Any) -> Any:
    if value is None or type(value) in (str, bool, int, float):
        return value
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError("malformed header observation value")
    tag, data = next(iter(value.items()))
    if not isinstance(data, list):
        raise ValueError("malformed tagged header observation value")
    match tag:
        case "attributed":
            return HeaderAttributedMap(*map(_decode, data))
        case "map":
            return {_decode(k): _decode(v) for k, v in data}
        case "tuple":
            return tuple(map(_decode, data))
        case "set":
            return frozenset(map(_decode, data))
        case "NativeRecordLayout":
            return NativeRecordLayout(*map(_decode, data))
        case "VirtualTableGroup":
            return VirtualTableGroup(*map(_decode, data))
        case "VirtualTableSlot":
            return VirtualTableSlot(*map(_decode, data))
        case "base":
            return DirectBase(*map(_decode, data))
        case "enum":
            name, member = data
            return _ENUM_NAMES[name][member]
        case "record":
            name, members = data
            cls = _RECORD_NAMES[name]
            values = dict(zip(_RECORD_FIELDS[cls], map(_decode, members), strict=True))
            if cls is InlineReach:
                # Validated like the stored fact, so a malformed entry misses.
                return InlineReach.from_json(values)
            return cls(**values)
        case _:
            raise ValueError("unknown header observation tag")


def _encode_field(value: Any) -> Any:
    """Encode collection rows on demand instead of building a second model."""
    cls = type(value)
    if cls is tuple:
        return {"tuple": LazySequence(lambda: map(_encode, value))}
    if cls is dict:
        return {
            "map": LazySequence(
                lambda: ([_encode(key), _encode(item)] for key, item in value.items())
            )
        }
    return _encode(value)


def _encode_observation(observation: HeaderAstFields) -> dict[str, Any]:
    return {
        "fields": LazyItems(
            _OBSERVATION_FIELDS,
            lambda name: _encode_field(getattr(observation, name)),
        ),
        "ir": semantic_ir_to_document(
            observation.semantic_ir, {}, stream_occurrences=True
        ),
    }


def _decode_observation(payload: Any) -> HeaderAstFields:
    raw = payload["fields"]
    if not isinstance(raw, dict) or raw.keys() != set(_OBSERVATION_FIELDS):
        raise ValueError("malformed header observation fields")
    decoded = {name: _decode(raw[name]) for name in _OBSERVATION_FIELDS}
    for name, record_type in _DECLARATION_TYPES.items():
        declarations = decoded[name]
        if not isinstance(declarations, tuple) or not all(
            isinstance(record, record_type) for record in declarations
        ):
            raise ValueError(f"malformed declaration collection: {name}")
    for name, declarations_name, entry_type in _PARALLEL_FIELDS:
        entries = decoded[name]
        if (
            not isinstance(entries, tuple)
            or (entries and len(entries) != len(decoded[declarations_name]))
            or not all(
                entry is None or isinstance(entry, entry_type) for entry in entries
            )
        ):
            raise ValueError(f"malformed declaration metadata: {name}")
    # Checked where the slot is assigned: a list or map that bypassed the
    # record decoder must miss, not reach policy.
    reach = decoded["cxx_inline_reach"]
    if reach is not None and not isinstance(reach, InlineReach):
        raise TypeError("malformed inline-reach observation")
    ir, _ = semantic_ir_from_document(payload["ir"])
    return HeaderAstFields(
        semantic_ir=ir if ir is not None else SemanticIR(), **decoded
    )


def load_or_observe(
    key: str,
    observe: Callable[[], HeaderAstFields],
    *,
    publish: bool = True,
    cacheable: Callable[[], bool],
) -> HeaderAstFields:
    """Read the observation under a dependency-checked parse key."""
    store = ast_cache_store(key, _CACHE_BACKEND)

    def lookup(*, evict_invalid: bool = False) -> HeaderAstFields | None:
        payload = store.lookup(key)
        if payload is None:
            return None
        try:
            return _decode_observation(payload)
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            if evict_invalid:
                store.evict(key)
            return None

    if (cached := lookup()) is not None:
        return cached
    if not publish or not AST_DISK_CACHE.enabled():
        return observe()

    # Two release profiles can share the same AST and observation. Recheck
    # after the lock so only the first worker normalizes and publishes it.
    with single_flight(f"ast:{_CACHE_BACKEND}:{key}"):
        if (cached := lookup(evict_invalid=True)) is not None:
            return cached
        observation = observe()
        if cacheable():
            try:
                store.publish(key, _encode_observation(observation), (), compact=True)
            except (TypeError, ValueError):
                pass
        return observation
