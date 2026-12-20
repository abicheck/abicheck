# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Checker-independent structural surface diff (ADR-096 D1, D4; slice S1).

Compares the serialized public-surface projection of two snapshots field
by field and records every difference as ``(entity, field_path, old, new)``.
It does not classify, judge or gate: it only says that something differs,
so the differences no finding explains can be measured.

The inputs are the plain mappings ``storage`` serializes a snapshot to;
this module imports nothing from ``storage`` (ADR-061: ``compare -> model``
only). Lists of records are matched by entity identity, not by position,
so reordering a header never reads as a change.

The comparison workflow exposes this to the standalone residual audit and
ABIForge diagnostics (ADR-096).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from abicheck.compare.surface_names import name_key
from abicheck.model.synthetic_key import is_synthetic_dtor_key

#: Snapshot sections that carry the public surface. Everything else
#: (provenance, debug/toolchain context, build pack, layout scope, the
#: derived surface graph and semantic IR) describes *how* a snapshot was
#: extracted or is derived from these sections, so diffing it would count
#: one change several times or count extraction noise as surface change.
SURFACE_SECTIONS: tuple[str, ...] = ("declarations", "types", "binary")

#: Fields with no contract meaning (ADR-096 D4). Each entry carries its
#: reason; a field is never excluded merely because no detector reads it.
NOISE_FIELDS: Mapping[str, str] = {
    "source_location": "header line/file position; moving a declaration is not an API change",
    "source_file": "header path of a declaration; a path is not part of the contract",
    "source_line": "header line number",
    "source_header": "which header file a declaration came from; a path, not the contract",
    "source_header_fact": "fact form of source_header",
    "location": "header position",
    "diagnostics": "extractor diagnostics attached to a fact, not the fact",
    "producer": "which extractor produced a fact, not the fact",
    "source_path": "filesystem path of the analysed binary",
    "source_mtime": "file modification time of the analysed binary",
    "source_mtime_epoch": "whether the mtime was normalised",
    "source_size": "byte size of the analysed binary",
    "build_id": "linker build-id; differs on every rebuild",
    "build_mode": "how the binary was built, recorded for diagnostics",
    "file_offset": "position inside the binary file",
    "binary_sha256": "hash of the whole file; differs on any rebuild, carries no surface fact",
    "value_alignment": "alignment of a symbol's load address, a property of where the linker placed it",
    "abicheck.elf_rdi_load32_offsets": "machine-code displacements only corroborate a risk when joined to a public layout",
    "code_hash": "hash of a function's machine code; a body change is not a surface change",
    "section_offsets": "positions inside the binary file",
}

#: Keys that identify a record inside a list, tried in order. The first key
#: present on every record of both lists, with unique values, is used.
_IDENTITY_KEYS: tuple[str, ...] = (
    "mangled",
    "entity_id",
    "qualified_name",
    "name",
    "symbol",
    "id",
)


@dataclass(frozen=True)
class SurfaceDifference:
    """One field that differs between the two surface projections.

    ``entity`` is the chain of record identities from the section root to
    the differing field (``("declarations", "functions", "_Z3fooi")``);
    ``field_path`` is the dotted path below the innermost record.
    ``old``/``new`` are ``None`` for an added/removed record or field.
    """

    entity: tuple[str, ...]
    field_path: str
    old: Any
    new: Any

    @property
    def kind(self) -> str:
        if self.old is None and self.new is not None:
            return "added"
        if self.new is None and self.old is not None:
            return "removed"
        return "changed"

    @property
    def section(self) -> str:
        return self.entity[0] if self.entity else ""


def _identity_text(value: Any) -> str:
    if isinstance(value, Mapping):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def _identity_key(*sides: Sequence[Mapping[str, Any]]) -> str | None:
    """The identity key every record on each side carries.

    A key unique within each side is preferred. When none is, the first key
    every record carries is used anyway: a snapshot can hold one name twice
    (a function emitted in several translation units), and keying by name
    with repeats still pairs every other record, where an unkeyed list would
    read the whole family as a single changed value.
    """
    present: str | None = None
    for key in _IDENTITY_KEYS:
        usable = True
        unique = True
        for records in sides:
            values = [r.get(key) for r in records]
            if any(v is None or v == "" for v in values):
                usable = False
                break
            texts = [_identity_text(v) for v in values]
            if len(set(texts)) != len(texts):
                unique = False
        if not usable:
            continue
        if unique:
            return key
        if present is None:
            present = key
    return present


