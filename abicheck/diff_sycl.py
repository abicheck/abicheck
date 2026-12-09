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

"""SYCL plugin ABI change detector (PI and UR).

Compares SYCL metadata between two snapshots to detect:
- Plugin interface version incompatibilities (PI or UR)
- Missing/added entry points in backend plugins
- Removed/added backend plugins
- Plugin search path drift
- Backend driver requirement changes

Works with both PI (Plugin Interface, ``libpi_*.so``) and UR (Unified
Runtime, ``libur_adapter_*.so``) plugins using the same change kinds.

Registered via ``@registry.detector("sycl")`` and automatically skipped when
``SyclMetadata`` is absent from either snapshot.

See ADR-020b for design rationale.
"""

from __future__ import annotations

from .compare.declined_comparisons import record_declined
from .detector_registry import registry
from .diff_helpers import make_change
from .model import AbiSnapshot
from .model.availability import FactStatus
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.sycl_facts import SyclMetadata, SyclPluginInfo


def _diff_implementation(old: SyclMetadata, new: SyclMetadata) -> list[Change]:
    """Detect SYCL implementation changes (e.g., DPC++ -> AdaptiveCpp)."""
    changes: list[Change] = []
    if (
        old.implementation
        and new.implementation
        and old.implementation != new.implementation
    ):
        changes.append(
            make_change(
                ChangeKind.SYCL_IMPLEMENTATION_CHANGED,
                symbol="sycl::implementation",
                old=old.implementation,
                new=new.implementation,
            )
        )
    return changes


def _diff_pi_version(old: SyclMetadata, new: SyclMetadata) -> list[Change]:
    """Detect PI interface version changes at the runtime level."""
    old_version, new_version = old.pi_version, new.pi_version
    if not old_version or not new_version or old_version == new_version:
        return []
    # Older snapshots and stripped plugins have two-component export-based
    # estimates. They cannot establish a change against an exact PI revision.
    if old_version.count(".") != new_version.count("."):
        record_declined("sycl::pi", "PI interface versions have different precision")
        return []
    return [
        make_change(
            ChangeKind.SYCL_PI_VERSION_CHANGED,
            symbol="sycl::pi",
            old=old_version,
            new=new_version,
        )
    ]


def _absence_observable(
    inventory: SyclMetadata, modern: bool, plugin: SyclPluginInfo
) -> bool:
    if inventory.plugin_inventory_status is FactStatus.FAILED:
        return False
    if modern or plugin.interface_type != "ur":
        return True
    if {"urAdapterGet", "urGetAdapterProcAddrTable"}.intersection(plugin.entry_points):
        return True
    record_declined(
        f"sycl::ur::{plugin.name}",
        "legacy extractor cannot establish absence of this UR adapter",
    )
    return False


def _diff_plugins(
    old: SyclMetadata,
    new: SyclMetadata,
    *,
    old_modern: bool = True,
    new_modern: bool = True,
) -> list[Change]:
    """Detect added/removed backend plugins.

    Plugins are keyed by ``(interface_type, name)`` so that a PI and UR
    plugin sharing the same backend name are treated as distinct entries.
    """
    changes: list[Change] = []
    old_keys = {(p.interface_type, p.name) for p in old.plugins}
    new_keys = {(p.interface_type, p.name) for p in new.plugins}

    for key in sorted(old_keys - new_keys):
        iface, name = key
        old_plugin = old.plugin_map[key]
        if not _absence_observable(new, new_modern, old_plugin):
            continue
        changes.append(
            make_change(
                ChangeKind.SYCL_PLUGIN_REMOVED,
                symbol=f"sycl::{iface}::{name}",
                name=old_plugin.library,
                detail=name,
                old=old_plugin.backend_type,
                old_value=old_plugin.library,
                new_value=None,
            )
        )

    for key in sorted(new_keys - old_keys):
        iface, name = key
        new_plugin = new.plugin_map[key]
        if not _absence_observable(old, old_modern, new_plugin):
            continue
        changes.append(
            make_change(
                ChangeKind.SYCL_PLUGIN_ADDED,
                symbol=f"sycl::{iface}::{name}",
                name=new_plugin.library,
                detail=name,
                new=new_plugin.backend_type,
                old_value=None,
                new_value=new_plugin.library,
            )
        )

    return changes


