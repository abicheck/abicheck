# SPDX-License-Identifier: Apache-2.0
"""Compare SYCL kernel launch requirements and the device-image inventory.

The runtime checks the selected device image's requirements before launching
any of its kernels. Match registered images by target when comparing launch
requirements. Legacy snapshots can carry only the kernel names and requirements.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import ElfMetadata
from ..model.sycl_aspect_layout import AspectLayout
from .sycl_aspects import (
    aspect_layout,
    decode_aspect,
    describe_added_aspects,
    stamp_default_layout,
)
from .sycl_execution_modes import (
    compare_spirv_execution_modes,
    launch_size_change,
    sycl_image_target,
)
from .sycl_linkage import compare_sycl_linkage
from .sycl_specialization_defaults import aggregate_default_changes, default_change

_WG = "reqd_work_group_size"
_WG_DIM = "work_group_num_dim"
_SG = "reqd_sub_group_size"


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


def _by_kernel(
    rows: list[dict[str, Any]], *, terminated: bool
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        for kernel in row.get("kernels", []):
            # Older readers returned the first 512 bytes even if the name
            # continued. There is no identity proof at that exact length.
            if not terminated and len(kernel) == 512:
                continue
            out.setdefault(kernel, []).append(row)
    return out


def _launch_requirements(rows: list[dict[str, Any]]) -> dict[str, Any]:
    req: dict[str, Any] = {"aspects": set(), "aspect_layouts": set()}
    for row in rows:
        arguments = row.get("kernel_arguments") or {}
        if (
            arguments.get("format") == "spirv-legacy"
            and arguments.get("registered") is False
        ):
            req[_WG] = req[_WG_DIM] = req[_SG] = None
        aspects = row.get("aspects", [])
        if aspects is None:
            req["aspects"] = None
        elif req["aspects"] is not None:
            layout = aspect_layout(row)
            req["aspect_layouts"].add(layout)
            req["aspects"].update(decode_aspect(number, layout) for number in aspects)
        for key in (_WG, _SG):
            if key in row and req.get(key, ()) is not None:
                value = row[key]
                req[key] = tuple(value) if value is not None else None
        if _WG in row and req.get(_WG_DIM, ()) is not None:
            dims = row.get(_WG_DIM)
            req[_WG_DIM] = tuple(dims) if dims is not None else None
    return req


def _target_requirements(
    rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any] | None]:
    targets: dict[str, dict[str, Any] | None] = {}
    for row in rows:
        target = sycl_image_target(row)
        if target is None:
            return {}
        req = _launch_requirements([row])
        targets[target] = req if targets.get(target, req) == req else None
    return targets


def _launch_pairs(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[tuple[str | None, dict[str, Any], dict[str, Any]]]:
    before, after = _target_requirements(old), _target_requirements(new)
    if not before or not after:
        old_legacy = all(row.get("kernel_arguments") is None for row in old)
        new_legacy = all(row.get("kernel_arguments") is None for row in new)
        # Retain the legacy kernel-only comparison for legacy pairs and a
        # single image upgrading to a reader with proven target identities.
        if (old_legacy and new_legacy) or (
            len(old) == len(new) == 1
            and ((old_legacy and after) or (new_legacy and before))
        ):
            return [(None, _launch_requirements(old), _launch_requirements(new))]
        return []
    # Preserve the kernel-only finding identity when exactly one common
    # target is present. With alternatives, name the changed target.
    distinguish_targets = len(before) > 1 or len(after) > 1
    return [
        (target if distinguish_targets else None, left, right)
        for target in sorted(before.keys() & after.keys())
        if (left := before[target]) is not None and (right := after[target]) is not None
    ]


def _changed_launch_sizes(
    old: dict[str, Any], new: dict[str, Any]
) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    before, after = {}, {}
    old_subgroup, new_subgroup = old.get(_SG, ()), new.get(_SG)
    if (
        old_subgroup is not None
        and new_subgroup is not None
        and old_subgroup != new_subgroup
    ):
        if _SG in old:
            before[_SG] = list(old_subgroup)
        after[_SG] = list(new_subgroup)
    o_size, n_size = old.get(_WG, ()), new.get(_WG)
    if o_size is not None and n_size:
        o_dim, n_dim = old.get(_WG_DIM), new.get(_WG_DIM)
        # Older snapshots only carry the raw sizes. Padding with unit axes
        # compares their extents without guessing the original launch rank.
        equivalent = o_size + (1,) * (3 - len(o_size)) == n_size + (1,) * (
            3 - len(n_size)
        )
        dims_changed = o_dim is not None and n_dim is not None and o_dim != n_dim
        if not o_size or not equivalent or dims_changed:
            if o_size:
                before[_WG] = list(o_size)
            after[_WG] = list(n_size)
            if o_dim is not None:
                before[_WG_DIM] = list(o_dim)
            if n_dim is not None:
                after[_WG_DIM] = list(n_dim)
    return before, after


def compare_sycl_kernels(
    old: ElfMetadata,
    new: ElfMetadata,
    *,
    old_layout: AspectLayout | None = None,
    new_layout: AspectLayout | None = None,
) -> list[Change]:
    old_props = old.sycl_kernel_requirements
    new_props = new.sycl_kernel_requirements
    before = _by_kernel(
        stamp_default_layout(old_props or [], old_layout),
        terminated=old.sycl_entry_points is not None,
    )
    after = _by_kernel(
        stamp_default_layout(new_props or [], new_layout),
        terminated=new.sycl_entry_points is not None,
    )
    gone = _removed_kernels(old, new, before.keys() - after.keys())
    changes = [
        make_change(ChangeKind.SYCL_KERNEL_REMOVED, symbol=k)
        for k in sorted(gone)
        if _nameable(k)
    ]
    if old_props is None or new_props is None:
        return changes
    for kernel in sorted(before.keys() & after.keys()):
        changes.extend(
            compare_sycl_kernel_launch(kernel, before[kernel], after[kernel])
        )
    changes.extend(_compare_sizes(old_props, new_props))
    # Unregistered or unreadable images could still supply an imported function.
    if len(old.sycl_images or ()) == len(old_props) and len(
        new.sycl_images or ()
    ) == len(new_props):
        changes.extend(
            compare_sycl_linkage(
                old_props,
                new_props,
                {
                    change.symbol
                    for change in changes
                    if change.kind is ChangeKind.SYCL_DEVICE_EXPORT_REMOVED
                },
            )
        )
    changes.extend(_compare_kernel_spec_removals(before, after, new_props))
    changes.extend(_compare_defaults(old_props, new_props))
    changes.extend(compare_sycl_arguments(old_props, new_props))
    return changes


def compare_sycl_kernel_launch(
    kernel: str, old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    subgroups, changes = compare_spirv_execution_modes(kernel, old, new)
    for target, o, n in _launch_pairs(old, new):
        target_detail = f" on {target}" if target else ""
        if aspects := describe_added_aspects(
            o["aspects"], n["aspects"], o["aspect_layouts"]
        ):
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_ASPECT_REQUIRED,
                    symbol=kernel,
                    detail=target_detail,
                    field_name=target,
                    old=aspects[0],
                    new=aspects[1],
                )
            )
        previous, added = _changed_launch_sizes(o, n)
        if raw_subgroups := subgroups.pop(target, None):
            raw_before, raw_after = raw_subgroups
            if _SG not in added:
                if raw_before:
                    previous[_SG] = [raw_before]
                added[_SG] = [raw_after]
        if added:
            changes.append(launch_size_change(kernel, target, previous, added))
    for target, (previous_size, required_size) in subgroups.items():
        changes.append(
            launch_size_change(
                kernel,
                target,
                {_SG: [previous_size]} if previous_size else {},
                {_SG: [required_size]},
            )
        )
    return changes


def _argument_shapes(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str, str], list[str] | None]:
    shapes: dict[tuple[str, str, str], list[str] | None] = {}
    unknown_targets = set()
    for row in rows:
        if (image := row.get("kernel_arguments")) is None:
            continue
        target, arguments = image["target"], image["arguments"]
        encoding = image.get("format", "spirv")
        if encoding not in ("spirv", "zebin", "opencl-cpu-aot", "cubin"):
            continue
        if arguments is None:
            unknown_targets.add((encoding, target))
            continue
        for kernel, signature in arguments.items():
            key = (target, kernel, encoding)
            # Conflicting alternate images cannot be matched by target alone.
            shapes[key] = signature if shapes.get(key, signature) == signature else None
    # A native image whose product note could not be read might be an
    # alternate image for any product under the same DPC++ target.
    return {
        (target, kernel, encoding): shape
        for (target, kernel, encoding), shape in shapes.items()
        if (encoding, target) not in unknown_targets
        and (encoding, target.partition("@")[0]) not in unknown_targets
    }


def compare_sycl_arguments(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    before, after = _argument_shapes(old), _argument_shapes(new)
    changes = []
    for key in sorted(before.keys() & after.keys()):
        target, kernel, _encoding = key
        left, right = before[key], after[key]
        if (
            left is not None
            and right is not None
            and left != right
            and _nameable(kernel)
        ):
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_ARGUMENT_ABI_CHANGED,
                    symbol=kernel,
                    detail=target,
                    field_name=target,
                    old=f"({', '.join(left)})",
                    new=f"({', '.join(right)})",
                )
            )
    return changes


def _defaults(
    rows: list[dict[str, Any]],
) -> dict[str, dict[str | None, str | None]]:
    out: dict[str, dict[str | None, str | None]] = {}
    for row in rows:
        if values := row.get("spec_defaults"):
            target = sycl_image_target(row)
            for name, value in values.items():
                defaults = out.setdefault(name, {})
                defaults[target] = (
                    value if defaults.get(target, value) == value else None
                )
    return out


def _default_pairs(
    before: dict[str | None, str | None], after: dict[str | None, str | None]
) -> list[tuple[str | None, str | None, str | None]]:
    old_values, new_values = set(before.values()), set(after.values())
    old_default = old_values.pop() if len(old_values) == 1 else None
    new_default = new_values.pop() if len(new_values) == 1 else None
    # Legacy snapshots have no target identity. Keep the unqualified finding
    # when both sides agree internally. Do the same for a uniform change over
    # an unchanged set of known targets, avoiding duplicate findings.
    if (
        None in before
        or None in after
        or (
            before.keys() == after.keys()
            and old_default is not None
            and new_default is not None
        )
    ):
        return [(None, old_default, new_default)]
    return [
        (target, before[target], after[target])
        for target in sorted(before.keys() & after.keys(), key=str)
    ]


_DefaultImages = dict[tuple[str, ...] | None, list[dict[str, Any]]]


def _image_defaults(
    rows: list[dict[str, Any]],
    unresolved: set[tuple[str, str]],
) -> dict[tuple[str, str], _DefaultImages]:
    """Group same-target defaults by the image's complete registration set."""
    out: dict[tuple[str, str], _DefaultImages] = {}
    unread_targets: set[str | None] = set()
    for row in rows:
        target = sycl_image_target(row)
        if "spec_constant_count" in row and row["spec_constant_count"] is None:
            unread_targets.add(target)
        if target is None or not (values := row.get("spec_defaults")):
            continue
        names = tuple(sorted(row.get("kernels", ())))
        # An optimization map or a truncated name cannot identify the image.
        scope = (
            names
            if row.get("registered_kernel_count") == [len(names)]
            and row.get("spec_constant_count") is not None
            and all(len(name) != 512 for name in names)
            else None
        )
        for name in values:
            if (name, target) in unresolved:
                defaults = out.setdefault((name, target), {})
                defaults.setdefault(scope, []).append(row)
    if None in unread_targets:
        return {}
    return {key: values for key, values in out.items() if key[1] not in unread_targets}


