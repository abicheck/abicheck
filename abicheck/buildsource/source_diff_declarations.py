# SPDX-License-Identifier: Apache-2.0
"""Match retained L4 declarations and compare their bounded source facts."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .fact_set import FactCompatibility
from .source_abi import EVIDENCE_TIER_L4, SourceAbiSurface, SourceEntity
from .source_abi_payload import (
    EXCEPTION_CALLBACK_SCHEDULE,
    TLS_CALLBACK_SCHEDULE,
    TLS_FIRST_CALL,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot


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


def _retained_exports(
    old: SourceAbiSurface, new: SourceAbiSurface
) -> Iterator[tuple[str, SourceEntity]]:
    old_exports = old.mappings.get("source_decl_to_binary_symbol", {})
    new_exports = new.mappings.get("source_decl_to_binary_symbol", {})
    old_decls = by_identity(old.reachable_declarations)
    new_decls = by_identity(new.reachable_declarations)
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
        yield symbol, after


def _selector_label(selector: str) -> str:
    index, _, value = selector.partition(":")
    return f"parameter[{index}] == {value}" if selector else ""


def diff_variadic_reads(
    old: SourceAbiSurface, new: SourceAbiSurface, compat: FactCompatibility
) -> list[Change]:
    if (
        not compat.structured_facts_comparable
        or not old.variadic_reads
        or not new.variadic_reads
    ):
        return []
    changes = []
    for symbol, after in _retained_exports(old, new):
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
            label = _selector_label(selector)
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


def diff_parameter_effects(
    old: SourceAbiSurface,
    new: SourceAbiSurface,
    compat: FactCompatibility,
    gnu_tls: bool = False,
) -> list[Change]:
    if not compat.structured_facts_comparable or not (
        old.parameter_effects and new.parameter_effects
    ):
        return []
    changes = []
    for symbol, after in _retained_exports(old, new):
        before_cases = old.parameter_effects.get(symbol, {})
        after_cases = new.parameter_effects.get(symbol, {})
        old_schedule = before_cases.get(TLS_CALLBACK_SCHEDULE)
        new_schedule = after_cases.get(TLS_CALLBACK_SCHEDULE)
        if gnu_tls and old_schedule and new_schedule and old_schedule != new_schedule:
            changes.append(
                Change(
                    kind=ChangeKind.SOURCE_PARAMETER_EFFECT_CHANGED,
                    symbol=symbol,
                    field_name="thread callback schedule",
                    description=(
                        f"Callbacks registered by {symbol!r} changed from {old_schedule!r} "
                        f"to {new_schedule!r} on glibc, for a callback that returns "
                        "without reentering the library."
                    ),
                    old_value=old_schedule,
                    new_value=new_schedule,
                    source_location=source_location(after),
                )
            )
        before_throw, after_throw = (
            cases.get(EXCEPTION_CALLBACK_SCHEDULE)
            for cases in (before_cases, after_cases)
        )
        if before_throw and after_throw and before_throw != after_throw:
            changes.append(
                Change(
                    kind=ChangeKind.SOURCE_PARAMETER_EFFECT_CHANGED,
                    symbol=symbol,
                    field_name="exception cleanup schedule",
                    description=(
                        f"The exception escaping {symbol!r} and its cleanup callbacks changed "
                        f"from {before_throw!r} to {after_throw!r} for a nonthrowing callback."
                    ),
                    old_value=before_throw,
                    new_value=after_throw,
                    source_location=source_location(after),
                )
            )
        if "" not in before_cases or "" not in after_cases:
            continue
        # Each summary admits at most one selector parameter. Comparing
        # different selector parameters would require a joint partition.
        selectors = before_cases.keys() | after_cases.keys()
        if len({key.partition(":")[0] for key in selectors if key}) > 1:
            continue
        for selector in sorted(selectors):
            before = before_cases.get(selector, before_cases[""])
            current = after_cases.get(selector, after_cases[""])
            if current == before:
                continue
            label = _selector_label(selector)
            changes.append(
                Change(
                    kind=ChangeKind.SOURCE_PARAMETER_EFFECT_CHANGED,
                    symbol=symbol,
                    field_name=label or None,
                    description=f"Direct calls on parameters of {symbol!r}"
                    + (f" for {label}" if label else "")
                    + f" changed from {before!r} to {current!r}.",
                    old_value=before,
                    new_value=current,
                    source_location=source_location(after),
                )
            )
    return changes


def gnu_tls_registration(snapshot: AbiSnapshot | None) -> bool:
    """A glibc GNU C++ thread-exit ABI anchor from the actual ELF operand."""
    elf = snapshot.elf if snapshot is not None else None
    return bool(
        elf is not None
        and elf.machine == "EM_X86_64"
        and elf.elf_class == 64
        and elf.has_tls_symbols
        and any(
            item.name == "__cxa_thread_atexit"
            and item.version.startswith("CXXABI_")
            and item.version_soname == "libstdc++.so.6"
            for item in elf.imports
        )
        and (
            "ld-linux-x86-64.so.2" in elf.needed
            or any(
                tag.startswith("GLIBC_")
                for tag in elf.versions_required.get("libc.so.6", ())
            )
        )
    )


def diff_scalar_histories(
    old: SourceAbiSurface, new: SourceAbiSurface, compat: FactCompatibility
) -> list[Change]:
    if not compat.structured_facts_comparable or not (
        old.scalar_histories and new.scalar_histories
    ):
        return []
    changes = []
    for symbol, after in _retained_exports(old, new):
        before_cases = old.scalar_histories.get(symbol, {})
        after_cases = new.scalar_histories.get(symbol, {})
        for trace in sorted(
            before_cases.keys() & after_cases.keys(), key=lambda s: (len(s), s)
        ):
            if trace == TLS_FIRST_CALL:
                label = "first call in a thread"
                condition = f"on the {label}."
            else:
                selections = trace.split(",")
                if len(selections) > 4 or any(
                    selector not in {"0", "1", "2"} for selector in selections
                ):
                    continue
                label = f"parameter[0] history ({', '.join(selections)})"
                condition = f"after {label} from the initial state."
            before, current = before_cases[trace], after_cases[trace]
            if before == current:
                continue
            changes.append(
                Change(
                    kind=ChangeKind.SOURCE_SCALAR_HISTORY_RETURN_CHANGED,
                    symbol=symbol,
                    field_name=label,
                    description=f"{symbol!r} returns {current!r} instead of {before!r} "
                    + condition,
                    old_value=before,
                    new_value=current,
                    source_location=source_location(after),
                )
            )
            break
    return changes


def diff_member_pointer_targets(
    old: SourceAbiSurface, new: SourceAbiSurface, compat: FactCompatibility
) -> list[Change]:
    if not compat.structured_facts_comparable or not (
        old.member_pointer_targets and new.member_pointer_targets
    ):
        return []
    changes = []
    for symbol, after in _retained_exports(old, new):
        before = old.member_pointer_targets.get(symbol, {}).get("")
        current = new.member_pointer_targets.get(symbol, {}).get("")
        if not before or not current or before == current:
            continue
        changes.append(
            Change(
                kind=ChangeKind.SOURCE_MEMBER_POINTER_TARGET_CHANGED,
                symbol=symbol,
                description=f"{symbol!r} changed its selected C++ member "
                f"from {before!r} to {current!r}.",
                old_value=before,
                new_value=current,
                source_location=source_location(after),
            )
        )
    return changes
