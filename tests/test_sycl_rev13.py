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
        sycl::atomic_ref<int, sycl::memory_order::relaxed,
            sycl::memory_scope::work_group, sycl::access::address_space::local_space>
            group_total(local[0]);
        sycl::atomic_ref<int, sycl::memory_order::relaxed,
            sycl::memory_scope::device, sycl::access::address_space::global_space>
            device_total(out[2]);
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
    # A named kernel and explicit global/local spaces also exercise a program
    # that does not depend on the full profile's generic address-space mode.
    assert _probe(tmp_path, toolchain, _PORTABLE_ATOMICS) == "4 4 8"


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_portable_atomic_kernel_when_names_are_required(tmp_path, toolchain):
    assert (
        _probe(tmp_path, toolchain, _PORTABLE_ATOMICS, "-fno-sycl-unnamed-lambda")
        == "4 4 8"
    )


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


_SELECTED_BUNDLE = """#include <sycl/sycl.hpp>
#include <iostream>
#include <type_traits>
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
  auto selected = get_kernel_bundle<state>(
      q.get_context(), {device}, [&](const Image &image) {
        return image.has_kernel(target, device) && !image.has_kernel(sibling);
      });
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
@pytest.mark.parametrize("state", ["input", "executable"])
def test_launch_from_selected_device_image(tmp_path, toolchain, state):
    result = _run_probe(
        tmp_path,
        toolchain,
        _SELECTED_BUNDLE.replace("SOURCE_STATE", state),
        "-fsycl-device-code-split=per_kernel",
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
