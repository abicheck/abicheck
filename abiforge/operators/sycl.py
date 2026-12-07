"""SYCL edit operators: embedded device images (``c_elf``'s ``elf.sycl`` role)
and the runtime directory around a library (the gated ``c_sycl_rt`` seed).

A DPC++ library carries one device image per offload target, each in an ELF
section (``__CLANG_OFFLOAD_BUNDLE__sycl-<target>``, or a bare per-target
section) holding a SPIR-V module whose
``OpMemoryModel`` addressing names the target width. The seed embeds a
``spir`` and a ``spir64`` image with a plain C compiler, so these edits need no
SYCL toolchain; they model the image inventory, not device execution.

Ground truth from the SYCL runtime's image selection: a consumer whose device
needs a target finds no image when that target is removed (a runtime failure
at the first kernel launch), so removal breaks; the same targets in another
container are found by a runtime that reads both containers, and an older one
may not, so repackaging is at most a risk; an image whose target the bytes do
not establish leaves removal undecidable, which is at most a risk and never a
proven break. Every fact is in the binary alone.
"""

from __future__ import annotations

from typing import Any

from abiforge.model.opkit import EditOp, Roles, _set
from abiforge.model.seeds import (
    SYCL_BUNDLE,
    SYCL_ENTRY_POINTS,
    SYCL_KERNEL,
    RoleText,
    _spirv_image,
    sycl_property_sets,
    sycl_queue_overloads,
)

__all__ = ["SYCL_OPERATORS"]

_ROLE = "elf.sycl"
_AT_MOST_RISK: dict[str, Any] = {
    "verdict_min": "COMPATIBLE",
    "verdict_max": "COMPATIBLE_WITH_RISK",
}


def _images(*images: str) -> Any:
    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(r, _ROLE, "", "\n".join(images))

    return edit


_SPIR = _spirv_image(SYCL_BUNDLE + "spir", 1)
_SPIR64 = _spirv_image(SYCL_BUNDLE + "spir64", 2)
# Bytes that are not a SPIR-V module: the reader cannot name their target.
_OPAQUE64 = (
    f'__attribute__((used, section("{SYCL_BUNDLE}spir64"), aligned(4))) '
    'static const char img_opaque[24] = "not-a-spirv-module-xxxx";'
)


def _op(name: str, edit: Any, why: str, **kw: Any) -> EditOp:
    return EditOp(name, (_ROLE,), edit, why, touches=(_ROLE,), **kw)


SYCL_OPERATORS: tuple[EditOp, ...] = (
    _op(
        "sycl_image_target_removed",
        _images(_SPIR64),
        "the spir image is gone: a consumer on a 32-bit SPIR device finds no "
        "image for its kernels and fails at the first launch",
        expected=frozenset({"SYCL_IMAGE_TARGET_REMOVED"}),
    ),
    _op(
        "sycl_image_repackaged",
        _images(_SPIR, _spirv_image("spir64", 2)),
        "spir64 moves from an offload bundle into a bare per-target section: "
        "the targets are unchanged, a runtime that looks only in bundles "
        "would miss the image",
        expected=frozenset({"SYCL_IMAGE_PACKAGING_CHANGED"}),
        **_AT_MOST_RISK,
    ),
    _op(
        "sycl_image_target_unreadable",
        _images(_SPIR, _OPAQUE64),
        "the spir64 section no longer holds a readable SPIR-V module, so "
        "whether the target survives cannot be established from the binary",
        expected=frozenset({"SYCL_IMAGE_COVERAGE_UNKNOWN"}),
        **_AT_MOST_RISK,
    ),
)


# --- the runtime directory (gated ``c_sycl_rt`` seed) ----------------------
#
# Ground truth from how the DPC++ runtime finds its backends: it loads every
# plugin in its directory (and ``sycl/`` below it) and calls entry points by
# name. A consumer whose device is served by a plugin loses it when the
# plugin goes, or fails at the call when an entry point goes; an added plugin
# or entry point serves no existing consumer differently; a new search
# directory can shadow a plugin, a risk only; another SYCL implementation is
# a different runtime ABI, so every SYCL consumer must be rebuilt.

_RT = "build.siblings"
_GATE = "sy.gate"
_RUNTIME = "libsycl.so: runtimeAnchor\nlibsycl.so.9.0.0: runtimeAnchor"
_PLUGIN = "libpi_opencl.so: piPluginInit piextDeviceSelect libOpenCL.so.1"
# A lookup that fails only for consumers that make it: a risk, never clean.
_AT_MOST_RISK_FLOOR: dict[str, Any] = {
    "verdict_min": "COMPATIBLE_WITH_RISK",
    "verdict_max": "COMPATIBLE_WITH_RISK",
}
_COMPAT_ONLY: dict[str, Any] = {
    "verdict_min": "COMPATIBLE",
    "verdict_max": "COMPATIBLE",
}


