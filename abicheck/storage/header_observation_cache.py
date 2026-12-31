# SPDX-License-Identifier: Apache-2.0
"""Versioned storage for a neutral header observation (ADR-097 D3)."""

from __future__ import annotations

import pickle  # nosec B403 - _ModelUnpickler reads model value types only
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import is_dataclass
from enum import Enum
from hashlib import sha256
from io import BytesIO
from typing import Any

from ..model.declarations import Function, Variable
from ..model.entities import EnumType, RecordType
from ..model.frozen_mapping import FrozenMapping
from ..model.header_observation import HeaderAstFields
from ..model.header_spelling import SpellingChoice
from ..model.header_surface_inputs import ExportLookup
from ..model.inline_reach import InlineReach
from ..model.occurrence import OccurrenceId
from ..model.semantic_ir import CanonicalEntity, SemanticIR
from .acyclic_json import gc_paused
from .ast_cache_location import AST_DISK_CACHE, ast_cache_entry_path
from .atomic_file import atomic_write_chunks
from .cross_process_lock import single_flight

__all__ = ["load_or_observe"]

_CACHE_BACKEND = "header-observation-v6"
_SUFFIX = ".pickle"
_DIGEST_SIZE = sha256().digest_size

# The entry is private to one extractor build (its key holds the code
# fingerprint) and keeps internal fields that bind it under another export
# table. A release decodes it once per member and side. On oneMKL a JSON
# document of it was 265 MB and took 9 s and 3.7 GB to decode; the pickle is
# 121 MB and takes 2 s.
_PROTOCOL = 5
_MODEL_PACKAGE = f"{__name__.split('.', 1)[0]}.model."
#: What an entry may name: a value type of the model layer, never a function.
_VALUE_BASES = (Enum, tuple, frozenset, Mapping)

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


class _ModelUnpickler(pickle.Unpickler):
    """Keeps an entry data-only: it can name model value types and nothing else."""

    def find_class(self, module: str, name: str) -> Any:
        if module.startswith(_MODEL_PACKAGE):
            cls = super().find_class(module, name)
            if isinstance(cls, type) and (
                is_dataclass(cls) or issubclass(cls, _VALUE_BASES)
            ):
                return cls
        raise pickle.UnpicklingError(f"not a model value type: {module}.{name}")


def _encode_observation(observation: HeaderAstFields) -> tuple[bytes, bytes]:
    payload = pickle.dumps(observation, _PROTOCOL)
    return payload, sha256(payload).digest()


def _decode_observation(payload: bytes) -> HeaderAstFields:
    """The observation in *payload*; raises on anything else."""
    fields = _ModelUnpickler(BytesIO(payload)).load()
    if not isinstance(fields, HeaderAstFields):
        raise TypeError("not a header observation")
    if not isinstance(fields.semantic_ir, SemanticIR):
        raise TypeError("malformed semantic IR")
    occurrences = fields.semantic_ir.occurrences
    if not isinstance(occurrences, FrozenMapping) or not all(
        isinstance(key, OccurrenceId) and isinstance(entity, CanonicalEntity)
        for key, entity in occurrences.items()
    ):
        raise TypeError("malformed semantic IR occurrences")
    for name, record_type in _DECLARATION_TYPES.items():
        declarations = getattr(fields, name)
        if not isinstance(declarations, tuple) or not all(
            isinstance(record, record_type) for record in declarations
        ):
            raise ValueError(f"malformed declaration collection: {name}")
    for name, declarations_name, entry_type in _PARALLEL_FIELDS:
        entries = getattr(fields, name)
        if (
            not isinstance(entries, tuple)
            or (entries and len(entries) != len(getattr(fields, declarations_name)))
            or not all(
                entry is None or isinstance(entry, entry_type) for entry in entries
            )
        ):
            raise ValueError(f"malformed declaration metadata: {name}")
    reach = fields.cxx_inline_reach
    if reach is not None:
        if not isinstance(reach, InlineReach):
            raise TypeError("malformed inline-reach observation")
        # Validated like the stored fact, so a malformed entry misses.
        InlineReach.from_json(reach.to_json())
    return fields


def load_or_observe(
    key: str,
    observe: Callable[[], HeaderAstFields],
    *,
    publish: bool = True,
    cacheable: Callable[[], bool],
) -> HeaderAstFields:
    """Read the observation under a dependency-checked parse key."""
    entry = ast_cache_entry_path(key, _CACHE_BACKEND, _SUFFIX)

    def lookup(*, evict_invalid: bool = False) -> HeaderAstFields | None:
        try:
            payload = entry.read_bytes()
        except OSError:
            return None
        try:
            # Check bytes before unpickling. Damage can leave a valid pickle
            # with incorrect field values. Publishing the digest in the same
            # file also keeps readers from seeing two different generations.
            if (
                len(payload) <= _DIGEST_SIZE
                or sha256(memoryview(payload)[:-_DIGEST_SIZE]).digest()
                != payload[-_DIGEST_SIZE:]
            ):
                raise ValueError("invalid header observation digest")
            # Millions of objects, none of them garbage yet.
            # The pickle decoder stops before the appended digest.
            with gc_paused():
                return _decode_observation(payload)
        except Exception:  # noqa: BLE001 -- damaged bytes raise anything
            if evict_invalid:
                with suppress(OSError):
                    entry.unlink(missing_ok=True)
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
            with suppress(
                OSError, TypeError, AttributeError, RecursionError, pickle.PicklingError
            ):
                atomic_write_chunks(entry, _encode_observation(observation))
        return observation
