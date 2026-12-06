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
from abiforge.model.seeds import SYCL_BUNDLE, RoleText, _spirv_image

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
_RUNTIME = "libsycl.so: runtimeAnchor"
_PLUGIN = "libpi_opencl.so: piPluginInit piextDeviceSelect"
_COMPAT_ONLY: dict[str, Any] = {
    "verdict_min": "COMPATIBLE",
    "verdict_max": "COMPATIBLE",
}


def _runtime(*lines: str) -> Any:
    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(r, _RT, "\n".join(lines), "")

    return edit


def _rt_op(name: str, edit: Any, why: str, **kw: Any) -> EditOp:
    return EditOp(name, (_GATE, _RT), edit, why, touches=(_RT,), **kw)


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
        "sycl_implementation_changed",
        _runtime("libacpp-rt.so: runtimeAnchor", _PLUGIN),
        "the runtime is now AdaptiveCpp: a different SYCL runtime ABI, every "
        "DPC++-built consumer must be rebuilt",
        expected=frozenset({"SYCL_IMPLEMENTATION_CHANGED"}),
    ),
)