def _agreed_default(rows: list[dict[str, Any]], name: str) -> str | None:
    values: set[str | None] = {row["spec_defaults"][name] for row in rows}
    return values.pop() if len(values) == 1 else None


def _kernel_scoped_default_rows(
    images: _DefaultImages, name: str
) -> dict[str, dict[str, Any]]:
    occurrences = Counter(
        kernel
        for kernels, rows in images.items()
        for kernel in kernels or ()
        for _row in rows
    )
    result = {}
    for kernels, rows in images.items():
        if (
            kernels is None
            or len(rows) != 1
            or rows[0]["spec_defaults"][name] is not None
        ):
            continue
        for kernel in kernels:
            if occurrences[kernel] == 1 and _nameable(kernel):
                result[kernel] = rows[0]
    return result


def _default_members(
    row: dict[str, Any], kernel: str, name: str, size: int
) -> dict[tuple[int, int], str]:
    members = row.get("kernel_spec_default_members", {}).get(kernel, {}).get(name, ())
    values = {}
    for member in members:
        offset, value = member["offset"], member["value"]
        width = len(value) // 2
        if offset + width > size:
            return {}
        values[offset, width] = value
    return values


def _compare_image_defaults(
    old: list[dict[str, Any]],
    new: list[dict[str, Any]],
    unresolved: set[tuple[str, str]],
) -> list[Change]:
    if not unresolved:
        return []
    before, after = _image_defaults(old, unresolved), _image_defaults(new, unresolved)
    old_sizes, new_sizes = {}, {}
    if all(
        any(row.get("kernel_spec_default_members") for row in rows)
        for rows in (old, new)
    ):
        names = {name for name, _ in unresolved}
        old_sizes, new_sizes = (
            _kernel_spec_sizes(old, names),
            _kernel_spec_sizes(new, names),
        )
    changes = []
    for name, target in sorted(before.keys() & after.keys()):
        left, right = before[name, target], after[name, target]
        if None in left or None in right:
            continue
        for kernels in sorted(k for k in left.keys() & right.keys() if k is not None):
            if not any(_nameable(kernel) for kernel in kernels):
                continue
            scope = f"{', '.join(kernels)} on {target}"
            changes.extend(
                aggregate_default_changes(
                    name,
                    _agreed_default(left[kernels], name),
                    _agreed_default(right[kernels], name),
                    scope,
                    left[kernels],
                    right[kernels],
                )
            )
        old_kernels = _kernel_scoped_default_rows(left, name)
        new_kernels = _kernel_scoped_default_rows(right, name)
        for kernel in sorted(old_kernels.keys() & new_kernels.keys()):
            old_row, new_row = old_kernels[kernel], new_kernels[kernel]
            o = old_row.get("kernel_spec_defaults", {}).get(kernel, {}).get(name)
            n = new_row.get("kernel_spec_defaults", {}).get(kernel, {}).get(name)
            scope = f"{kernel} on {target}"
            if o is not None and n is not None:
                if change := default_change(name, o, n, scope):
                    changes.append(change)
                continue
            key = (name, target, kernel)
            if (size := old_sizes.get(key)) is not None and size == new_sizes.get(key):
                old_members = _default_members(old_row, kernel, name, size)
                new_members = _default_members(new_row, kernel, name, size)
                for span in sorted(old_members.keys() & new_members.keys()):
                    if change := default_change(
                        name,
                        old_members[span],
                        new_members[span],
                        scope,
                        member_offset=span[0],
                    ):
                        changes.append(change)
    return changes


