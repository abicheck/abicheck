# SPDX-License-Identifier: Apache-2.0
"""Check portable USM copies across OpenCL sub-devices in one context."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from abiforge.run.sycl_dpcpp import (
    _EXPORT,
    _OPENCL_EVENT_HEADER,
    _PER_KERNEL_SPIR64_FLAGS,
    SyclEdit,
    _compile,
    _run,
)
from abiforge.run.sycl_toolchains import SyclToolchain

_PROBE = """#include <sycl/sycl.hpp>
#include <algorithm>
#include <cstdio>

int main() {
  auto root = sycl::queue().get_device();
  if (root.get_backend() == sycl::backend::opencl && root.is_cpu()) {
    auto properties = root.get_info<sycl::info::device::partition_properties>();
    auto units = root.get_info<sycl::info::device::max_compute_units>();
    auto max_parts = root.get_info<sycl::info::device::partition_max_sub_devices>();
    auto equal = sycl::info::partition_property::partition_equally;
    if (units >= 2 && max_parts >= 2 &&
        std::find(properties.begin(), properties.end(), equal) != properties.end()) {
      auto parts = root.create_sub_devices<
        sycl::info::partition_property::partition_equally>(units / 2);
      if (parts.size() < 2 || parts[0] == parts[1]) return 1;
      if (parts[0].has(sycl::aspect::CAPABILITY_ASPECT) &&
          parts[1].has(sycl::aspect::CAPABILITY_ASPECT) ALLOCATOR_CAPABILITY) {
        std::puts("ok");
        return 0;
      }
    }
  }
  std::fputs("CAPABILITY", stderr);
  return 77;
}
"""


def unavailable(root: Path, toolchain: SyclToolchain, kind: str) -> str | None:
    """Report an absent optional capability and surface unexpected failures."""
    if reason := toolchain.available():
        return reason
    source = root / "partition.cpp"
    executable = root / "partition"
    shared = kind == "shared"
    aspect = "usm_atomic_shared_allocations" if shared else "usm_host_allocations"
    missing = f"requires two OpenCL CPU sub-devices with {aspect}"
    source.write_text(
        _PROBE.replace("CAPABILITY_ASPECT", aspect)
        .replace(
            "ALLOCATOR_CAPABILITY",
            "&& parts[0].has(sycl::aspect::usm_shared_allocations)" if shared else "",
        )
        .replace('"CAPABILITY"', f'"{missing}"')
    )
    _compile(toolchain.command(source.name, "-o", executable.name), root)
    status = _run(executable, root, toolchain, expected_error=missing)
    if status == "runs":
        return None
    if status == "fails":
        return missing
    raise RuntimeError(f"SYCL partition capability probe: {status}")


def _fields(member: int) -> dict[str, str]:
    return {
        "api": _OPENCL_EVENT_HEADER
        + f"""
sycl::event copy_for_member(sycl::queue *, int *, const int *,
                            const sycl::event &, unsigned member = {member});
""",
        "extra": _EXPORT
        + """
event copy_for_member(queue *members, int *output, const int *input,
                      const event &ready, unsigned member) {
  return members[member].memcpy(output, input, sizeof(*output), ready);
}
""",
    }


_CHECK = """
    constexpr auto backend = sycl::backend::opencl;
    auto root = q.get_device();
    auto units = root.get_info<sycl::info::device::max_compute_units>();
    auto parts = root.create_sub_devices<sycl::info::partition_property::partition_equally>(units / 2);
    if (parts.size() < 2 || parts[0] == parts[1]) return 2;
    sycl::context context({parts[0], parts[1]});
    if (context.get_devices().size() != 2) return 3;
    sycl::queue members[]{sycl::queue(context, parts[0]), sycl::queue(context, parts[1])};
    auto *slot = ALLOCATION;
    if (!slot) return 4;
    if (sycl::get_pointer_type(slot, context) != sycl::usm::alloc::KIND ||
        sycl::get_pointer_device(slot, context) != OWNER) return 5;
    const int input = 17;
    int observed = 0;
    auto written = members[0].memcpy(slot, &input, sizeof(input));
    auto copied = copy_for_member(members, &observed, slot, written);
    copied.wait_and_throw();
    sycl::free(slot, context);
    auto events = sycl::get_native<backend>(copied);
    if (events.size() != 1) return 6;
    auto expected = sycl::get_native<backend>(members[MEMBER]);
    cl_command_queue actual = nullptr;
    auto status = clGetEventInfo(events.front(), CL_EVENT_COMMAND_QUEUE,
                                 sizeof(actual), &actual, nullptr);
    if (clReleaseEvent(events.front()) != CL_SUCCESS ||
        clReleaseCommandQueue(expected) != CL_SUCCESS ||
        status != CL_SUCCESS || actual != expected || observed != input) return 7;
"""

_KIND = "param_default_value_changed"


def _check(kind: str, member: int) -> str:
    shared = kind == "shared"
    return (
        _CHECK.replace(
            "ALLOCATION",
            "sycl::malloc_shared<int>(1, members[0])"
            if shared
            else "sycl::malloc_host<int>(1, context)",
        )
        .replace("KIND", kind)
        .replace("OWNER", "parts[0]" if shared else "context.get_devices().front()")
        .replace("MEMBER", str(member))
    )


_HOST_COPY_QUEUE = SyclEdit(
    "opencl_host_usm_multi_device_copy_queue_default_changed",
    _fields(1),
    _fields(0),
    "both revisions can copy the host USM allocation from either sub-device",
    frozenset(),
    verdict_min="COMPATIBLE",
    verdict_max="COMPATIBLE",
    flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
    headers=True,
    also=frozenset({_KIND}),
    consumer="runs",
    consumer_check=_check("host", 1),
    rebuilt_consumer_check=_check("host", 0),
    image_changes={
        _KIND: frozenset(
            {("_Z15copy_for_memberPN4sycl3_V15queueEPiPKiRKNS0_5eventEj", "", "1", "0")}
        )
    },
)

COPY_QUEUE_EDITS = {
    "host": _HOST_COPY_QUEUE,
    "shared": replace(
        _HOST_COPY_QUEUE,
        name="opencl_shared_usm_multi_device_copy_queue_default_changed",
        why="both sub-devices advertise atomic shared allocations in the same context",
        consumer_check=_check("shared", 1),
        rebuilt_consumer_check=_check("shared", 0),
    ),
}