def _diff_plugin_entrypoints(
    old: SyclMetadata,
    new: SyclMetadata,
    *,
    comparable_extensions: bool = True,
) -> list[Change]:
    """Detect added/removed entry points within plugins that exist in both."""
    changes: list[Change] = []
    old_map = old.plugin_map
    new_map = new.plugin_map
    common = sorted(set(old_map) & set(new_map))

    for key in common:
        old_plugin = old_map[key]
        new_plugin = new_map[key]
        name = key[1]  # (interface_type, name)
        old_eps = set(old_plugin.entry_points)
        new_eps = set(new_plugin.entry_points)
        if not comparable_extensions:
            if key[0] == "pi":
                record_declined(
                    f"sycl::pi::{name}::extensions",
                    "extractor generations before 93 omit PI extension entry points",
                )
            old_eps -= old_plugin.pi_extension_entry_points
            new_eps -= new_plugin.pi_extension_entry_points
        iface = new_plugin.interface_type.upper()  # "PI" or "UR"

        for ep in sorted(old_eps - new_eps):
            changes.append(
                make_change(
                    ChangeKind.SYCL_PI_ENTRYPOINT_REMOVED,
                    symbol=f"sycl::{new_plugin.interface_type}::{name}::{ep}",
                    name=ep,
                    detail=iface,
                    old=old_plugin.library,
                    old_value=ep,
                    new_value=None,
                )
            )

        for ep in sorted(new_eps - old_eps):
            changes.append(
                make_change(
                    ChangeKind.SYCL_PI_ENTRYPOINT_ADDED,
                    symbol=f"sycl::{new_plugin.interface_type}::{name}::{ep}",
                    name=ep,
                    detail=iface,
                    new=new_plugin.library,
                    old_value=None,
                    new_value=ep,
                )
            )

        # Per-plugin PI version changes are NOT emitted separately to
        # avoid duplicating the runtime-level SYCL_PI_VERSION_CHANGED
        # from _diff_pi_version() (runtime pi_version is derived from
        # plugin versions).

    return changes


def _origin_relative(paths: list[str]) -> list[str]:
    """*paths* with the distribution's own directory spelled ``$ORIGIN``.

    The extractor lists the library's directory first, then ``sycl/`` below
    it, then the environment's plugin directories. The first two move with
    the install, so two trees installed under different roots (an old and a
    new release side by side) search the same places relative to their
    library; a directory outside the tree, or one reached through ``..``
    (which can leave it), is compared as spelled.
    """
    if not paths:
        return []
    # A backslash separates only in a Windows path; on POSIX it is a name byte.
    windows = paths[0][1:2] == ":" or paths[0][:2] == "\\\\"
    seps = ("/", "\\") if windows else ("/",)
    origin = paths[0].rstrip("".join(seps))
    out = []
    for path in paths:
        rest = path[len(origin) + 1 :]
        if windows:
            rest = rest.replace("\\", "/")
        if path == origin:
            out.append("$ORIGIN")
        elif path[: len(origin) + 1] in {origin + s for s in seps} and ".." not in (
            rest.split("/")
        ):
            out.append("$ORIGIN/" + rest)
        else:
            out.append(path)
    return out


def _diff_plugin_search_paths(
    old: SyclMetadata,
    new: SyclMetadata,
) -> list[Change]:
    """Detect plugin search path changes, relative to each side's own tree."""
    changes: list[Change] = []
    if _origin_relative(old.plugin_search_paths) != _origin_relative(
        new.plugin_search_paths
    ):
        changes.append(
            make_change(
                ChangeKind.SYCL_PLUGIN_SEARCH_PATH_CHANGED,
                symbol="sycl::pi::search_paths",
                old_value=", ".join(old.plugin_search_paths),
                new_value=", ".join(new.plugin_search_paths),
            )
        )
    return changes


def _diff_runtime_version(
    old: SyclMetadata,
    new: SyclMetadata,
) -> list[Change]:
    """Detect SYCL runtime version changes (informational)."""
    changes: list[Change] = []
    if (
        old.runtime_version
        and new.runtime_version
        and old.runtime_version != new.runtime_version
    ):
        changes.append(
            make_change(
                ChangeKind.SYCL_RUNTIME_VERSION_CHANGED,
                symbol="sycl::runtime",
                old=old.runtime_version,
                new=new.runtime_version,
            )
        )
    return changes