def _default_rows(
    rows: list[dict[str, Any]], name: str, target: str | None
) -> Iterable[dict[str, Any]]:
    return (
        row
        for row in rows
        if name in (row.get("spec_defaults") or {})
        and (target is None or sycl_image_target(row) == target)
    )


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
    unresolved = set()
    for name in sorted(before.keys() & after.keys()):
        for target, o, n in _default_pairs(before[name], after[name]):
            if target is not None and (o is None or n is None):
                unresolved.add((name, target))
            else:
                changes.extend(
                    aggregate_default_changes(
                        name,
                        o,
                        n,
                        target,
                        _default_rows(old, name, target),
                        _default_rows(new, name, target),
                    )
                )
    changes.extend(_compare_image_defaults(old, new, unresolved))
    return changes


def _sizes(rows: list[dict[str, Any]], key: str) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for row in rows:
        for name, size in (row.get(key) or {}).items():
            # The same entity in two images with two sizes reads as unknown.
            out[name] = size if out.get(name, size) == size else None
    return out


def _spec_constants_by_target(
    rows: list[dict[str, Any]],
) -> dict[str, set[str] | None]:
    """Constants reachable through a named kernel's input images per target."""
    out: dict[str, set[str] | None] = {}
    for row in rows:
        target = sycl_image_target(row)
        if target is None:
            return {}
        if row["kernel_arguments"].get("format", "spirv") != "spirv":
            continue
        if (
            row.get("spec_constant_count") is None
            or row.get("registered_kernel_count") is None
        ):
            out[target] = None
        elif (known := out.setdefault(target, set())) is not None:
            known.update(row.get("spec_constants") or ())
    return out


