"""Portable SYCL 2020 revision 13 checks against real SDKs."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest

from abiforge.run import (
    sycl_reference_semantics,
    sycl_split_headers,
    sycl_standard_images,
)
from abiforge.run.sycl_headers import _compile, judge_header
from abiforge.run.sycl_toolchains import SyclToolchain, selected

pytestmark = [pytest.mark.integration, pytest.mark.sycl]


def _run_probe(
    root: Path, toolchain: SyclToolchain, source: str, *flags: str
) -> subprocess.CompletedProcess[str]:
    if reason := toolchain.available():
        pytest.skip(reason)
    path = root / "probe.cpp"
    executable = root / "probe"
    path.write_text(source)
    build = _compile(toolchain, *flags, str(path), "-o", str(executable))
    assert build.returncode == 0, build.stderr
    env = dict(os.environ)
    runtime = str(toolchain.runtime_libdir())
    env["LD_LIBRARY_PATH"] = os.pathsep.join(
        filter(None, (runtime, env.get("LD_LIBRARY_PATH")))
    )
    if toolchain.family == "acpp":
        env.setdefault("ACPP_VISIBILITY_MASK", "omp")
    else:
        env.setdefault("ONEAPI_DEVICE_SELECTOR", "opencl:cpu")
    return subprocess.run(
        [str(executable)],
        cwd=root,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _probe(root: Path, toolchain: SyclToolchain, source: str, *flags: str) -> str:
    result = _run_probe(root, toolchain, source, *flags)
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    return result.stdout.strip()


_ND_RANGE = """#include <sycl/sycl.hpp>
#include <iostream>
#include <type_traits>
template<int D> const char *check() {
  using R = sycl::nd_range<D>;
  if constexpr (!std::is_default_constructible_v<R>) {
    return "missing";
  } else {
    R domain{};
    for (int i = 0; i < D; ++i) {
      if (domain.get_global_range()[i] || domain.get_local_range()[i] ||
          domain.get_offset()[i]) return "nonzero";
    }
    return std::is_nothrow_default_constructible_v<R> ? "ok" : "may throw";
  }
}
int main() {
  std::cout << check<1>() << '\\n' << check<2>() << '\\n' << check<3>() << '\\n';
}
"""


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
def test_nd_range_default_construction(tmp_path, toolchain):
    actual = _probe(tmp_path, toolchain, _ND_RANGE).splitlines()
    known = {"dpcpp": ["may throw"] * 3, "acpp": ["missing"] * 3}
    if actual == known[toolchain.family]:
        pytest.xfail(f"{toolchain.name} nd_range default construction: {actual[0]}")
    assert actual == ["ok"] * 3


_MOVE_TYPES = {
    "event": "event",
    "queue": "queue",
    "device": "device",
    "context": "context",
    "platform": "platform",
    "buffer": "buffer<int, 1>",
    "id": "id<1>",
    "range": "range<1>",
    "nd_range": "nd_range<1>",
}
_MOVE_GAPS = {
    ("dpcpp", "device"): "01",
    ("dpcpp", "buffer"): "01",
    ("acpp", "queue"): "00",
}
_MOVE_TRAITS = """#include <sycl/sycl.hpp>
#include <iostream>
#include <type_traits>
template<class T> void traits(const char *name) {
  std::cout << name << ' ' << std::is_nothrow_move_constructible_v<T>
            << std::is_nothrow_move_assignable_v<T> << '\\n';
}
int main() {
CASES
}
"""


@pytest.fixture(scope="module", params=selected(), ids=lambda t: t.name)
def sdk_move_traits(request, tmp_path_factory):
    toolchain = request.param
    lines = "\n".join(
        f'  traits<sycl::{type_name}>("{name}");'
        for name, type_name in _MOVE_TYPES.items()
    )
    source = _MOVE_TRAITS.replace("CASES", lines)
    output = _probe(tmp_path_factory.mktemp("sycl-move-traits"), toolchain, source)
    return toolchain, dict(line.split() for line in output.splitlines())


@pytest.mark.parametrize("type_name", _MOVE_TYPES)
def test_common_move_operations_are_noexcept(sdk_move_traits, type_name):
    toolchain, traits = sdk_move_traits
    actual = traits[type_name]
    if actual == _MOVE_GAPS.get((toolchain.family, type_name)):
        pytest.xfail(f"{toolchain.name} {type_name} move traits: {actual}")
    assert actual == "11", "expected a nonthrowing move constructor and assignment"


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize(
    "edit", sycl_reference_semantics.ASSIGN_EDITS, ids=lambda e: e.name
)
def test_event_move_assignment_compatibility(tmp_path, toolchain, edit):
    if reason := toolchain.available():
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


_SPLIT_HEADERS = """#include <iostream>
#if __has_include(<sycl/khr/split_headers/version.hpp>)
  #include <sycl/khr/split_headers/version.hpp>
  #if SYCL_KHR_SPLIT_HEADERS
    #include <sycl/khr/split_headers/property_list.hpp>
    #include <sycl/khr/split_headers/queue.hpp>
    static_assert(SYCL_LANGUAGE_VERSION >= 202012);
    static_assert(sycl::is_property_v<sycl::property::queue::in_order>);
    static_assert(sycl::is_property_of_v<sycl::property::queue::in_order, sycl::queue>);
  #endif
