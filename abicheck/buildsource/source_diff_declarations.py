# SPDX-License-Identifier: Apache-2.0
"""Match retained L4 declarations and compare their direct variadic reads."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .fact_set import FactCompatibility
from .source_abi import EVIDENCE_TIER_L4, SourceAbiSurface, SourceEntity


def source_location(entity: SourceEntity) -> str:
    """Render a source location stamped with the L4 evidence-tier boundary (D10)."""
    base = ""
    if entity.source_location and entity.source_location.path:
        base = entity.source_location.path
        if entity.source_location.line:
            base += f":{entity.source_location.line}"
    return f"{base} [{EVIDENCE_TIER_L4}]" if base else f"[{EVIDENCE_TIER_L4}]"


def by_identity(entities: list[SourceEntity]) -> dict[str, SourceEntity]:
    """Index entities by stable identity so C++ overloads stay distinct.

    Keying by ``qualified_name`` alone would collapse overloads (``f(int)`` and
    ``f(double)`` share a name), dropping all but the last and risking comparing
    two different overloads across versions. ``SourceEntity.identity()`` keys by
    mangled name when present, falling back to ``qualified_name#signature_hash``
    (or the bare qualified name when there is no signature), so each overload —
    including unmangled ones like castxml's constructors — is matched to its own
    counterpart.

    When two entities share one identity — clang emits both the in-class
    *declaration* (which carries the default argument) and the out-of-line inline
    *definition* (no default) of the same constructor/method — prefer the one
    that carries the richer value/body/type information, so a default-argument
    change on an inline-defined member is not masked by the value-less definition
    overwriting it (Codex review #339, P2).
    """
    out: dict[str, SourceEntity] = {}
    for e in entities:
        key = e.identity()
        if not key:
            continue
        prev = out.get(key)
        if prev is None or _richer(e, prev):
            out[key] = e
    return out


def _richer(candidate: SourceEntity, current: SourceEntity) -> bool:
    """Whether ``candidate`` carries more comparable detail than ``current``.

    Breaks identity collisions toward the entity that actually bears the
    value/body/type fingerprint the diff compares, rather than keeping the last
    one seen.
    """

    def _score(e: SourceEntity) -> int:
        return sum(bool(v) for v in (e.value, e.body_hash, e.type_hash))

    return _score(candidate) > _score(current)


def diff_variadic_reads(
    old: SourceAbiSurface, new: SourceAbiSurface, compat: FactCompatibility
) -> list[Change]:
    if (
        not compat.structured_facts_comparable
        or not old.variadic_reads
        or not new.variadic_reads
    ):
        return []
    old_exports = old.mappings.get("source_decl_to_binary_symbol", {})
    new_exports = new.mappings.get("source_decl_to_binary_symbol", {})
    old_decls = by_identity(old.reachable_declarations)
    new_decls = by_identity(new.reachable_declarations)
    changes = []
    seen = set()
    for identity in sorted(old_decls.keys() & new_decls.keys()):
        before, after = old_decls[identity], new_decls[identity]
        symbol = old_exports.get(identity)
        if (
            not symbol
            or symbol in seen
            or symbol != new_exports.get(identity)
            or before.kind != "function"
            or after.kind != "function"
            or before.signature_hash != after.signature_hash
        ):
            continue
        seen.add(symbol)
        old_cases = {
            "": old.variadic_reads.get(symbol, ""),
            **old.variadic_cases.get(symbol, {}),
        }
        new_cases = {
            "": new.variadic_reads.get(symbol, ""),
            **new.variadic_cases.get(symbol, {}),
        }
        for selector in sorted(old_cases.keys() & new_cases.keys()):
            old_type, new_type = old_cases[selector], new_cases[selector]
            if not old_type or not new_type or old_type == new_type:
                continue
            index, _, value = selector.partition(":")
            label = f"parameter[{index}] == {value}" if selector else ""
            changes.append(
                Change(
                    kind=ChangeKind.SOURCE_VARIADIC_READ_TYPE_CHANGED,
                    symbol=symbol,
                    field_name=label or None,
                    description=(
                        f"{symbol!r} reads its unnamed argument as {new_type!r} "
                        f"instead of {old_type!r}"
                        + (f" for {label}" if label else "")
                        + ", with the same public prototype. Replay callers compiled "
                        "against the old variadic contract."
                    ),
                    old_value=old_type,
                    new_value=new_type,
                    source_location=source_location(after),
                )
            )
    return changes