def _compare_kernel_spec_removals(
    before: dict[str, list[dict[str, Any]]],
    after: dict[str, list[dict[str, Any]]],
    new_props: list[dict[str, Any]],
) -> list[Change]:
    """Report a loss from a kernel bundle even if another bundle keeps the constant."""
    surviving = _sizes(new_props, "spec_constants").keys()
    if not surviving:
        return []
    changes = []
    for kernel in sorted(before.keys() & after.keys()):
        if not _nameable(kernel):
            continue
        old = _spec_constants_by_target(before[kernel])
        new = _spec_constants_by_target(after[kernel])
        for target in sorted(old.keys() & new.keys()):
            left, right = old[target], new[target]
            if left is None or right is None:
                continue
            for name in sorted((left - right) & surviving):
                scope = f"{kernel} on {target}"
                changes.append(
                    make_change(
                        ChangeKind.SYCL_SPEC_CONSTANT_REMOVED,
                        symbol=name,
                        field_name=scope,
                        description=f"SYCL specialization constant {name} removed from kernel {scope}.",
                    )
                )
    return changes


def _removed_kernels(
    old: ElfMetadata,
    new: ElfMetadata,
    missing_properties: set[str],
) -> set[str]:
    old_entries = old.sycl_entry_points or {}
    new_entries = new.sycl_entry_points or {}
    if "kernels" in old_entries and "kernels" in new_entries:
        before, after = old_entries["kernels"], new_entries["kernels"]
        if before is not None and after is not None:
            if before or after:
                return set(before) - set(after)
            # Both executable inventories can consist only of placeholders.
            # Their emptiness does not override named host properties.
        elif not _has_complete_registration(new.sycl_kernel_requirements or []):
            return set()
    old_props, new_props = old.sycl_kernel_requirements, new.sycl_kernel_requirements
    if old_props is None or new_props is None:
        return set()
    count = "registered_kernel_count"
    if any(count in row and row[count] is None for row in new_props):
        return set()
    if any(row.get(count) is not None for row in old_props) and not (
        _has_complete_registration(new_props)
    ):
        return set()
    if new.sycl_entry_points is not None:
        return missing_properties
    # A name absent from old-format properties may survive under a truncated key.
    truncated = {
        k for row in new_props for k in row.get("kernels", []) if len(k) == 512
    }
    return {k for k in missing_properties if k[:512] not in truncated}