def _runtime(*lines: str) -> Any:
    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(r, _RT, "\n".join(lines), "")

    return edit


def _elf_runtime(config: Any) -> str | None:
    # The runtime inventory is read from ELF plugins (their dynamic symbols);
    # a Mach-O or PE runtime directory is not read.
    return (
        None
        if config.objfmt == "elf"
        else "the SYCL runtime inventory is read from ELF"
    )


def _rt_op(name: str, edit: Any, why: str, **kw: Any) -> EditOp:
    return EditOp(
        name, (_GATE, _RT), edit, why, touches=(_RT,), precondition=_elf_runtime, **kw
    )


SYCL_OPERATORS += (
    _rt_op(
        "sycl_plugin_removed",
        _runtime(_RUNTIME),
        "the OpenCL plugin is gone: a consumer on an OpenCL device finds no backend",
        expected=frozenset({"SYCL_PLUGIN_REMOVED"}),
    ),
    _rt_op(
        "sycl_plugin_added",
        _runtime(_RUNTIME, _PLUGIN, "libpi_level_zero.so: piPluginInit"),
        "a Level Zero plugin joins: existing OpenCL consumers are served as before",
        expected=frozenset({"SYCL_PLUGIN_ADDED"}),
        **_COMPAT_ONLY,
    ),
    _rt_op(
        "sycl_pi_entrypoint_removed",
        _runtime(_RUNTIME, "libpi_opencl.so: piPluginInit"),
        "piextDeviceSelect is gone (PI 1.1 landmarks drop to 1.0): the runtime's "
        "call to it fails",
        expected=frozenset({"SYCL_PI_ENTRYPOINT_REMOVED", "SYCL_PI_VERSION_CHANGED"}),
    ),
    _rt_op(
        "sycl_pi_entrypoint_added",
        _runtime(_RUNTIME, _PLUGIN + " piextDeviceGetNativeHandle"),
        "a new entry point within the same PI 1.1 landmarks: nothing an existing "
        "consumer calls changes",
        expected=frozenset({"SYCL_PI_ENTRYPOINT_ADDED"}),
        **_COMPAT_ONLY,
    ),
    _rt_op(
        "sycl_plugin_search_dir_added",
        _runtime(_RUNTIME, _PLUGIN, "sycl/"),
        "a sycl/ plugin directory appears: a plugin placed there can shadow the "
        "installed one",
        expected=frozenset({"SYCL_PLUGIN_SEARCH_PATH_CHANGED"}),
        **_AT_MOST_RISK,
    ),
    _rt_op(
        "sycl_runtime_version_changed",
        _runtime(
            "libsycl.so: runtimeAnchor\nlibsycl.so.10.0.0: runtimeAnchor", _PLUGIN
        ),
        "the runtime is now 10.0.0: informational, a break shows in the runtime "
        "library's own symbols and types",
        expected=frozenset({"SYCL_RUNTIME_VERSION_CHANGED"}),
        **_COMPAT_ONLY,
    ),
    _rt_op(
        "sycl_backend_driver_req_changed",
        _runtime(
            _RUNTIME, "libpi_opencl.so: piPluginInit piextDeviceSelect libOpenCL.so.2"
        ),
        "the OpenCL plugin now loads libOpenCL.so.2: a system with only the "
        "older ICD loader has no backend",
        expected=frozenset({"SYCL_BACKEND_DRIVER_REQ_CHANGED"}),
        **_AT_MOST_RISK_FLOOR,
    ),
    _rt_op(
        "sycl_implementation_changed",
        _runtime("libacpp-rt.so: runtimeAnchor", _PLUGIN),
        "the runtime is now AdaptiveCpp: a different SYCL runtime ABI, every "
        "DPC++-built consumer must be rebuilt",
        expected=frozenset({"SYCL_IMPLEMENTATION_CHANGED"}),
    ),
)


# --- kernel launch requirements (``c_elf``'s ``elf.sycl_props`` role) ------
#
# Ground truth from the DPC++ runtime: before launching a kernel it checks
# the requirements of the kernel's image against the device and the launch.
# A new required aspect makes every device without it refuse the kernel; a
# new fixed work-group size makes every launch with another size fail. Both
# are read from relocated host data, so the reader needs a 64-bit x86 build.
_PROPS = "elf.sycl_props"


def _requires_x86_64(config: Any) -> str | None:
    if config.flags.bits != 64 or config.producer.arch != "x86_64":
        return "the property-set reader reads x86-64 ELF64 relocations only"
    return None


