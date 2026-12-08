# SPDX-License-Identifier: Apache-2.0
"""Verify the ABI of exported OpenCL device and platform handles."""

from __future__ import annotations

from abiforge.run.sycl_dpcpp import (
    _EXPORT,
    _OPENCL_CLIENT_HEADER,
    _PER_KERNEL_SPIR64_FLAGS,
    SyclEdit,
)

_SYMBOL = "_Z20export_opencl_handleRN4sycl3_V15queueE"
_KIND = "func_return_changed"
_WRONG_HANDLE = "native handle kind changed"
_HEADER = (
    _OPENCL_CLIENT_HEADER
    + """
#ifdef SYCL_LANGUAGE_VERSION
#include <sycl/ext/oneapi/backend/level_zero.hpp>
#else
typedef struct _cl_device_id *cl_device_id;
typedef struct _cl_platform_id *cl_platform_id;
#endif
"""
)


def _provider(kind: str) -> dict[str, str]:
    operand = "q.get_device()" if kind == "device" else "q.get_device().get_platform()"
    return {
        "api": _HEADER + f"cl_{kind}_id export_opencl_handle(sycl::queue &q);\n",
        "extra": _EXPORT
        + f"""
cl_{kind}_id export_opencl_handle(queue &q) {{
  return get_native<backend::opencl>({operand});
}}
""",
    }


_CHECK = """
    constexpr auto opencl = sycl::backend::opencl;
    constexpr auto level_zero = sycl::backend::ext_oneapi_level_zero;
    auto device = q.get_device();
    auto platform = device.get_platform();
    auto native_device = sycl::get_native<opencl>(device);
    auto native_platform = sycl::get_native<opencl>(platform);
    cl_platform_id from_device = nullptr;
    const auto status = clGetDeviceInfo(native_device, CL_DEVICE_PLATFORM,
                                       sizeof(from_device), &from_device, nullptr);
    if (status != CL_SUCCESS || from_device != native_platform) return 2;
    auto handle = export_opencl_handle(q);
    if (handle != EXPECTED_HANDLE) {
      std::puts("WRONG_HANDLE");
      return 3;
    }
    auto device_wrapper = sycl::make_device<opencl>(DEVICE_HANDLE);
    auto platform_wrapper = sycl::make_platform<opencl>(PLATFORM_HANDLE);
    if (clReleaseDevice(native_device) != CL_SUCCESS RELEASE_DEVICE) return 4;
    if (device_wrapper != device || platform_wrapper != platform ||
        device_wrapper.get_platform() != platform_wrapper) return 5;
    auto imported = sycl::queue(device_wrapper);
    float *result = sycl::malloc_shared<float>(1, imported);
    if (!result) return 6;
    *result = 10;
    reduce(imported, result);
    const auto observed = *result;
    sycl::free(result, imported);
    if (observed != 11) return 7;
    try {
      (void)sycl::get_native<level_zero>(device_wrapper);
      return 8;
    } catch (const sycl::exception &e) {
      if (e.code() != sycl::errc::backend_mismatch) return 9;
    }
    try {
      (void)sycl::get_native<level_zero>(platform_wrapper);
      return 10;
    } catch (const sycl::exception &e) {
      if (e.code() != sycl::errc::backend_mismatch) return 11;
    }
""".replace("WRONG_HANDLE", _WRONG_HANDLE)


def _check(kind: str) -> str:
    device = kind == "device"
    return (
        _CHECK.replace("EXPECTED_HANDLE", f"native_{kind}")
        .replace("DEVICE_HANDLE", "handle" if device else "native_device")
        .replace("PLATFORM_HANDLE", "native_platform" if device else "handle")
        .replace(
            " RELEASE_DEVICE",
            " || clReleaseDevice(handle) != CL_SUCCESS" if device else "",
        )
    )


def _edit(old: str, new: str) -> SyclEdit:
    return SyclEdit(
        f"opencl_exported_native_{old}_to_{new}",
        _provider(old),
        _provider(new),
        f"the unchanged function symbol returns a native {new} handle to a {old} caller",
        frozenset(),
        verdict_min="BREAKING",
        verdict_max="BREAKING",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        also=frozenset({_KIND}),
        consumer="fails",
        consumer_check=_check(old),
        consumer_error=_WRONG_HANDLE,
        rebuilt_consumer_check=_check(new),
        image_changes={
            _KIND: frozenset({(_SYMBOL, "", f"cl_{old}_id", f"cl_{new}_id")})
        },
    )


EDITS = (_edit("device", "platform"), _edit("platform", "device"))