def _has_complete_registration(rows: list[dict[str, Any]]) -> bool:
    return bool(rows) and all(
        row.get("registered_kernel_count") is not None for row in rows
    )


def _kernel_spec_sizes(
    rows: list[dict[str, Any]], names: set[str]
) -> dict[tuple[str, str, str], int]:
    """Read widths for a named kernel registered once on a known target."""
    unread_targets = {
        sycl_image_target(row)
        for row in rows
        if row.get("registered_kernel_count") != [len(row.get("kernels", ()))]
        or row.get("spec_constant_count") is None
    }
    if None in unread_targets:
        return {}
    sizes: dict[tuple[str, str, str], int] = {}
    for kernel, images in _by_kernel(rows, terminated=False).items():
        if not _nameable(kernel):
            continue
        targets = Counter(map(sycl_image_target, images))
        if None in targets:
            continue
        for row in images:
            target = sycl_image_target(row)
            if target is None or target in unread_targets or targets[target] != 1:
                continue
            inventory = row.get("spec_constants") or {}
            scoped = (row.get("kernel_spec_sizes") or {}).get(kernel, {})
            for name in names & inventory.keys():
                size = scoped.get(name)
                if size is None and row["registered_kernel_count"] == [1]:
                    size = inventory[name]
                if type(size) is int and size > 0:
                    sizes[name, target, kernel] = size
    return sizes