def _all_records(items: Sequence[Any]) -> bool:
    return bool(items) and all(isinstance(i, Mapping) for i in items)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


#: Fields that are noise only on a code symbol: a function's byte size
#: follows its body and the optimiser, not its contract.
#: On a data object the same fields are layout and stay compared.
CODE_SYMBOL_NOISE_FIELDS: Mapping[str, str] = {
    "size": "machine-code size of a function symbol",
}
_CODE_SYMBOL_TYPES = frozenset({"func", "ifunc", "gnu_ifunc"})


def _noise_key(key: Any) -> str | None:
    """The NOISE_FIELDS entry *key* names, by itself or as a dotted
    extension name (``abicheck.binary_sha256``)."""
    text = str(key)
    if text in NOISE_FIELDS:
        return text
    tail = text.rsplit(".", 1)[-1]
    return tail if tail in NOISE_FIELDS else None


def _strip_noise(value: Any) -> Any:
    if isinstance(value, Mapping):
        code = str(value.get("sym_type", "")).lower() in _CODE_SYMBOL_TYPES
        return {
            k: _strip_noise(v)
            for k, v in value.items()
            if _noise_key(k) is None and not (code and k in CODE_SYMBOL_NOISE_FIELDS)
        }
    if isinstance(value, list):
        return [_strip_noise(v) for v in value]
    return value


def _scope_segment_text(segment: Any) -> str:
    """A stored scope segment as C++ spells it (``mylib``, ``(anonymous
    namespace #0)``); any other shape as canonical JSON, never ``repr``."""
    if isinstance(segment, Mapping):
        if segment.get("name"):
            return str(segment["name"])
        if segment.get("kind") == "anonymous":
            return f"(anonymous {segment.get('scope_kind', '')} #{segment.get('ordinal', '')})"
    return _identity_text(segment)


def _record_label(record: Mapping[str, Any], key: str) -> str:
    value = record[key]
    if key == "entity_id" and isinstance(value, Mapping):
        scope = "::".join(_scope_segment_text(s) for s in value.get("scope") or ())
        leaf = str(value.get("leaf_name", ""))
        label = f"{scope}::{leaf}" if scope else leaf
        return f"{value.get('kind', '')}:{label}" if value.get("kind") else label
    return _identity_text(value)


def _diff_lists(
    old: list[Any], new: list[Any], entity: tuple[str, ...], path: str
) -> Iterator[SurfaceDifference]:
    if (
        (_all_records(old) or not old)
        and (_all_records(new) or not new)
        and (old or new)
    ):
        key = _identity_key(old, new)
        if key is not None:
            old_by: dict[str, list[Any]] = {}
            new_by: dict[str, list[Any]] = {}
            for r in old:
                old_by.setdefault(_record_label(r, key), []).append(r)
            for r in new:
                new_by.setdefault(_record_label(r, key), []).append(r)
            base = (*entity, path) if path else entity
            for label in sorted(old_by.keys() | new_by.keys()):
                olds, news = old_by.get(label, []), new_by.get(label, [])
                if len(olds) <= 1 and len(news) <= 1:
                    yield from _diff_values(
                        olds[0] if olds else None,
                        news[0] if news else None,
                        (*base, label),
                        "",
                        record=True,
                    )
                elif sorted(map(_canonical, olds)) != sorted(map(_canonical, news)):
                    # A repeated name: its copies have no identity of their
                    # own, so they compare as a multiset under that name.
                    yield SurfaceDifference(
                        (*base, label), "", olds or None, news or None
                    )
            return
    # Unkeyed list: compare as a multiset of canonical values, so element
    # order (an unordered set serialized as a list) never reads as a change.
    old_c = sorted(_canonical(v) for v in old)
    new_c = sorted(_canonical(v) for v in new)
    if old_c != new_c:
        yield SurfaceDifference(entity, path, old, new)


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _diff_values(
    old: Any,
    new: Any,
    entity: tuple[str, ...],
    path: str,
    *,
    record: bool = False,
    family: bool | None = None,
) -> Iterator[SurfaceDifference]:
    if old is None and new is None:
        return
    if old is None or new is None:
        present = new if old is None else old
        if isinstance(present, (Mapping, list)) and not present:
            # Below a header extension, present-but-empty is evidence (the
            # producer looked and found none: ``final_member_functions``'
            # empty ``final`` list) and absent is "not collected", so the
            # two states differ. Elsewhere producers omit an empty table,
            # and an empty container and nothing hold the same entities.
            if path.split(".", 1)[0] == "extensions":
                yield SurfaceDifference(entity, path, old, new)
            return
        # A section, a declaration family or a header extension present on
        # one side only is opened up, so each record or named entry it holds
        # shows on its own; a record or named entry stays one added/removed
        # difference.
        if family is None:
            # Below a header extension every map is keyed by entity, so it
            # opens at any depth.
            family = "." not in path or path.split(".", 1)[0] == "extensions"
        if not record and family and isinstance(present, (Mapping, list)):
            empty: Any = {} if isinstance(present, Mapping) else []
            yield from _diff_values(
                empty if old is None else old,
                empty if new is None else new,
                entity,
                path,
            )
            return
        yield SurfaceDifference(entity, path, old, new)
        return
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        for key in sorted(old.keys() | new.keys(), key=str):
            if _noise_key(key) is not None:
                continue
            yield from _diff_values(
                old.get(key), new.get(key), entity, _join(path, str(key))
            )
        return
    if isinstance(old, list) and isinstance(new, list):
        yield from _diff_lists(old, new, entity, path)
        return
    if old != new:
        yield SurfaceDifference(entity, path, old, new)


