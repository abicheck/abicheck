# SPDX-License-Identifier: Apache-2.0
"""Check public SYCL kernel bundle state changes with frozen clients."""

from __future__ import annotations

from abiforge.run.sycl_dpcpp import (
    _EXPORT,
    _OPENCL_CLIENT_HEADER,
    _PER_KERNEL_SPIR64_FLAGS,
    SyclEdit,
)

_SYMBOL = "_Z14provide_bundleRN4sycl3_V15queueE"
_KINDS = ("func_return_changed", "template_return_type_changed")
_REJECTED_STATE = "native kernel bundle state changed"

_BUNDLE_TYPES = """
#ifdef SYCL_LANGUAGE_VERSION
#include <sycl/kernel_bundle_enums.hpp>
#else
namespace sycl { inline namespace _V1 {
  enum class bundle_state : char { input, object, executable };
} }
#endif
namespace sycl { inline namespace _V1 {
  class queue;
  template <bundle_state> class kernel_bundle;
} }
"""


def _type(state: str) -> str:
    return f"kernel_bundle<sycl::bundle_state::{state}>"


def bundle_alias(state: str) -> str:
    return _BUNDLE_TYPES + f"using PublicKernelBundle = sycl::{_type(state)};\n"


def _fields(state: str, *, named_overload: bool = False) -> dict[str, str]:
    if state == "object":
        getter = """
  auto input = get_kernel_bundle<bundle_state::input>(
      q.get_context(), {q.get_device()}, {get_kernel_id<sy_reduce>()});
  return compile(input, {q.get_device()});
"""
    elif named_overload:
        getter = """
  return get_kernel_bundle<sy_reduce, bundle_state::executable>(
      q.get_context(), {q.get_device()});
"""
    else:
        getter = """
  return get_kernel_bundle<bundle_state::executable>(
      q.get_context(), {q.get_device()}, {get_kernel_id<sy_reduce>()});
"""
    return {
        "api": (
            _OPENCL_CLIENT_HEADER
            + _BUNDLE_TYPES
            + f"sycl::{_type(state)} provide_bundle(sycl::queue &q);\n"
        ),
        "extra": _EXPORT
        + f"""
class sy_reduce;
kernel_bundle<bundle_state::{state}> provide_bundle(queue &q) {{
{getter}
}}
""",
    }


_CHECK = """
    auto ids = sycl::get_kernel_ids();
    auto found = std::find_if(ids.begin(), ids.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    });
    if (found == ids.end() || p[0] != 3.0f) return 2;
    auto bundle = provide_bundle(q);
    auto device = q.get_device();
    if (bundle.get_context() != q.get_context() || !bundle.has_kernel(*found, device))
      return 3;
    auto programs = sycl::get_native<sycl::backend::opencl>(bundle);
    if (programs.size() != 1 || !programs.front()) return 4;
    auto native_device = sycl::get_native<sycl::backend::opencl>(device);
    cl_program_binary_type binary_type = 0;
    auto status = clGetProgramBuildInfo(programs.front(), native_device,
        CL_PROGRAM_BINARY_TYPE, sizeof(binary_type), &binary_type, nullptr);
    const auto program_released = clReleaseProgram(programs.front());
    const auto device_released = clReleaseDevice(native_device);
    if (status != CL_SUCCESS || program_released != CL_SUCCESS ||
        device_released != CL_SUCCESS) return 5;
    if (binary_type != EXPECTED_BINARY_TYPE) {
      std::puts("REJECTED_STATE");
      return 6;
    }
    auto executable = EXECUTABLE_BUNDLE;
    auto kernel = executable.get_kernel(*found);
    q.submit([&](sycl::handler &h) {
      h.set_arg(0, p);
      h.single_task(kernel);
    }).wait_and_throw();
    if (p[0] != 4.0f) return 7;
""".replace("REJECTED_STATE", _REJECTED_STATE)


def _check(state: str) -> str:
    if state == "object":
        return _CHECK.replace(
            "EXPECTED_BINARY_TYPE", "CL_PROGRAM_BINARY_TYPE_COMPILED_OBJECT"
        ).replace("EXECUTABLE_BUNDLE", "sycl::link(bundle)")
    return _CHECK.replace(
        "EXPECTED_BINARY_TYPE", "CL_PROGRAM_BINARY_TYPE_EXECUTABLE"
    ).replace("EXECUTABLE_BUNDLE", "bundle")


def _state_edit(old: str, new: str) -> SyclEdit:
    changes = frozenset({(_SYMBOL, "", _type(old), _type(new))})
    return SyclEdit(
        f"kernel_bundle_return_{old}_to_{new}",
        _fields(old),
        _fields(new),
        "the frozen caller receives a native program in the replacement state",
        frozenset(),
        verdict_min="BREAKING",
        verdict_max="BREAKING",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        also=frozenset(_KINDS),
        consumer="fails",
        consumer_check=_check(old),
        consumer_error=_REJECTED_STATE,
        rebuilt_consumer_check=_check(new),
        image_changes=dict.fromkeys(_KINDS, changes),
    )


EDITS = (
    _state_edit("executable", "object"),
    _state_edit("object", "executable"),
    SyclEdit(
        "kernel_bundle_executable_lookup_overload_changed",
        _fields("executable"),
        _fields("executable", named_overload=True),
        "the named-kernel lookup overload returns the same executable contract",
        frozenset(),
        verdict_min="NO_CHANGE",
        verdict_max="NO_CHANGE",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        consumer="runs",
        consumer_check=_check("executable"),
        rebuilt_consumer_check=_check("executable"),
        image_changes=dict.fromkeys(_KINDS, frozenset()),
    ),
)