def _compare_kernel_spec_sizes(
    old: list[dict[str, Any]], new: list[dict[str, Any]], names: set[str]
) -> list[Change]:
    if not names:
        return []
    before, after = _kernel_spec_sizes(old, names), _kernel_spec_sizes(new, names)
    changes = []
    for key in sorted(before.keys() & after.keys()):
        if before[key] == after[key]:
            continue
        name, target, kernel = key
        scope = f"{kernel} on {target}"
        changes.append(
            make_change(
                ChangeKind.SYCL_SPEC_CONSTANT_SIZE_CHANGED,
                symbol=name,
                field_name=scope,
                old=str(before[key]),
                new=str(after[key]),
                description=(
                    f"SYCL specialization constant {name} size changed "
                    f"from {before[key]} to {after[key]} bytes on {scope}."
                ),
            )
        )
    return changes


def _compare_sizes(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    """Compare device globals and specialization constants by name."""
    changes: list[Change] = []
    changes += [
        make_change(ChangeKind.SYCL_DEVICE_EXPORT_REMOVED, symbol=s)
        for s in _lost_exports(old, new)
    ]
    spec_inventory_read = all(
        row.get("spec_constant_count", ()) is not None for row in new
    )
    ambiguous_specializations: set[str] = set()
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
                if removed is not None and spec_inventory_read:
                    changes.append(make_change(removed, symbol=name))
                continue
            o, n = before[name], after[name]
            if o is not None and n is not None and o != n:
                changes.append(
                    make_change(resized, symbol=name, old=str(o), new=str(n))
                )
            elif key == "spec_constants" and (o is None or n is None):
                ambiguous_specializations.add(name)
    changes.extend(_compare_kernel_spec_sizes(old, new, ambiguous_specializations))
    return changes


def _lost_kernels(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[str]:
    count = "registered_kernel_count"
    # A failed registration read leaves absence unproven. When comparing a
    # newly collected inventory with a legacy optimization-only snapshot,
    # the extra kernel names may simply be missing from the older reader.
    if any(count in row and row[count] is None for row in new):
        return []
    if any(old_row.get(count) is not None for old_row in old) and not all(
        row.get(count) is not None for row in new
    ):
        return []
    before = {kernel for row in old for kernel in row.get("kernels", ())}
    after = {kernel for row in new for kernel in row.get("kernels", ())}
    return sorted(kernel for kernel in before - after if _nameable(kernel))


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