def surface_differences(
    old_doc: Mapping[str, Any],
    new_doc: Mapping[str, Any],
    *,
    sections: Iterable[str] = SURFACE_SECTIONS,
) -> list[SurfaceDifference]:
    """Every surface field that differs between two serialized snapshots.

    *old_doc*/*new_doc* are snapshot documents as ``storage`` writes them
    (``{"sections": {name: {"payload": {...}, "extensions": {...}}}}``). A section missing on
    one side is compared against an empty payload, so its whole content
    shows as added or removed rather than being skipped.
    """
    out: list[SurfaceDifference] = []
    old_sections = old_doc.get("sections") or {}
    new_sections = new_doc.get("sections") or {}
    for name in sections:
        old_section = old_sections.get(name) or {}
        new_section = new_sections.get(name) or {}
        # Header extensions carry surface facts too (ADR-062 D19), so they
        # are compared alongside the payload, not skipped.
        old_payload = _strip_noise(old_section.get("payload") or {})
        new_payload = _strip_noise(new_section.get("payload") or {})
        out.extend(_diff_values(old_payload, new_payload, (name,), ""))
        # An extension's name is dotted (``abicheck.record_call_traits``), so
        # each extension is a family of its own, opened like a payload one.
        old_ext = _strip_noise(old_section.get("extensions") or {})
        new_ext = _strip_noise(new_section.get("extensions") or {})
        for ext in sorted(old_ext.keys() | new_ext.keys(), key=str):
            if _noise_key(ext) is not None:
                continue
            out.extend(
                _diff_values(
                    old_ext.get(ext),
                    new_ext.get(ext),
                    (name,),
                    f"extensions.{ext}",
                    family=True,
                )
            )
    return out


def entity_names(diff: SurfaceDifference) -> frozenset[str]:
    """Names a finding may use to refer to *diff*'s entity.

    Every record label on the entity chain below the section and family
    (the mangled name, ``kind:scope::leaf`` and its bare and qualified
    forms), so a finding about a function, its parameter or its owning
    type can be matched to the difference.
    """
    names: set[str] = set()
    # Name-keyed maps (``typedefs.handle_t``, extension facts keyed by
    # entity) put the entity name in the field path, not the record chain.
    path_parts = [p for p in diff.field_path.split(".") if p] if diff.field_path else []
    for label in (*diff.entity[2:], *path_parts):
        names.add(label)
        if is_synthetic_dtor_key(label):
            # ``~ns::T`` names the destructor, never the record ``T``.
            key = name_key(label[1:])
            if key:
                names.add("~" + key[-1])
            continue
        # Strip a ``kind:`` label prefix, never the first ``:`` of a ``::``.
        kind, sep, rest = label.partition(":")
        bare = rest if sep and kind and rest and rest[0] != ":" else label
        names.add(bare)
        key = name_key(bare)
        if key:
            names.add(key[-1])
    return frozenset(n for n in names if n)


__all__ = [
    "CODE_SYMBOL_NOISE_FIELDS",
    "NOISE_FIELDS",
    "SURFACE_SECTIONS",
    "SurfaceDifference",
    "entity_names",
    "surface_differences",
]