#else
  #include <sycl/sycl.hpp>
#endif
int main() {
#if SYCL_KHR_SPLIT_HEADERS
  std::cout << SYCL_KHR_SPLIT_HEADERS << '\\n';
#else
  std::cout << "unavailable\\n";
#endif
}
"""


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
def test_advertised_split_headers_provide_property_traits(tmp_path, toolchain):
    version = _probe(tmp_path, toolchain, _SPLIT_HEADERS)
    if version == "unavailable":
        pytest.skip("the SDK does not advertise sycl_khr_split_headers")
    assert int(version) >= 1


_SPLIT_FILES = """#include <iostream>
int main() {
#if __has_include(<sycl/khr/split_headers/property_list.hpp>) && \
    __has_include(<sycl/khr/split_headers/queue.hpp>)
  std::cout << "available";
#else
  std::cout << "unavailable";
#endif
}
"""


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
def test_split_header_public_property_is_compatible(tmp_path, toolchain):
    if _probe(tmp_path, toolchain, _SPLIT_FILES) == "unavailable":
        pytest.skip("the SDK does not ship the queue and property_list split headers")
    assert sycl_split_headers.judge(tmp_path, toolchain) == []


_ALIGNED_USM = """#include <sycl/sycl.hpp>
#include <cstdint>
#include <iostream>
#include <limits>
int main() {
  sycl::queue q;
  if (!q.get_device().has(sycl::aspect::usm_KIND_allocations)) {
    std::cout << "unavailable\\n";
    return 0;
  }
  constexpr auto alignment = std::size_t{1} << (std::numeric_limits<std::size_t>::digits - 1);
  // At most one non-null address can meet this alignment. Holding two
  // different allocations makes the unsupported request observable.
  void *first = sycl::aligned_alloc_KIND(alignment, 16, q);
  void *second = first ? sycl::aligned_alloc_KIND(alignment, 16, q) : nullptr;
  const bool misaligned =
      reinterpret_cast<std::uintptr_t>(first) % alignment ||
      reinterpret_cast<std::uintptr_t>(second) % alignment;
  const char *status = misaligned ? "misaligned" : second ? "duplicate" : "null";
  if (second && second != first) sycl::free(second, q);
  if (first) sycl::free(first, q);
  std::cout << status << '\\n';
}
"""


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize("kind", ["host", "shared", "device"])
def test_usm_unsupported_alignment_returns_null(tmp_path, toolchain, kind):
    actual = _probe(tmp_path, toolchain, _ALIGNED_USM.replace("KIND", kind))
    if actual == "unavailable":
        pytest.skip(f"selected device does not support {kind} USM")
    if actual == "misaligned" and (toolchain.family == "dpcpp" or kind == "shared"):
        pytest.xfail(f"{toolchain.name} {kind} USM returned a misaligned pointer")
    assert actual == "null"


_PORTABLE_ATOMICS = """#include <sycl/sycl.hpp>
#include <iostream>
class PortableCounters;
static constexpr int step = 1;
static int &counter_at(int *pointer) {
  int *alias = pointer;
  return *alias;
}
int main() {
  sycl::queue q;
  int values[] = {0, 0, 0};
  {
    sycl::buffer<int, 1> totals(values, sycl::range<1>(3));
    q.submit([&](sycl::handler &h) {
      auto out = totals.get_access<sycl::access_mode::read_write>(h);
      sycl::local_accessor<int, 1> local(sycl::range<1>(1), h);
      h.parallel_for<PortableCounters>(
          sycl::nd_range<1>(8, 4), [=](sycl::nd_item<1> it) {
        if (it.get_local_linear_id() == 0) local[0] = 0;
        sycl::group_barrier(it.get_group());
        int *local_value = local.get_multi_ptr<sycl::access::decorated::no>().get();
        int *global_values = out.get_multi_ptr<sycl::access::decorated::no>().get();
        sycl::atomic_ref<int, sycl::memory_order::relaxed,
            sycl::memory_scope::work_group, sycl::access::address_space::local_space>
            group_total(counter_at(local_value));
        sycl::atomic_ref<int, sycl::memory_order::relaxed,
            sycl::memory_scope::device, sycl::access::address_space::global_space>
            device_total(counter_at(global_values + 2));
        group_total.fetch_add(step);
        device_total.fetch_add(step);
        sycl::group_barrier(it.get_group());
        if (it.get_local_linear_id() == 0)
          out[it.get_group_linear_id()] = group_total.load();
      });
    }).wait_and_throw();
  }
  std::cout << values[0] << ' ' << values[1] << ' ' << values[2] << '\\n';
}
"""


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
def test_atomic_ref_matching_scopes_and_explicit_address_spaces(tmp_path, toolchain):
    # The same pointer helper receives both local and global storage. The
    # caller carries the originating address space under the inference rules.
    assert _probe(tmp_path, toolchain, _PORTABLE_ATOMICS) == "4 4 8"


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_portable_atomic_kernel_when_names_are_required(tmp_path, toolchain):
    assert (
        _probe(tmp_path, toolchain, _PORTABLE_ATOMICS, "-fno-sycl-unnamed-lambda")
        == "4 4 8"
    )
    unnamed = tmp_path / "unnamed.cpp"
    unnamed.write_text(
        _PORTABLE_ATOMICS.replace("parallel_for<PortableCounters>", "parallel_for")
    )
    accepted = _compile(
        toolchain, "-fsycl-unnamed-lambda", "-fsyntax-only", str(unnamed)
    )
    assert accepted.returncode == 0, accepted.stderr
    rejected = _compile(
        toolchain, "-fno-sycl-unnamed-lambda", "-fsyntax-only", str(unnamed)
    )
    assert rejected.returncode != 0
    assert "provide a kernel name" in rejected.stderr


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    ("target", "architecture", "flags"),
    [
        pytest.param(
            "nvidia_gpu_sm_80",
            "__SYCL_TARGET_NVIDIA_GPU_SM_80__",
            ("-nocudainc", "-nocudalib"),
            id="cuda-sm80",
        ),
        pytest.param(
            "amd_gpu_gfx90a",
            "__gfx90a__",
            ("-fno-sycl-libspirv", "-nogpulib"),
            id="amd-gfx90a",
        ),
    ],
)
def test_portable_atomic_kernel_gpu_frontends(
    tmp_path, toolchain, target, architecture, flags
):
    if reason := toolchain.available():
        pytest.skip(reason)
    source = tmp_path / "portable.cpp"
    source.write_text(
        f"#if !defined(__SYCL_DEVICE_ONLY__) || !defined({architecture})\n"
        '#error "expected the selected SYCL device frontend"\n#endif\n'
        + _PORTABLE_ATOMICS
    )
    result = _compile(
        toolchain,
        "--offload-new-driver",
        "-fsycl-device-only",
        f"-fsycl-targets={target}",
        "-fno-sycl-unnamed-lambda",
        *flags,
        "-fsyntax-only",
        str(source),
    )
    assert result.returncode == 0, result.stderr


_CONTEXT_ATOMICS = """#include <sycl/sycl.hpp>
#include <algorithm>
#include <atomic>
#include <iostream>
#include <iterator>
#include <set>