def _diff_backend_driver_reqs(
    old: SyclMetadata,
    new: SyclMetadata,
) -> list[Change]:
    """Detect backend driver requirement changes across plugins."""
    changes: list[Change] = []
    old_map = old.plugin_map
    new_map = new.plugin_map

    for key in sorted(set(old_map) & set(new_map)):
        name = key[1]  # (interface_type, name)
        old_drv = old_map[key].min_driver_version
        new_drv = new_map[key].min_driver_version
        if old_drv and new_drv and old_drv != new_drv:
            changes.append(
                make_change(
                    ChangeKind.SYCL_BACKEND_DRIVER_REQ_CHANGED,
                    symbol=f"sycl::pi::{name}::driver",
                    name=name,
                    old=old_drv,
                    new=new_drv,
                )
            )

    return changes


# ---------------------------------------------------------------------------
# Detector registration
# ---------------------------------------------------------------------------


@registry.detector("standalone_spirv")
def _diff_standalone_spirv(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    from .compare.sycl_kernels import compare_sycl_arguments, compare_sycl_kernel_launch
    from .compare.sycl_linkage import compare_standalone_spirv_exports

    before, after = old.standalone_spirv, new.standalone_spirv
    if before is None or after is None:
        return []
    changes = [
        make_change(ChangeKind.SYCL_KERNEL_REMOVED, symbol=kernel)
        for kernel in sorted(set(before.kernels) - set(after.kernels))
    ]
    if before.target != after.target:
        changes.append(
            make_change(ChangeKind.SYCL_IMAGE_TARGET_REMOVED, symbol=before.target)
        )
    changes.extend(
        compare_sycl_arguments(
            [
                {
                    "kernel_arguments": {
                        "target": before.target,
                        "arguments": before.arguments,
                    }
                }
            ],
            [
                {
                    "kernel_arguments": {
                        "target": after.target,
                        "arguments": after.arguments,
                    }
                }
            ],
        )
    )
    if (
        before.target == after.target
        and before.execution_modes is not None
        and after.execution_modes is not None
    ):
        old_image = {
            "kernel_arguments": {"target": before.target},
            "kernel_execution_modes": before.execution_modes,
        }
        new_image = {
            "kernel_arguments": {"target": after.target},
            "kernel_execution_modes": after.execution_modes,
        }
        for kernel in sorted(
            before.execution_modes.keys() & after.execution_modes.keys()
        ):
            changes.extend(compare_sycl_kernel_launch(kernel, [old_image], [new_image]))
    return changes + compare_standalone_spirv_exports(before, after)


@registry.detector(
    "sycl",
    requires_support=lambda o, n: (
        o.sycl is not None and n.sycl is not None,
        "missing SYCL runtime (PI plugin) metadata; SYCL header APIs are covered by header parsing, not this detector",
    ),
)
def _diff_sycl(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """SYCL PI compatibility detector (ADR-020b)."""
    o = old.sycl
    n = new.sycl
    assert o is not None and n is not None  # guaranteed by requires_support

    changes: list[Change] = []
    changes.extend(_diff_implementation(o, n))
    changes.extend(_diff_plugin_search_paths(o, n))
    changes.extend(_diff_runtime_version(o, n))
    for side, inventory in (("old", o), ("new", n)):
        if inventory.plugin_scan_errors:
            record_declined(
                f"sycl::{side}::plugin_inventory",
                "; ".join(inventory.plugin_scan_errors),
            )
    # Earlier stored ELF extractions dropped every piext symbol. Its absence
    # cannot prove a change, including in the version inferred from it.
    old_modern, new_modern = (
        snap.fact_generations is None or snap.fact_generations[0] >= 93
        for snap in (old, new)
    )
    comparable_extensions = old_modern and new_modern
    version_limited = not comparable_extensions and any(
        p.pi_extension_entry_points for metadata in (o, n) for p in metadata.plugins
    )
    if not (version_limited or o.plugin_scan_errors or n.plugin_scan_errors):
        changes.extend(_diff_pi_version(o, n))
    elif version_limited:
        record_declined(
            "sycl::pi::version",
            "extractor generations before 93 omit PI extensions used to infer the version",
        )
    changes.extend(_diff_plugins(o, n, old_modern=old_modern, new_modern=new_modern))
    changes.extend(
        _diff_plugin_entrypoints(o, n, comparable_extensions=comparable_extensions)
    )
    changes.extend(_diff_backend_driver_reqs(o, n))
    return changes
