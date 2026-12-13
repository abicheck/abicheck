# SPDX-License-Identifier: Apache-2.0
"""Compare device functions whose implementations are required by SYCL kernels."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.sycl_facts import SpirvEntryPoints


def compare_standalone_spirv_exports(
    before: SpirvEntryPoints, after: SpirvEntryPoints
) -> list[Change]:
    old, new = before.function_exports, after.function_exports
    if before.target != after.target or old is None or new is None:
        return []
    target = before.target
    changes = [
        make_change(
            ChangeKind.SYCL_DEVICE_EXPORT_REMOVED, symbol=name, field_name=target
        )
        for name in sorted(old.keys() - new.keys())
    ]
    for name in sorted(old.keys() & new.keys()):
        previous, current = old[name], new[name]
        if previous is not None and current is not None and previous != current:
            changes.append(
                make_change(
                    ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
                    symbol=name,
                    field_name=target,
                    old=previous,
                    new=current,
                    description=f"SYCL device function {name} on {target} changed its signature.",
                )
            )
    return changes


def compare_standalone_spirv_globals(
    before: SpirvEntryPoints, after: SpirvEntryPoints
) -> list[Change]:
    if before.target != after.target:
        return []
    changes = []
    for role, old, new in (
        ("import", before.global_imports, after.global_imports),
        ("export", before.global_exports, after.global_exports),
    ):
        if old is None or new is None:
            continue
        builtins = (
            (before.global_import_builtins, after.global_import_builtins)
            if role == "import"
            else None
        )
        changes.extend(_global_type_changes(old, new, before.target, role, builtins))
        if role == "export":
            changes.extend(
                make_change(
                    ChangeKind.SYCL_DEVICE_EXPORT_REMOVED,
                    symbol=name,
                    field_name=before.target,
                    description=f"SPIR-V global export {name} was removed.",
                )
                for name in sorted(old.keys() - new.keys())
            )
    return changes


_CROSS_WORKGROUP, _INPUT = 5, 1  # SPIR-V StorageClass values
_BUILTIN_NAMES = {
    24: "NumWorkgroups",
    25: "WorkgroupSize",
    26: "WorkgroupId",
    27: "LocalInvocationId",
    28: "GlobalInvocationId",
    31: "GlobalSize",
    32: "EnqueuedWorkgroupSize",
    33: "GlobalOffset",
    34: "GlobalLinearId",
    36: "SubgroupSize",
    37: "SubgroupMaxSize",
    38: "NumSubgroups",
    39: "NumEnqueuedSubgroups",
    40: "SubgroupId",
    41: "SubgroupLocalInvocationId",
}


def _storage(signature: str) -> tuple[str, int] | None:
    shape, separator, storage = signature.rpartition(" storage=")
    return (
        (shape, int(storage))
        # A SPIR-V StorageClass is a 32-bit word: at most ten decimal digits.
        if separator and len(storage) <= 10 and storage.isascii() and storage.isdigit()
        else None
    )


def _builtin_storage_change(
    name: str,
    previous: str,
    current: str,
    old_builtins: dict[str, int | None] | None,
    new_builtins: dict[str, int | None] | None,
    target: str,
) -> Change | None:
    """Classify a CrossWorkgroup -> Input move of one SPIR-V BuiltIn import.

    The rule needs the new image to decorate the import ``BuiltIn b`` with
    the same value type. When the old image is proven to carry the same
    ``BuiltIn b``, the move is compatible. When the old snapshot predates
    the BuiltIn read, the missing fact is reported as a risk. Any other case
    (undecorated import, different BuiltIn, type change) stays a type change.
    """
    old, new = _storage(previous), _storage(current)
    if (
        old is None
        or new is None
        or old != (new[0], _CROSS_WORKGROUP)
        or new[1] != _INPUT
        or new_builtins is None
        or (builtin := new_builtins.get(name)) is None
    ):
        return None
    label = _BUILTIN_NAMES.get(builtin, str(builtin))
    if old_builtins is None:
        kind = ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_UNVERIFIED
        description = (
            f"SPIR-V import {name} on {target} moved from CrossWorkgroup (5) to "
            f"Input (1) storage with unchanged type {new[0]}. The new image "
            f"decorates it BuiltIn {label}; the old snapshot did not record "
            "SPIR-V BuiltIn decorations, so it cannot prove the old import was "
            "the same built-in. Re-capture the baseline to settle it."
        )
    elif old_builtins.get(name) == builtin:
        kind = ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_CHANGED
        description = (
            f"SPIR-V import {name} on {target} moved from CrossWorkgroup (5) to "
            f"Input (1) storage. Both images decorate it BuiltIn {label} with "
            f"type {new[0]}, so the device runtime supplies the same value."
        )
    else:
        return None
    return make_change(
        kind,
        symbol=name,
        field_name=target,
        old=previous,
        new=current,
        description=description,
    )


def _global_type_changes(
    old: dict[str, str | None],
    new: dict[str, str | None],
    target: str,
    role: str,
    builtins: tuple[dict[str, int | None] | None, dict[str, int | None] | None]
    | None = None,
) -> list[Change]:
    changes = []
    for name in sorted(old.keys() & new.keys()):
        previous, current = old[name], new[name]
        if previous is None or current is None or previous == current:
            continue
        reclassified = (
            _builtin_storage_change(name, previous, current, *builtins, target)
            if builtins is not None and role == "import"
            else None
        )
        changes.append(
            reclassified
            or make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=name,
                field_name=target,
                old=previous,
                new=current,
                description=f"SPIR-V global {role} {name} changed its data ABI.",
            )
        )
    return changes


def compare_image_global_linkage(
    before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> list[Change]:
    def inventory(
        rows: list[dict[str, Any]],
    ) -> dict[tuple[str, tuple[str, ...]], dict[str, Any] | None]:
        matched: dict[tuple[str, tuple[str, ...]], dict[str, Any] | None] = {}
        for row in rows:
            if not row["kernels"]:
                continue  # A library-only image has no stable matching key here.
            key = row["target"], tuple(sorted(row["kernels"]))
            matched[key] = None if key in matched else row
        return matched

    old, new = inventory(before), inventory(after)
    changes = []
    for key in sorted(old.keys() & new.keys()):
        previous, current = old[key], new[key]
        if previous is None or current is None:
            continue
        for part, role in (("imports", "import"), ("exports", "export")):
            if previous[part] is not None and current[part] is not None:
                builtins = (
                    (previous.get("import_builtins"), current.get("import_builtins"))
                    if role == "import"
                    else None
                )
                changes.extend(
                    _global_type_changes(
                        previous[part], current[part], key[0], role, builtins
                    )
                )
    return changes


@dataclass(frozen=True)
class _Calls:
    defined: frozenset[str]
    required: frozenset[str]
    announced: frozenset[str] | None
    signatures: dict[str, str]
    definitions: dict[str, str]


@dataclass
class _LinkageInventory:
    calls: dict[tuple[str, str], _Calls | None] = field(default_factory=dict)
    providers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    registered_providers: dict[str, set[str]] = field(
        default_factory=lambda: defaultdict(set)
    )
    unread_targets: set[str | None] = field(default_factory=set)
    signatures: dict[tuple[str, str], set[str | None]] = field(
        default_factory=lambda: defaultdict(set)
    )


_PARAMETER_EXTENSION = re.compile(r" (?:zeroext|signext)(?=,|\))")


def _image_signatures(
    image: dict[str, Any], field: str, extensions_available: bool
) -> dict[str, str]:
    signatures: dict[str, str] = image.get(field, {})
    if extensions_available:
        return signatures
    return {
        name: _PARAMETER_EXTENSION.sub("", signature)
        for name, signature in signatures.items()
    }


def _inventory(
    rows: list[dict[str, Any]], unqualified_targets: set[str]
) -> _LinkageInventory:
    inventory = _LinkageInventory()
    for row in rows:
        image = row.get("kernel_linkage")
        if image is None:
            inventory.unread_targets.add(
                (row.get("kernel_arguments") or {}).get("target")
            )
            continue
        if image.get("registered") is False:
            continue  # A wrapper with a known-empty registry cannot supply a function.
        target = image["target"]
        extensions_available = target not in unqualified_targets
        exports = _image_signatures(image, "export_signatures", extensions_available)
        declared = row.get("exported_symbols")
        if declared is None:
            inventory.unread_targets.add(target)
        elif image.get("registered") is True:
            proven = set(declared).intersection(image["exports"])
            inventory.providers[target].update(proven)
            inventory.registered_providers[target].update(proven)
            for name in proven:
                inventory.signatures[target, name].add(exports.get(name))
        else:
            # Older snapshots do not establish how the wrapper registered this image.
            inventory.providers[target].update(image["exports"])
            inventory.providers[target].update(declared)
            for name in set(image["exports"]).union(declared):
                inventory.signatures[target, name].add(None)
        declared_imports = image.get("declared_imports")
        imports = _image_signatures(image, "import_signatures", extensions_available)
        for kernel in row["kernels"]:
            calls = image["kernels"].get(kernel, {})
            required = frozenset(calls.get("required", ()))
            defined = frozenset(calls.get("defined", ()))
            linkage = _Calls(
                defined,
                required,
                required.intersection(declared_imports)
                if declared_imports is not None
                else None,
                {name: imports[name] for name in required if name in imports},
                {name: exports[name] for name in defined if name in exports},
            )
            key = (target, kernel)
            inventory.calls[key] = (
                linkage if inventory.calls.get(key, linkage) == linkage else None
            )
    return inventory


def _provided_signatures(
    before: _LinkageInventory, after: _LinkageInventory, unread: set[str | None]
) -> dict[tuple[str, str], Change]:
    changes = {}
    for key in sorted(before.signatures.keys() & after.signatures.keys()):
        target, name = key
        previous, current = before.signatures[key], after.signatures[key]
        if target in unread or len(previous) != 1 or len(current) != 1:
            continue
        old, new = next(iter(previous)), next(iter(current))
        if old and new and old != new:
            changes[key] = make_change(
                ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
                symbol=name,
                field_name=target,
                old=old,
                new=new,
                description=f"SYCL device function {name} on {target} changed its signature.",
            )
    return changes


def compare_sycl_linkage(
    old: list[dict[str, Any]],
    new: list[dict[str, Any]],
    reported_exports: set[str],
) -> list[Change]:
    # Older ELF snapshots did not observe integer extension decorations.
    # Compare only common facts when either side lacks evidence for a target.
    unqualified_targets = {
        image["target"]
        for row in (*old, *new)
        if (image := row.get("kernel_linkage"))
        and image.get("registered") is not False
        and (image.get("export_signatures") or image.get("import_signatures"))
        and image.get("parameter_extensions_observed") is not True
    }
    before, after = (
        _inventory(old, unqualified_targets),
        _inventory(new, unqualified_targets),
    )
    unread = before.unread_targets | after.unread_targets
    if None in unread:
        return []
    direct = _provided_signatures(before, after, unread)
    changes = list(direct.values())
    for target, kernel in sorted(before.calls.keys() & after.calls.keys()):
        previous = before.calls[target, kernel]
        current = after.calls[target, kernel]
        if previous is None or current is None or target in unread:
            continue
        supplied = before.registered_providers[target].intersection(
            previous.announced or ()
        )
        available = after.providers[target]
        if current.announced is not None:
            available = available.intersection(current.announced)
        lost = (
            ((previous.defined | supplied) & current.required)
            - available
            - reported_exports
        )
        for name in sorted(lost):
            changes.append(
                make_change(
                    ChangeKind.SYCL_DEVICE_EXPORT_REMOVED,
                    symbol=name,
                    field_name=f"{kernel} on {target}",
                    old="defined" if name in previous.defined else "provided",
                    new="required",
                    description=(
                        f"SYCL kernel {kernel} on {target} lost its device-side "
                        f"provider for function {name}."
                    ),
                )
            )
        for name in sorted(available.intersection(current.announced or ())):
            signature = current.signatures.get(name)
            offered = after.signatures.get((target, name), set())
            if (
                (target, name) in direct
                or not signature
                or not offered
                or None in offered
                or signature in offered
            ):
                continue
            old_signature = previous.signatures.get(name)
            old_offered = before.signatures.get((target, name), set())
            was_announced = name in (previous.announced or ())
            offered_text = " | ".join(sorted(s for s in offered if s is not None))
            if (
                old_signature
                and old_signature != signature
                and was_announced
                and old_offered == {old_signature}
            ):
                old_value, new_value = old_signature, signature
                description = (
                    f"SYCL kernel {kernel} on {target} changed its import for {name} "
                    f"to {signature}. Registered providers offer {offered_text}."
                )
            elif previous.definitions.get(name) == signature or (
                was_announced
                and old_signature == signature
                and signature in old_offered
            ):
                old_value, new_value = signature, offered_text
                description = f"SYCL kernel {kernel} on {target} requires a different signature for {name}."
            else:
                continue
            changes.append(
                make_change(
                    ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
                    symbol=name,
                    field_name=f"{kernel} on {target}",
                    old=old_value,
                    new=new_value,
                    description=description,
                )
            )
    return changes