template<class ContextInfo, class DeviceInfo>
bool common_capabilities(const sycl::context &ctx, const sycl::device &first,
                         const sycl::device &second) {
  const auto left = first.get_info<DeviceInfo>();
  const auto right = second.get_info<DeviceInfo>();
  const std::set a(left.begin(), left.end());
  const std::set b(right.begin(), right.end());
  std::set<typename ContextInfo::return_type::value_type> common;
  std::set_intersection(a.begin(), a.end(), b.begin(), b.end(),
                        std::inserter(common, common.end()));
  const auto reported = ctx.get_info<ContextInfo>();
  return common == std::set(reported.begin(), reported.end());
}

class SystemCounter;
int main() {
  using namespace sycl;
  auto root = queue{}.get_device();
  const auto partitions = root.get_info<info::device::partition_properties>();
  const auto units = root.get_info<info::device::max_compute_units>();
  constexpr auto equally = info::partition_property::partition_equally;
  if (units < 2 || std::find(partitions.begin(), partitions.end(), equally) == partitions.end()) {
    std::cout << "no partitions";
    return 0;
  }
  const auto parts = root.create_sub_devices<equally>(units / 2);
  if (parts.size() < 2 || parts[0] == parts[1]) return 1;
  const auto &first = parts[0];
  const auto &second = parts[1];
  const context ctx({first, second});
  if (ctx.get_devices().size() != 2) return 2;
  namespace context_info = info::context;
  namespace device_info = info::device;
  std::cout
      << common_capabilities<context_info::atomic_memory_order_capabilities,
                             device_info::atomic_memory_order_capabilities>(ctx, first, second)
      << common_capabilities<context_info::atomic_memory_scope_capabilities,
                             device_info::atomic_memory_scope_capabilities>(ctx, first, second)
      << common_capabilities<context_info::atomic_fence_order_capabilities,
                             device_info::atomic_fence_order_capabilities>(ctx, first, second)
      << common_capabilities<context_info::atomic_fence_scope_capabilities,
                             device_info::atomic_fence_scope_capabilities>(ctx, first, second)
      << '\\n';
  const auto scopes = ctx.get_info<context_info::atomic_memory_scope_capabilities>();
  if (!first.has(aspect::usm_shared_allocations) ||
      !first.has(aspect::usm_atomic_shared_allocations) ||
      !second.has(aspect::usm_atomic_shared_allocations) ||
      std::find(scopes.begin(), scopes.end(), memory_scope::system) == scopes.end()) {
    std::cout << "no system atomics";
    return 0;
  }
  queue one(ctx, first), two(ctx, second);
  using device_atomic = atomic_ref<int, memory_order::relaxed, memory_scope::system,
                                   access::address_space::global_space>;
  constexpr auto alignment = std::max(device_atomic::required_alignment,
                                      std::atomic_ref<int>::required_alignment);
  auto *count = aligned_alloc_shared<int>(alignment, 1, one);
  if (!count) return 3;
  *count = 0;
  constexpr int increments = 128;
  auto increment = [count](queue &q) {
    return q.parallel_for<SystemCounter>(range<1>(increments), [=](id<1>) {
      device_atomic(*count).fetch_add(1);
    });
  };
  auto one_done = increment(one);
  auto two_done = increment(two);
  {
    std::atomic_ref<int> value(*count);
    for (int i = 0; i < increments; ++i) value.fetch_add(1, std::memory_order_relaxed);
  }
  one_done.wait_and_throw();
  two_done.wait_and_throw();
  std::cout << *count;
  free(count, ctx);
}
"""


@pytest.fixture(scope="module", params=selected("dpcpp"), ids=lambda t: t.name)
def context_atomics(request, tmp_path_factory):
    actual = _probe(
        tmp_path_factory.mktemp("sycl-context-atomics"),
        request.param,
        _CONTEXT_ATOMICS,
        "-std=c++20",
    )
    if actual == "no partitions":
        pytest.skip("selected device does not support equal partitioning")
    capabilities, counter = actual.splitlines()
    return capabilities, counter


def test_context_atomic_capabilities_match_member_intersection(context_atomics):
    capabilities, _ = context_atomics
    assert capabilities == "1111"


def test_system_atomic_ref_across_host_and_subdevices(context_atomics):
    _, counter = context_atomics
    if counter == "no system atomics":
        pytest.skip("sub-devices do not share system-scope atomics on shared USM")
    assert counter == "384"


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    "edit",
    [sycl_standard_images.RANK_CHANGED, sycl_standard_images.BODY_ONLY],
    ids=lambda e: e.name,
)
def test_sycl_2020_device_image_accessor_compatibility(tmp_path, toolchain, edit):
    if reason := toolchain.available():
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


_DEVICE_IMAGE_READS = """#include <sycl/sycl.hpp>
#include <iostream>
class SampledRead;
class UnsampledRead;
int main() {
  using namespace sycl;
  queue q;
  if (!q.get_device().has(aspect::image)) {
    std::cout << "unavailable";
    return 0;
  }
  const int4 sampled_pixels[] = {int4(11, 22, 33, 44), int4(19, 20, 21, 22)};
  int4 unsampled_pixels[] = {int4(11, 22, 33, 44), int4(19, 20, 21, 22)};
  image_sampler sampler{addressing_mode::clamp_to_edge,
      coordinate_normalization_mode::unnormalized, filtering_mode::nearest};
  sampled_image<2> sampled(sampled_pixels, image_format::r32b32g32a32_sint,
                          sampler, range<2>(2, 1));
  unsampled_image<2> unsampled(unsampled_pixels, image_format::r32b32g32a32_sint,
                              range<2>(2, 1));
  int result[] = {0, 0};
  {
    buffer<int, 1> out(result, range<1>(2));
    q.submit([&](handler &h) {
      auto values = out.get_access<access_mode::read_write>(h);
      sampled_image_accessor<int4, 2> access(sampled, h);
      h.single_task<SampledRead>([=] { values[0] = access.read(float2(0.5f, 0.5f))[0]; });
    }).wait_and_throw();
    q.submit([&](handler &h) {
      auto values = out.get_access<access_mode::read_write>(h);
      unsampled_image_accessor<int4, 2, access_mode::read> access(unsampled, h);
      h.single_task<UnsampledRead>([=] { values[1] = access.read(int2(1, 0))[0]; });
    }).wait_and_throw();
  }
  std::cout << result[0] << ' ' << result[1];
}
"""


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_sycl_2020_device_image_reads_when_available(tmp_path, toolchain):
    actual = _probe(tmp_path, toolchain, _DEVICE_IMAGE_READS)
    if actual == "unavailable":
        pytest.skip("selected device does not advertise aspect::image")
    assert actual == "11 19"


_HOST_IMAGE_READS = """#include <sycl/sycl.hpp>
#include <array>
#include <iostream>
int main() {
  using namespace sycl;
  using Pixel = std::array<int, 4>;
  const std::array<Pixel, 6> source{{
      {11, 12, 13, 14}, {21, 22, 23, 24}, {90, 90, 90, 90},
      {31, 32, 33, 34}, {41, 42, 43, 44}, {90, 90, 90, 90}}};
  auto pixels = source;
  const range<2> extent(2, 2);
  const range<1> row_pitch(3 * sizeof(Pixel));
  const image_sampler sampler{addressing_mode::clamp_to_edge,
      coordinate_normalization_mode::unnormalized, filtering_mode::nearest};
  {
    sampled_image<2> sampled(source.data(), image_format::r32b32g32a32_sint,
                            sampler, extent, row_pitch);
    unsampled_image<2> unsampled(pixels.data(), image_format::r32b32g32a32_sint,
                                extent, row_pitch);
ACCESS
  }
  std::cout << pixels[4][0] << ' ' << pixels[5][0];
}
"""

_HOST_IMAGE_ACCESS = """\
    host_sampled_image_accessor<int4, 2> read(sampled);
    host_unsampled_image_accessor<int4, 2, access_mode::read_write> write(unsampled);
    std::cout << read.read(float2(1.5f, 1.5f))[0] << ' '
              << write.read(int2(0, 1))[0] << ' ';
    write.write(int2(1, 1), int4(51, 52, 53, 54));
    std::cout << write.read(int2(1, 1))[0] << ' ';
