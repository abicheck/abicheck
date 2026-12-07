# SPDX-License-Identifier: Apache-2.0
"""Compare SYCL kernel launch requirements and the device-image inventory.

A kernel's requirements are those of every image that holds it (the runtime
checks the image's requirements before any of its kernels launches). A
requirement the new version adds narrows the devices or launch sizes that
work, so an existing consumer can fail; one it drops widens them. A kernel
present on one side only, or an unreadable value, decides nothing here.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import ElfMetadata

_SIZES = ("reqd_work_group_size", "reqd_sub_group_size")
# DPC++ ``sycl/info/aspects.def`` values of the SYCL 2020 aspects; another
# value is shown as its number.
_ASPECTS = {
    1: "cpu",
    2: "gpu",
    3: "accelerator",
    4: "custom",
    5: "fp16",
    6: "fp64",
    9: "image",
    10: "online_compiler",
    11: "online_linker",
    12: "queue_profiling",
    13: "usm_device_allocations",
    14: "usm_host_allocations",
    15: "usm_shared_allocations",
    17: "usm_system_allocations",
    25: "usm_atomic_host_allocations",
    26: "usm_atomic_shared_allocations",
    27: "atomic64",
    31: "host_debuggable",
    38: "emulated",
}


# A kernel a consumer can name: ``get_kernel_id<Name>()`` needs a type the
# consumer can spell. A local type (``_ZTSZ…``: a lambda or class declared in
# a function, the unnamed-lambda kernels ``-fsycl-unnamed-lambda`` names after
# their enclosing function, and a named kernel declared inside a function
# body) and the runtime's own ``sycl::_V1::detail``
# wrappers around one cannot be spelled outside the library, so their
# disappearance — a rename whenever the enclosing function's signature
# changes — loses nothing a consumer reached.
_UNNAMEABLE = (
    # AdaptiveCpp names every kernel after its lambda, never a name type.
    "_Z18__acpp_sscp_kernel",
    "_ZTSZ",
    "_ZTSN4sycl3_V16detail",
    "_ZN4sycl3_V16detail",
    "_ZNK4sycl3_V16detail",
)


def _nameable(kernel: str) -> bool:
    return not kernel.startswith(_UNNAMEABLE)


def _names(aspects: set[int]) -> str:
    return ", ".join(_ASPECTS.get(a, str(a)) for a in sorted(aspects)) or "none"


def _by_kernel(
    rows: list[dict[str, Any]], *, terminated: bool
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        for kernel in row.get("kernels", []):
            # Older readers returned the first 512 bytes even if the name
            # continued. There is no identity proof at that exact length.
            if not terminated and len(kernel) == 512:
                continue
            req = out.setdefault(kernel, {"aspects": set(), "unread": False})
            aspects = row.get("aspects", [])
            if aspects is None:
                req["unread"] = True
            else:
                req["aspects"].update(aspects)
            for key in _SIZES:
                if key in row:
                    if row[key] is None:
                        req["unread"] = True
                    else:
                        req[key] = tuple(row[key])
    return out


def compare_sycl_kernels(old: ElfMetadata, new: ElfMetadata) -> list[Change]:
    old_props = old.sycl_kernel_requirements
    new_props = new.sycl_kernel_requirements
    before = _by_kernel(old_props or [], terminated=old.sycl_entry_points is not None)
    after = _by_kernel(new_props or [], terminated=new.sycl_entry_points is not None)
    gone = _removed_kernels(old, new, before.keys() - after.keys())
    lost_targets = _lost_kernel_targets(old, new)
    changes = [
        _removed_kernel_change(k, lost_targets.get(k))
        for k in sorted(gone | lost_targets.keys())
        if _nameable(k)
    ]
    if old_props is None or new_props is None:
        return changes
    for kernel in sorted(before.keys() & after.keys()):
        o, n = before[kernel], after[kernel]
        if o["unread"] or n["unread"]:
            continue
        if n["aspects"] - o["aspects"]:
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_ASPECT_REQUIRED,
                    symbol=kernel,
                    old=_names(o["aspects"]),
                    new=_names(n["aspects"]),
                )
            )
        added = {k: n[k] for k in _SIZES if k in n and o.get(k) != n[k]}
        if added:
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_LAUNCH_SIZE_REQUIRED,
                    symbol=kernel,
                    old=str({k: list(o[k]) for k in added if k in o}),
                    new=str({k: list(v) for k, v in added.items()}),
                )
            )
    changes.extend(_compare_sizes(old_props, new_props))
    changes.extend(_compare_defaults(old_props, new_props))
    return changes


def _removed_kernel_change(kernel: str, targets: list[str] | None) -> Change:
    if targets is None:
        return make_change(ChangeKind.SYCL_KERNEL_REMOVED, symbol=kernel)
    names = ", ".join(targets)
    return make_change(
        ChangeKind.SYCL_KERNEL_REMOVED,
        symbol=kernel,
        old=names,
        description=f"SYCL kernel {kernel} is no longer available for {names}.",
    )


def _lost_kernel_targets(old: ElfMetadata, new: ElfMetadata) -> dict[str, list[str]]:
    """Compare targets with a complete executable inventory on both sides."""
    before, after = old.sycl_target_kernels or {}, new.sycl_target_kernels or {}
    gone: dict[str, list[str]] = defaultdict(list)
    for target in sorted(before.keys() & after.keys()):
        previous, current = before[target], after[target]
        if previous is not None and current is not None:
            for name in set(previous).difference(current):
                gone[name].append(target)
    return gone


def _defaults(rows: list[dict[str, Any]]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for row in rows:
        for name, value in (row.get("spec_defaults") or {}).items():
            out[name] = value if out.get(name, value) == value else None
    return out


def _compare_defaults(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    """A specialization constant whose default bytes changed at the same size.

    Its kernels compute with the new value for every consumer that never sets
    the constant: a behavior change, a risk rather than a break. A size change
    is ``sycl_spec_constant_size_changed`` and is not repeated here.
    """
    before, after = _defaults(old), _defaults(new)
    changes: list[Change] = []
    for name in sorted(before.keys() & after.keys()):
        o, n = before[name], after[name]
        if o is not None and n is not None and o != n and len(o) == len(n):
            changes.append(
                make_change(
                    ChangeKind.SYCL_SPEC_CONSTANT_DEFAULT_CHANGED,
                    symbol=name,
                    old="0x" + o,
                    new="0x" + n,
                )
            )
    return changes


def _sizes(rows: list[dict[str, Any]], key: str) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for row in rows:
        for name, size in (row.get(key) or {}).items():
            # The same entity in two images with two sizes reads as unknown.
            out[name] = size if out.get(name, size) == size else None
    return out


def _removed_kernels(
    old: ElfMetadata,
    new: ElfMetadata,
    missing_properties: set[str],
) -> set[str]:
    old_entries = old.sycl_entry_points or {}
    new_entries = new.sycl_entry_points or {}
    if "kernels" in old_entries and "kernels" in new_entries:
        before, after = old_entries["kernels"], new_entries["kernels"]
        return (
            set(before) - set(after)
            if before is not None and after is not None
            else set()
        )
    if old.sycl_kernel_requirements is None or new.sycl_kernel_requirements is None:
        return set()
    if new.sycl_entry_points is not None:
        return missing_properties
    # A name absent from old-format properties may survive under a truncated key.
    truncated = {
        k
        for row in new.sycl_kernel_requirements
        for k in row.get("kernels", [])
        if len(k) == 512
    }
    return {k for k in missing_properties if k[:512] not in truncated}


def _compare_sizes(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    """Compare device globals and specialization constants by name."""
    changes: list[Change] = []
    changes += [
        make_change(ChangeKind.SYCL_DEVICE_EXPORT_REMOVED, symbol=s)
        for s in _lost_exports(old, new)
    ]
    for key, resized, removed in (
        ("device_globals", ChangeKind.SYCL_DEVICE_GLOBAL_SIZE_CHANGED, None),
        (
            "spec_constants",
            ChangeKind.SYCL_SPEC_CONSTANT_SIZE_CHANGED,
            ChangeKind.SYCL_SPEC_CONSTANT_REMOVED,
        ),
    ):
        before, after = _sizes(old, key), _sizes(new, key)
        for name in sorted(before):
            if name not in after:
                if removed is not None:
                    changes.append(make_change(removed, symbol=name))
                continue
            o, n = before[name], after[name]
            if o is not None and n is not None and o != n:
                changes.append(
                    make_change(resized, symbol=name, old=str(o), new=str(n))
                )
    return changes


def _lost_exports(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[str]:
    """``SYCL_EXTERNAL`` functions a device image no longer exports.

    Another image's device code that calls one fails to link when the runtime
    builds the program. The image is the unit of linking and the runtime picks
    only images the device can run, so a function kept by another target's
    image does not cover the image that lost it: with the same number of
    images on both sides (the offload wrapper emits them in target order),
    image *i* is compared with image *i* when each pair names the same kernels
    (the image's identity: a reordered link, AdaptiveCpp's one container per
    translation unit, swaps whole images, never their kernels). Otherwise the
    images cannot be paired, and only a function no image exports any more is
    lost. Nothing is decided unless every new image carries an export list (an
    empty one means it exports nothing); a snapshot from a reader without
    the exports fact carries none.
    """

    def names(rows: list[dict[str, Any]]) -> list[set[str]]:
        return [set(r.get("exported_symbols") or ()) for r in rows]

    if not new or not all("exported_symbols" in r for r in new):
        return []
    before, after = names(old), names(new)
    paired = len(old) == len(new) and all(
        sorted(o.get("kernels") or ()) == sorted(n.get("kernels") or ())
        for o, n in zip(old, new)
    )
    if paired:
        lost = set().union(*(o - n for o, n in zip(before, after)))
    else:
        lost = set().union(*before) - set().union(*after)
    return sorted(lost)