def _props_op(name: str, why: str, **kw: Any) -> EditOp:
    text = sycl_property_sets(**kw.pop("props"))

    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(r, _PROPS, "", text)

    return EditOp(
        name,
        (_PROPS,),
        edit,
        why,
        touches=(_PROPS,),
        precondition=_requires_x86_64,
        **kw,
    )


SYCL_OPERATORS += (
    _props_op(
        "sycl_kernel_aspect_required",
        "the kernel now needs fp64: a consumer on a device without it is "
        "refused at launch",
        props={"aspects": (6,)},
        expected=frozenset({"SYCL_KERNEL_ASPECT_REQUIRED"}),
    ),
    _props_op(
        "sycl_kernel_work_group_size_required",
        "the kernel now needs work-group size 32x1x1: a consumer launching "
        "it with another size fails",
        props={"wg": (32, 1, 1)},
        expected=frozenset({"SYCL_KERNEL_LAUNCH_SIZE_REQUIRED"}),
    ),
)


# --- the device-image inventory (same role) --------------------------------
#
# Ground truth from how a consumer reaches these entities: a kernel or a
# specialization constant is found by name (kernel_id, kernel bundles); a
# device global and a specialization constant are read and written through a
# host type whose size the consumer was compiled with. A name that goes away
# fails the lookup, which is a risk for the consumers that use one; a size
# that changes moves the wrong number of bytes, which breaks.
SYCL_OPERATORS += (
    _props_op(
        "sycl_kernel_removed",
        "the sy_reduce kernel is gone: a consumer that gets it by kernel_id "
        "or from a kernel bundle no longer finds it",
        props={"kernels": (SYCL_KERNEL,)},
        expected=frozenset({"SYCL_KERNEL_REMOVED"}),
        **_AT_MOST_RISK_FLOOR,
    ),
    _props_op(
        "sycl_device_global_resized",
        "the device global grows from int to long: host copies made with the "
        "old type move 4 of its 8 bytes",
        props={"globals_": {"_Z6sy_glb": 8}},
        expected=frozenset({"SYCL_DEVICE_GLOBAL_SIZE_CHANGED"}),
    ),
    _props_op(
        "sycl_spec_constant_resized",
        "a specialization constant grows from int to long: a consumer setting "
        "it through the old type writes 4 of its 8 bytes",
        props={"spec": {"_ZL5sy_sc": 8, "_ZL5sy_sd": 4}},
        expected=frozenset({"SYCL_SPEC_CONSTANT_SIZE_CHANGED"}),
    ),
    _props_op(
        "sycl_spec_constant_removed",
        "a specialization constant is gone: a consumer that sets it through a "
        "kernel bundle no longer finds it",
        props={"spec": {"_ZL5sy_sc": 4}},
        expected=frozenset({"SYCL_SPEC_CONSTANT_REMOVED"}),
        **_AT_MOST_RISK_FLOOR,
    ),
    _props_op(
        "sycl_device_export_removed",
        "the SYCL_EXTERNAL sy_scal is no longer exported from the device "
        "image: a consumer's device code that calls it fails to link when "
        "the runtime builds the program",
        props={"exports": ("_Z7sy_helpf",)},
        expected=frozenset({"SYCL_DEVICE_EXPORT_REMOVED"}),
    ),
    _props_op(
        "sycl_spec_constant_default_changed",
        "a specialization constant's default goes from 0 to 5: kernels compute "
        "differently for every consumer that never sets it",
        props={"defaults": {"_ZL5sy_sc": 5}},
        expected=frozenset({"SYCL_SPEC_CONSTANT_DEFAULT_CHANGED"}),
        **_AT_MOST_RISK_FLOOR,
    ),
)


# --- the host interface (gated ``cxx_sycl`` seed) ---------------------------
#
# Ground truth from overload resolution: a consumer that passes a
# ``sycl::queue`` calls the queue overload; withdrawing it (a build without
# DPC++) leaves a call that no longer compiles and a binary whose symbol is
# gone, for every entry point at once. The host overloads stay, so it is a
# withdrawn family, not a deleted algorithm.
SYCL_OPERATORS += (
    EditOp(
        "sycl_queue_overloads_withdrawn",
        ("sq.gate", "sq"),
        lambda r: {"sq": sycl_queue_overloads(*SYCL_ENTRY_POINTS, queue=False)},
        "every sycl::queue& overload is gone while the host ones stay: a "
        "consumer offloading through any entry point no longer links",
        touches=("sq",),
        edit_classes=("function/function_removed",),
        expected=frozenset({"SYCL_OVERLOAD_SET_REMOVED"}),
    ),
)