"""

_HOST_TASK_IMAGE_ACCESS = """\
    queue q;
    int sampled_value = 0;
    int initial_value = 0;
    auto read_done = q.submit([&](handler &h) {
      sampled_image_accessor<int4, 2, image_target::host_task> read(sampled, h);
      unsampled_image_accessor<int4, 2, access_mode::read, image_target::host_task>
          unsampled_read(unsampled, h);
      h.host_task([=, &sampled_value, &initial_value] {
        sampled_value = read.read(float2(1.5f, 1.5f))[0];
        initial_value = unsampled_read.read(int2(1, 1))[0];
      });
    });
    auto write_done = q.submit([&](handler &h) {
      unsampled_image_accessor<int4, 2, access_mode::write, image_target::host_task>
          write(unsampled, h);
      h.host_task([=] { write.write(int2(1, 1), int4(51, 52, 53, 54)); });
    });
    write_done.wait_and_throw();
    read_done.wait_and_throw();
    host_unsampled_image_accessor<int4, 2, access_mode::read> final_read(unsampled);
    std::cout << sampled_value << ' ' << initial_value << ' '
              << final_read.read(int2(1, 1))[0] << ' ';
"""


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    ("access", "expected"),
    [
        pytest.param(_HOST_IMAGE_ACCESS, "41 31 51 51 90", id="host-accessor"),
        pytest.param(_HOST_TASK_IMAGE_ACCESS, "41 41 51 51 90", id="host-task"),
    ],
)
def test_sycl_2020_host_image_row_pitch_and_writeback(
    tmp_path, toolchain, access, expected
):
    assert _probe(tmp_path, toolchain, _HOST_IMAGE_READS.replace("ACCESS", access)) == (
        expected
    )


_SELECTED_BUNDLE = """#include <sycl/sycl.hpp>
#include <iostream>
#include <type_traits>
#include <vector>
class SelectedKernel;
class SiblingKernel;
template<sycl::bundle_state State>
sycl::kernel_bundle<sycl::bundle_state::executable> executable(
    const sycl::kernel_bundle<State> &bundle) {
  if constexpr (State == sycl::bundle_state::input) return sycl::build(bundle);
  else return bundle;
}
int main() {
  using namespace sycl;
  constexpr auto state = bundle_state::SOURCE_STATE;
  using Image = device_image<state>;
  static_assert(!std::is_default_constructible_v<Image>);
  queue q;
  auto device = q.get_device();
  auto target = get_kernel_id<SelectedKernel>();
  auto sibling = get_kernel_id<SiblingKernel>();
  q.single_task<SiblingKernel>([] {}).wait_and_throw();
  auto ctx = q.get_context();
  auto reject = [](const Image &) { return false; };
  auto none = get_kernel_bundle<state>(ctx, {device, device}, reject);
  if (!none.empty() || none.begin() != none.end() || none.has_kernel(target) ||
      none.get_devices() != std::vector<sycl::device>{device} ||
      none.get_context() != ctx) return 2;
  try {
    get_kernel_bundle<state>(ctx, std::vector<sycl::device>{}, reject);
    return 3;
  } catch (const sycl::exception &e) {
    if (e.code() != sycl::make_error_code(sycl::errc::invalid)) return 4;
  }
#ifdef SELECT_BY_NAME
  auto selected = get_kernel_bundle<SelectedKernel, state>(ctx, {device, device});
#else
  auto selected = get_kernel_bundle<state>(
      ctx, {device, device}, [&](const Image &image) {
        return image.has_kernel(target, device) && !image.has_kernel(sibling);
      });
#endif
  if (selected.get_devices() != std::vector<sycl::device>{device} ||
      !has_kernel_bundle<state>(ctx, {device}, {target})) return 5;
  if (selected.empty() || !selected.has_kernel(target, device) ||
      selected.has_kernel(sibling, device)) return 1;
  auto bundle = executable(selected);
  const bool opencl_cpu = q.get_backend() == backend::opencl && device.is_cpu();
  std::cout << (opencl_cpu ? "selected on OpenCL CPU" : "selected") << std::endl;
  int value = 0;
  {
    buffer<int, 1> out(&value, range<1>(1));
    q.submit([&](handler &h) {
      h.use_kernel_bundle(bundle);
      auto result = out.get_access<access_mode::write>(h);
      h.single_task<SelectedKernel>([=] { result[0] = 42; });
    }).wait_and_throw();
  }
  std::cout << value;
}
"""


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("state", ["input", "executable", "named-executable"])
def test_launch_from_selected_device_image(tmp_path, toolchain, state):
    flags = ["-fsycl-device-code-split=per_kernel"]
    if state == "named-executable":
        flags.append("-DSELECT_BY_NAME")
    result = _run_probe(
        tmp_path,
        toolchain,
        _SELECTED_BUNDLE.replace("SOURCE_STATE", state.removeprefix("named-")),
        *flags,
    )
    actual = result.stdout.splitlines()
    if (
        state == "executable"
        and result.returncode == -signal.SIGSEGV
        and actual == ["selected on OpenCL CPU"]
    ):
        pytest.xfail(
            "DPC++ OpenCL CPU crashes when launching the selected executable bundle"
        )
    assert result.returncode == 0, result.stderr
    assert actual in (["selected", "42"], ["selected on OpenCL CPU", "42"])
