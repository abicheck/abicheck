"""SYCL edits built by the real DPC++ compiler, judged and executed.

``python -m abiforge.run.sycl_dpcpp OUT [--select NAME,...] [--toolchain NAME]``

The ``operators/sycl.py`` corpus cells model what DPC++ emits (offload
images, property sets, runtime siblings) with a plain C compiler. This runner
builds the same edits as SYCL source with ``icpx -fsycl``, so the compiler's
own output is the input. Each edit runs once per selected DPC++-family
toolchain (``run/sycl_toolchains.py``) and is recorded as a ``sycl``-tier
coverage cell. For each edit it:

1. builds the old and the new library (``libsy.so`` with ``api.h``);
2. asks the checker (``checkers.protocol``) for the verdict and kinds and
   compares them with the edit's declared ground truth;
3. when the edit declares a consumer outcome, builds a consumer against the
   old library and runs it with the new one on a SYCL device (the OpenCL CPU
   device by default, ``ONEAPI_DEVICE_SELECTOR``): the execution oracle.

Ground truth comes from the SYCL runtime's rules, never from the checker: a
device image that imports a ``SYCL_EXTERNAL`` function another image no
longer exports fails to build when the runtime links the program; a host
symbol that went away fails at load; a requirement the device meets, or a
change internal to the library, runs.

Needs ``icpx`` on PATH (``scripts/install_dpcpp.sh``) and, for the execution
oracle, a SYCL device. AdaptiveCpp uses the same frozen client runner for
shared host-interface edits.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.run.sycl_toolchains import ICPX, SyclToolchain, record, selected

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.checkers.protocol import Judgement


DEPS = "-fsycl-allow-device-image-dependencies"

_HEADER = """#pragma once
#include <cstddef>
{queue_declaration}
void scale(sycl::queue &q, float *p, std::size_t n);
{reduce_decl}
{api}
"""
_QUEUE_DECLARATIONS = {
    "dpcpp": "namespace sycl { inline namespace _V1 { class queue; } }",
    "acpp": (
        "namespace hipsycl { namespace sycl { class queue; } }\n"
        "namespace sycl { using hipsycl::sycl::queue; }"
    ),
}
_LIB = """#include <sycl/sycl.hpp>
#include "api.h"
using namespace sycl;
{globals}
SYCL_EXTERNAL float sy_help(float x) {{ return x * 2; }}
{extra}
void scale(queue &q, float *p, size_t n) {{
  q.submit([&](handler &h) {{
    h.parallel_for<class sy_kern>({range}, [=]({item} it{kh}) {attrs} {{ {body} }});
  }}).wait();
}}
{reduce}
"""
# A kernel a consumer can name: its name type is declared at namespace scope.
_REDUCE = (
    "class sy_reduce;\nvoid reduce(queue &q, float *p) "
    "{ q.single_task<sy_reduce>([=]{ p[0] += 1; }).wait(); }"
)
_EXPORT = "SYCL_EXTERNAL float sy_scal(float x) { return x + 1; }"
BASE: dict[str, str] = {
    "api": "",
    "reduce_decl": "void reduce(sycl::queue &q, float *p);",
    "globals": "",
    "extra": _EXPORT,
    "range": "range<1>(n)",
    "item": "id<1>",
    "kh": "",
    "attrs": "",
    "body": "p[it] = sy_help(p[it]);",
    "reduce": _REDUCE,
}
_ND = {
    "range": "nd_range<1>(n, 32)",
    "item": "nd_item<1>",
    "body": "p[it.get_global_id(0)] = sy_help(1);",
}
_ND_2D = {
    "range": "nd_range<2>(range<2>(1, n), range<2>(1, 32))",
    "item": "nd_item<2>",
    "body": "p[it.get_global_id(1)] = sy_help(1);",
}
_SPEC = {"kh": ", kernel_handler kh"}
_SC = "constexpr specialization_id<{}> sy_sc{{{}}};"
_GET = "p[it] = kh.get_specialization_constant<sy_sc>();"
_SPEC_REMOVED_KIND = "sycl_spec_constant_removed"
_SPEC_DEFAULT_KIND = "sycl_spec_constant_default_changed"
_BUNDLE_CONSTANT = {
    "api": "inline constexpr sycl::specialization_id<int> sy_sc{7};",
    "extra": _EXPORT + "\nclass sy_kern;",
}
_BUNDLE_CONSTANT_USED = {**_BUNDLE_CONSTANT, **_SPEC, "body": _GET}
_BUNDLE_CONSTANT_UNUSED = {**_BUNDLE_CONSTANT, "body": "p[it] = 7;"}
_BUNDLE_CONSTANT_OTHER_KERNEL = """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler kh) {
    p[0] = kh.get_specialization_constant<sy_sc>();
  }).wait_and_throw();
}
"""
_BUNDLE_CONSTANT_ABSENT = "specialization constant absent in input kernel bundle"
_BUNDLE_CONSTANT_CHECK = """
    auto kernels = sycl::get_kernel_ids();
    auto found = std::find_if(kernels.begin(), kernels.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS7sy_kern";
    });
    if (found == kernels.end()) return 2;
    auto input = sycl::get_kernel_bundle<sycl::bundle_state::input>(
        q.get_context(), {q.get_device()}, {*found});
    if (!input.has_specialization_constant<sy_sc>()) {
      std::puts("specialization constant absent in input kernel bundle");
      return 3;
    }
    input.set_specialization_constant<sy_sc>(29);
    if (input.get_specialization_constant<sy_sc>() != 29) return 4;
    auto executable = sycl::build(input);
    auto kernel = executable.get_kernel(*found);
    q.submit([&](sycl::handler &h) {
      h.set_arg(0, p);
      h.parallel_for(sycl::range<1>(64), kernel);
    }).wait_and_throw();
    if (p[0] != 29) return 5;
"""


def _bundle_default_member(extra: int) -> dict[str, str]:
    return {
        "api": "int reported_default(sycl::queue &);",
        "globals": f"""struct Sample {{ int used; int bundle_only; }};
namespace {{
constexpr sycl::specialization_id<Sample> private_default{{Sample{{1, {extra}}}}};
}}
""",
        "extra": _EXPORT
        + """
class sy_reduce;
int reported_default(queue &q) {
  auto id = get_kernel_id<sy_reduce>();
  auto bundle = get_kernel_bundle<bundle_state::input>(
      q.get_context(), {q.get_device()}, {id});
  if (!bundle.has_specialization_constant<private_default>()) return -1;
  return bundle.get_specialization_constant<private_default>().bundle_only;
}
""",
        "reduce": """void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    p[0] = h.get_specialization_constant<private_default>().used;
  }).wait_and_throw();
}
""",
    }


_PER_KERNEL_SPIR64_FLAGS = (
    "-fsycl-targets=spir64",
    "-fsycl-device-code-split=per_kernel",
)
_INPUT_BUNDLE_ABSENT = "named kernel's input bundle unavailable"
_INPUT_BUNDLE_CHECK = """
    auto ids = sycl::get_kernel_ids();
    auto found = std::find_if(ids.begin(), ids.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    });
    if (found == ids.end() || p[0] != 3) return 2;
    auto ctx = q.get_context();
    std::vector<sycl::device> devices{q.get_device()};
    std::vector<sycl::kernel_id> kernels{*found};
    if (!sycl::has_kernel_bundle<sycl::bundle_state::executable>(ctx, devices, kernels)) return 3;
    if (!sycl::has_kernel_bundle<sycl::bundle_state::input>(ctx, devices, kernels)) {
      std::puts("named kernel's input bundle unavailable");
      return 4;
    }
    auto input = sycl::get_kernel_bundle<sycl::bundle_state::input>(ctx, devices, kernels);
    auto joined = sycl::join<sycl::bundle_state::input>({input});
    auto object = sycl::compile(joined, devices);
    auto executable = sycl::link({object}, devices);
    auto kernel = executable.get_kernel(*found);
    q.submit([&](sycl::handler &h) {
      h.set_arg(0, p);
      h.single_task(kernel);
    }).wait_and_throw();
    if (p[0] != 4) return 5;
"""
_KERNEL_INCOMPATIBLE = "registered kernel became incompatible with the CPU"
_KERNEL_COMPATIBILITY_CHECK = """
    if (p[0] != 3.0f) return 2;
    auto ids = sycl::get_kernel_ids();
    auto id = std::find_if(ids.begin(), ids.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    });
    if (id == ids.end()) return 3;
    auto dev = q.get_device();
    auto ctx = q.get_context();
    std::vector<sycl::kernel_id> excluded;
    auto input = sycl::get_kernel_bundle<sycl::bundle_state::input>(
      ctx, {dev}, [&](const sycl::device_image<sycl::bundle_state::input> &image) {
        if (image.has_kernel(*id, dev)) return true;
        for (const auto &candidate : ids) {
          if (image.has_kernel(candidate, dev)) excluded.push_back(candidate);
        }
        return false;
      });
    if (excluded.empty()) return 4;
    if (!sycl::is_compatible(std::vector<sycl::kernel_id>{*id}, dev)) {
      if (!input.empty() ||
          sycl::has_kernel_bundle<sycl::bundle_state::executable>(ctx, {dev}, {*id}))
        return 5;
      std::puts("registered kernel became incompatible with the CPU");
      return 6;
    }
    auto bundle = sycl::get_kernel_bundle<sycl::bundle_state::executable>(
      ctx, {dev}, [&](const sycl::device_image<sycl::bundle_state::executable> &image) {
        return image.has_kernel(*id, dev);
      });
    if (bundle.empty() || !bundle.has_kernel(*id, dev) || bundle.get_context() != ctx)
      return 7;
    for (auto &image : bundle) {
      if (!image.has_kernel(*id) || !image.has_kernel(*id, dev)) return 8;
    }
    auto only_selected = [&](const auto &selected) {
      return selected.has_kernel(*id, dev) &&
             std::none_of(excluded.begin(), excluded.end(), [&](const sycl::kernel_id &other) {
               return selected.has_kernel(other, dev);
             });
    };
    if (!only_selected(input)) return 9;
    auto built = sycl::build(input);
    if (!only_selected(built)) return 10;
    auto kernel = built.get_kernel(*id);
    q.submit([&](sycl::handler &h) {
      h.set_arg(0, p);
      h.single_task(kernel);
    }).wait_and_throw();
    if (p[0] != 4) return 11;
"""
_OPENCL_NATIVE_HEADER = "#define CL_TARGET_OPENCL_VERSION 120\n#include <CL/cl.h>"
_NATIVE_BUNDLE_KERNEL_ABSENT = "named kernel unavailable for OpenCL bundle interop"
_NATIVE_BUNDLE_CHECK = """
    if (p[0] != 3.0f) return 2;
    auto ids = sycl::get_kernel_ids();
    auto id = std::find_if(ids.begin(), ids.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    });
    if (id == ids.end()) {
      std::puts("named kernel unavailable for OpenCL bundle interop");
      return 3;
    }
    auto device = q.get_device();
    auto context = q.get_context();
    auto programs = [&] {
      auto bundle =
          sycl::get_kernel_bundle<sycl::bundle_state::executable>(context, {device}, {*id});
      return sycl::get_native<sycl::backend::opencl>(bundle);
    }();
    if (programs.size() != 1) return 4;
    auto native = programs.front();
    auto opencl_device = sycl::get_native<sycl::backend::opencl>(device);
    cl_program_binary_type format = 0;
    auto status = clGetProgramBuildInfo(native, opencl_device, CL_PROGRAM_BINARY_TYPE,
                                        sizeof(format), &format, nullptr);
    if (clReleaseDevice(opencl_device) != CL_SUCCESS || status != CL_SUCCESS
        || format != CL_PROGRAM_BINARY_TYPE_EXECUTABLE) return 5;
    auto interop = sycl::make_kernel_bundle<sycl::backend::opencl, sycl::bundle_state::executable>(
      native, context);
    if (clReleaseProgram(native) != CL_SUCCESS) return 6;
    if (interop.empty() || interop.get_context() != context) return 7;
    auto retained = sycl::get_native<sycl::backend::opencl>(interop);
    if (retained.size() != 1 || retained.front() != native) return 8;
    auto native_kernel = clCreateKernel(retained.front(), id->get_name(), &status);
    if (clReleaseProgram(retained.front()) != CL_SUCCESS) return 9;
    if (status != CL_SUCCESS || !native_kernel) return 10;
    cl_kernel retained_kernel = nullptr;
    {
      auto kernel = sycl::make_kernel<sycl::backend::opencl>(native_kernel, context);
      if (clReleaseKernel(native_kernel) != CL_SUCCESS) return 11;
      q.submit([&](sycl::handler &h) {
        h.set_arg(0, p);
        h.single_task(kernel);
      }).wait_and_throw();
      retained_kernel = sycl::get_native<sycl::backend::opencl>(kernel);
      if (retained_kernel != native_kernel) return 12;
    }
    cl_uint arguments = 0;
    status = clGetKernelInfo(retained_kernel, CL_KERNEL_NUM_ARGS,
                             sizeof(arguments), &arguments, nullptr);
    if (clReleaseKernel(retained_kernel) != CL_SUCCESS || status != CL_SUCCESS ||
        arguments != 1 || p[0] != 4) return 13;
"""


_OPENCL_CLIENT_HEADER = f"""#ifdef SYCL_LANGUAGE_VERSION
{_OPENCL_NATIVE_HEADER}
#endif
"""
_OPENCL_EVENT_HEADER = (
    _OPENCL_CLIENT_HEADER + "namespace sycl { inline namespace _V1 { class event; } }\n"
)


def _native_event_default(value: int) -> dict[str, str]:
    return {
        "api": _OPENCL_EVENT_HEADER
        + f"""
sycl::event fill_after_native_event(sycl::queue &, const sycl::event &, float *,
                                    int value = {value});
""",
        "extra": _EXPORT
        + """
event fill_after_native_event(queue &q, const event &dependency, float *p, int value) {
  return q.submit([&](handler &h) {
    h.depends_on(dependency);
    h.single_task<class opencl_native_event_fill>([=] { *p = value; });
  });
}
""",
    }


_NATIVE_EVENT_CHECK = """
    constexpr auto backend = sycl::backend::opencl;
    auto device = sycl::get_native<backend>(q.get_device());
    cl_int status = CL_SUCCESS;
    auto original_context = clCreateContext(nullptr, 1, &device, nullptr, nullptr, &status);
    if (status != CL_SUCCESS) return 2;
    auto original_queue = clCreateCommandQueue(original_context, device, 0, &status);
    if (clReleaseDevice(device) != CL_SUCCESS || status != CL_SUCCESS) return 3;
    cl_context retained_context = nullptr;
    cl_command_queue retained_queue = nullptr;
    cl_event retained_gate = nullptr;
    {
      auto context = sycl::make_context<backend>(original_context);
      auto imported_queue = sycl::make_queue<backend>(original_queue, context);
      retained_context = sycl::get_native<backend>(context);
      retained_queue = sycl::get_native<backend>(imported_queue);
      if (retained_context != original_context || retained_queue != original_queue) return 4;
      auto gate = clCreateUserEvent(retained_context, &status);
      if (status != CL_SUCCESS) return 5;
      auto dependency = sycl::make_event<backend>({gate}, context);
      if (clReleaseEvent(gate) != CL_SUCCESS) return 6;
      auto exported = sycl::get_native<backend>(dependency);
      if (exported.size() != 1 || exported.front() != gate) return 7;
      retained_gate = exported.front();
      auto *result = sycl::malloc_shared<float>(1, imported_queue);
      if (!result) return 8;
      *result = -1;
      auto done = fill_after_native_event(imported_queue, dependency, result);
      auto before = done.get_info<sycl::info::event::command_execution_status>();
      if (clSetUserEventStatus(retained_gate, CL_COMPLETE) != CL_SUCCESS) return 9;
      done.wait_and_throw();
      const float value = *result;
      sycl::free(result, context);
      if (before == sycl::info::event_command_status::complete || value != EXPECTED) return 10;
    }
    if (clReleaseCommandQueue(original_queue) != CL_SUCCESS ||
        clReleaseContext(original_context) != CL_SUCCESS) return 11;
    cl_int execution = 0;
    status = clGetEventInfo(retained_gate, CL_EVENT_COMMAND_EXECUTION_STATUS,
                            sizeof(execution), &execution, nullptr);
    if (clReleaseEvent(retained_gate) != CL_SUCCESS || status != CL_SUCCESS ||
        execution != CL_COMPLETE) return 12;
    cl_context from_queue = nullptr;
    status = clGetCommandQueueInfo(retained_queue, CL_QUEUE_CONTEXT,
                                   sizeof(from_queue), &from_queue, nullptr);
    if (clReleaseCommandQueue(retained_queue) != CL_SUCCESS || status != CL_SUCCESS ||
        from_queue != retained_context) return 13;
    cl_uint devices = 0;
    status = clGetContextInfo(retained_context, CL_CONTEXT_NUM_DEVICES,
                              sizeof(devices), &devices, nullptr);
    if (clReleaseContext(retained_context) != CL_SUCCESS || status != CL_SUCCESS ||
        devices != 1) return 14;
"""


def _native_buffer_default(factor: int) -> dict[str, str]:
    return {
        "api": _OPENCL_EVENT_HEADER
        + f"""typedef struct _cl_mem *cl_mem;
// Consumes one reference to raw and returns a retained reference.
cl_mem scale_native_buffer(sycl::queue &, cl_mem raw, const sycl::event &,
                           int factor = {factor});
""",
        "extra": _EXPORT
        + """
cl_mem scale_native_buffer(queue &q, cl_mem raw, const event &ready, int factor) {
  auto imported = make_buffer<backend::opencl, int>(raw, q.get_context(), ready);
  if (clReleaseMemObject(raw) != CL_SUCCESS)
    throw exception(make_error_code(errc::runtime), "releasing original OpenCL buffer");
  const auto extent = imported.get_range();
  q.submit([&](handler &h) {
    accessor values(imported, h, read_write);
    h.parallel_for<class scale_opencl_buffer>(extent, [=](id<1> i) { values[i] *= factor; });
  }).wait_and_throw();
  cl_mem retained = nullptr;
  for (auto candidate : get_native<backend::opencl>(imported)) {
    if (!retained && candidate == raw) {
      retained = candidate;
    } else if (clReleaseMemObject(candidate) != CL_SUCCESS) {
      throw exception(make_error_code(errc::runtime), "releasing extra OpenCL buffer reference");
    }
  }
  return retained;
}
""",
    }


_NATIVE_BUFFER_CHECK = """
    constexpr auto backend = sycl::backend::opencl;
    const auto context = q.get_context();
    auto native_context = sycl::get_native<backend>(context);
    auto native_device = sycl::get_native<backend>(q.get_device());
    cl_int status = CL_SUCCESS;
    auto producer = clCreateCommandQueue(native_context, native_device, 0, &status);
    if (clReleaseDevice(native_device) != CL_SUCCESS || status != CL_SUCCESS) return 2;
    const int input[]{3, 5, 7, 11};
    auto raw = clCreateBuffer(native_context, CL_MEM_READ_WRITE, sizeof(input), nullptr, &status);
    if (clReleaseContext(native_context) != CL_SUCCESS || status != CL_SUCCESS) return 3;
    cl_event wrote = nullptr;
    if (clEnqueueWriteBuffer(producer, raw, CL_FALSE, 0, sizeof(input), input,
                             0, nullptr, &wrote) != CL_SUCCESS ||
        clFlush(producer) != CL_SUCCESS) return 4;
    cl_mem retained = nullptr;
    {
      auto ready = sycl::make_event<backend>({wrote}, context);
      if (clReleaseEvent(wrote) != CL_SUCCESS) return 5;
      retained = scale_native_buffer(q, raw, ready);
    }
    if (retained != raw) return 6;
    int output[4]{};
    status = clEnqueueReadBuffer(producer, retained, CL_TRUE, 0, sizeof(output), output,
                                 0, nullptr, nullptr);
    if (clReleaseMemObject(retained) != CL_SUCCESS ||
        clReleaseCommandQueue(producer) != CL_SUCCESS || status != CL_SUCCESS) return 7;
    for (int i = 0; i < 4; ++i) {
      if (output[i] != FACTOR * input[i]) return 8;
    }
"""


def _linked_opencl_default(bits: int) -> dict[str, str]:
    return {
        "api": _OPENCL_CLIENT_HEADER
        + f"""typedef struct _cl_program *cl_program;
cl_program link_opencl_program(sycl::queue &, int bits = {bits});
""",
        "extra": _EXPORT
        + """
#include <memory>
#include <vector>
cl_program link_opencl_program(queue &q, int bits) {
  constexpr auto backend = sycl::backend::opencl;
  using Program = std::unique_ptr<_cl_program, decltype(&clReleaseProgram)>;
  auto context = std::unique_ptr<_cl_context, decltype(&clReleaseContext)>(
      get_native<backend>(q.get_context()), &clReleaseContext);
  auto device = std::unique_ptr<_cl_device_id, decltype(&clReleaseDevice)>(
      get_native<backend>(q.get_device()), &clReleaseDevice);
  auto device_id = device.get();
  auto compile_object = [&](const char *source) {
    cl_int status = CL_SUCCESS;
    Program compiled(clCreateProgramWithSource(context.get(), 1, &source, nullptr, &status),
                     &clReleaseProgram);
    if (status != CL_SUCCESS ||
        clCompileProgram(compiled.get(), 1, &device_id, "-cl-std=CL1.2", 0, nullptr,
                         nullptr, nullptr, nullptr) != CL_SUCCESS)
      throw exception(make_error_code(errc::build), "compiling OpenCL C object");
    cl_program_binary_type type = 0;
    if (clGetProgramBuildInfo(compiled.get(), device_id, CL_PROGRAM_BINARY_TYPE,
                              sizeof(type), &type, nullptr) != CL_SUCCESS ||
        type != CL_PROGRAM_BINARY_TYPE_COMPILED_OBJECT)
      throw exception(make_error_code(errc::build), "expected an OpenCL compiled object");
    std::size_t size = 0;
    if (clGetProgramInfo(compiled.get(), CL_PROGRAM_BINARY_SIZES, sizeof(size),
                         &size, nullptr) != CL_SUCCESS || size == 0)
      throw exception(make_error_code(errc::build), "reading OpenCL object size");
    std::vector<unsigned char> bytes(size);
    auto *write = bytes.data();
    if (clGetProgramInfo(compiled.get(), CL_PROGRAM_BINARIES, sizeof(write),
                         &write, nullptr) != CL_SUCCESS)
      throw exception(make_error_code(errc::build), "reading OpenCL object bytes");
    const auto *read = bytes.data();
    cl_int binary_status = CL_SUCCESS;
    Program reloaded(clCreateProgramWithBinary(context.get(), 1, &device_id, &size,
                                               &read, &binary_status, &status),
                     &clReleaseProgram);
    if (status != CL_SUCCESS || binary_status != CL_SUCCESS)
      throw exception(make_error_code(errc::build), "reloading OpenCL object bytes");
    return reloaded;
  };
  auto helper = compile_object("int twice(int x) { return 2*x; }");
  auto kernel = compile_object(bits == 32
    ? "int twice(int); __kernel void linked_scale(__global int *out, int x) { *out = twice(x); }"
    : "int twice(int); __kernel void linked_scale(__global int *out, long x) { *out = twice((int)x); }");
  cl_program inputs[]{helper.get(), kernel.get()};
  cl_int status = CL_SUCCESS;
  Program executable(clLinkProgram(context.get(), 1, &device_id, nullptr, 2,
                                   inputs, nullptr, nullptr, &status), &clReleaseProgram);
  if (status != CL_SUCCESS)
    throw exception(make_error_code(errc::build), "linking OpenCL compiled objects");
  return executable.release();
}
""",
    }


def _linked_opencl_check(scalar: str, other_scalar: str) -> str:
    return """
    constexpr auto backend = sycl::backend::opencl;
    auto context = q.get_context();
    auto program = link_opencl_program(q);
    if (!program) return 2;
    auto bundle = sycl::make_kernel_bundle<backend, sycl::bundle_state::executable>(program, context);
    if (clReleaseProgram(program) != CL_SUCCESS || bundle.get_context() != context) return 3;
    auto linked = sycl::get_native<backend>(bundle);
    if (linked.size() != 1 || linked.front() != program) return 4;
    cl_int status = CL_SUCCESS;
    auto raw = clCreateKernel(linked.front(), "linked_scale", &status);
    if (clReleaseProgram(linked.front()) != CL_SUCCESS || status != CL_SUCCESS) return 5;
    OTHER_SCALAR wrong = 7;
    SCALAR seed = 7;
    if (clSetKernelArg(raw, 1, sizeof(wrong), &wrong) != CL_INVALID_ARG_SIZE ||
        clSetKernelArg(raw, 1, sizeof(seed), &seed) != CL_SUCCESS) return 6;
    auto kernel = sycl::make_kernel<backend>(raw, context);
    if (clReleaseKernel(raw) != CL_SUCCESS) return 7;
    auto *result = sycl::malloc_shared<cl_int>(1, q);
    if (!result) return 8;
    *result = 0;
    q.submit([&](sycl::handler &h) {
      h.set_arg(0, result);
      h.set_arg(1, seed);
      h.single_task(kernel);
    }).wait_and_throw();
    const auto observed = *result;
    sycl::free(result, q);
    if (observed != 14) return 9;
""".replace("OTHER_SCALAR", other_scalar).replace("SCALAR", scalar)


_LOCAL_DEFAULT = (
    "namespace {{ constexpr sycl::specialization_id<int> local_default{{{}}}; }}"
)
_LOCAL_DEFAULT_REDUCE = """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    p[0] = h.get_specialization_constant<local_default>();
  }).wait_and_throw();
}
"""
_LOCAL_DEFAULT_SIBLING = (
    '#include <sycl/sycl.hpp>\n#include "api.h"\n'
    + _LOCAL_DEFAULT.format(7)
    + """
class sibling_default_kernel;
void sibling_default(sycl::queue &q, float *p) {
  q.single_task<sibling_default_kernel>([=](sycl::kernel_handler h) {
    p[1] = h.get_specialization_constant<local_default>();
  }).wait_and_throw();
}
"""
)
_LOCAL_COMPOSITE_SIBLING = """#include <sycl/sycl.hpp>
#include "api.h"
DECLARATION
class sibling_default_kernel;
void sibling_default(sycl::queue &q, float *p) {
  q.single_task<sibling_default_kernel>([=](sycl::kernel_handler h) {
    auto sample = h.get_specialization_constant<local_default>();
    p[1] = sample.total();
  }).wait_and_throw();
}
"""
_USM_ALLOCATION_CHECK = """
    auto *sample = allocate_samples(q);
    if (!sample) return 2;
    auto kind = sycl::get_pointer_type(sample, q.get_context());
    auto device = sycl::get_pointer_device(sample, q.get_context());
    sycl::free(sample, q);
    if (kind != sycl::usm::alloc::EXPECTED_KIND || device != q.get_device()) return 3;
"""
_USM_CONTEXT_CHECK = """
    const auto device = q.get_device();
    if (!device.has(sycl::aspect::usm_device_allocations)) return 2;
    const auto context = q.get_context();
    const auto foreign = sycl::context{device};
    if (foreign == context) return 3;
    sycl::queue second{context, device};
    auto *sample = allocate_samples(q);
    if (!sample) return 4;
    const auto kind = sycl::get_pointer_type(sample, context);
    const auto owner = sycl::get_pointer_device(sample, context);
    const auto foreign_kind = sycl::get_pointer_type(sample, foreign);
    bool foreign_device_rejected = false;
    try {
      (void)sycl::get_pointer_device(sample, foreign);
    } catch (const sycl::exception &e) {
      foreign_device_rejected = e.code() == sycl::make_error_code(sycl::errc::invalid);
    }
    const float input = 23;
    float output = 0;
    auto written = second.memcpy(sample, &input, sizeof(input));
    q.memcpy(&output, sample, sizeof(output), written).wait_and_throw();
    sycl::free(sample, context);
    if (kind != sycl::usm::alloc::EXPECTED_KIND || owner != device ||
        foreign_kind != sycl::usm::alloc::unknown || !foreign_device_rejected ||
        output != input) return 5;
"""
_MULTI_PTR_CONVERSION_CHECK = """
    copy_from_address_space(q, p);
    if (p[1] != EXPECTED_SAMPLE) return 2;
    for (auto origin : {address_origin::global_storage, address_origin::local_storage,
                        address_origin::private_storage}) {
      copy_from_address_space(q, p, origin);
      float expected = origin == address_origin::global_storage ? p[0] :
                       origin == address_origin::local_storage ? 41 : 59;
      if (p[1] != expected) return 3;
    }
"""
_PLACEHOLDER_WINDOW_CHECK = """
    update_buffer_window(q, p);
    if (p[0] != FIRST || p[1] != SECOND || p[2] != 30) return 2;
"""
_SUB_BUFFER_CHECK = """
    if (!update_sub_buffer(q, p)) return 2;
    if (p[0] != 13 || p[1] != EXPECTED_SECOND || p[2] != 11 || p[3] != 19)
      return 3;
"""
_BUFFER_WRITEBACK_CHECK = """
    write_buffer_copy(q, p);
    if (p[0] != EXPECTED_FIRST || p[1] != EXPECTED_SECOND) return 2;
"""
_QUEUE_PROFILING_CHECK = """
    auto queue = make_profile_queue(q);
    if (queue.has_property<sycl::property::queue::enable_profiling>() != EXPECTED_PROFILING)
      return 2;
    auto event = queue.single_task([=] { p[0] = 23; });
    event.wait_and_throw();
    if (p[0] != 23 || event.get_info<sycl::info::event::command_execution_status>()
                      != sycl::info::event_command_status::complete) return 3;
    try {
      auto start = event.get_profiling_info<sycl::info::event_profiling::command_start>();
      auto end = event.get_profiling_info<sycl::info::event_profiling::command_end>();
      if (!EXPECTED_PROFILING || end < start) return 4;
    } catch (const sycl::exception &e) {
      if (EXPECTED_PROFILING || e.code() != sycl::make_error_code(sycl::errc::invalid)) return 5;
    }
"""
_QUEUE_ORDER_CHECK = """
    auto queue = make_ordered_queue(q);
    if (queue.get_context() != q.get_context() || queue.get_device() != q.get_device() ||
        queue.is_in_order() != EXPECTED_ORDER ||
        queue.has_property<sycl::property::queue::in_order>() != EXPECTED_ORDER) return 2;
    auto first = queue.single_task([=] { p[0] = 23; });
    queue.submit([&](sycl::handler &h) {
      if (!EXPECTED_ORDER) h.depends_on(first);
      h.single_task([=] { p[1] = p[0] + 1; });
    }).wait_and_throw();
    if (p[1] != 24) return 3;
"""

_DG = (
    "namespace sycl_ext = sycl::ext::oneapi::experimental;\n"
    "sycl_ext::device_global<{}> sy_dg;"
)

# The consumer: the library's two entry points on one queue, and, when the
# edit builds with device-image dependencies, a kernel of its own that calls
# the library's SYCL_EXTERNAL sy_scal (resolved from the library's image when
# the runtime builds the consumer's program).
_CONSUMER = """#include <sycl/sycl.hpp>
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <exception>
#include <string_view>
#include "api.h"
{import_decl}
int main() {{
  try {{
    sycl::queue q;
    float *p = sycl::malloc_shared<float>(64, q);
    for (int i = 0; i < 64; ++i) p[i] = 1;
    scale(q, p, 64);
    reduce(q, p);
    {import_call}
    {check}
    std::printf("ok %g\\n", p[0]);
    sycl::free(p, q);
    return 0;
  }} catch (const std::exception &e) {{
    std::printf("error %s\\n", e.what());
    return 1;
  }}
}}
"""
_IMPORT_DECL = "SYCL_EXTERNAL float sy_scal(float x);"
_IMPORT_CALL = "q.single_task([=]{ p[1] = sy_scal(p[1]); }).wait();"
_FIND_REDUCE = """
    auto kernels = sycl::get_kernel_ids();
    if (std::none_of(kernels.begin(), kernels.end(), [](const sycl::kernel_id &id) {
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    })) return 1;
"""
_GET_REDUCE_KERNEL = """
    auto kernels = sycl::get_kernel_ids();
    auto kernel_id = std::find_if(kernels.begin(), kernels.end(), [](const sycl::kernel_id &id) {{
      return std::string_view(id.get_name()) == "_ZTS9sy_reduce";
    }});
    if (kernel_id == kernels.end()) return 2;
    auto bundle = sycl::get_kernel_bundle<sycl::bundle_state::executable>(
        q.get_context(), {{q.get_device()}}, {{*kernel_id}});
    auto kernel = bundle.get_kernel(*kernel_id);
"""
_LAUNCH_REDUCE = (
    _GET_REDUCE_KERNEL
    + """
    {setup}
    q.submit([&](sycl::handler &h) {{
      h.set_arg(0, p);
      h.set_arg(1, argument);
      h.single_task(kernel);
    }}).wait_and_throw();
    if (p[0] != {value}) return 3;
"""
)
_LAUNCH_REDUCE_WITH_GROUP = (
    _GET_REDUCE_KERNEL
    + """
    q.submit([&](sycl::handler &h) {{
      h.set_arg(0, p);
      h.parallel_for(sycl::nd_range<1>(64, {size}), kernel);
    }}).wait_and_throw();
    if (p[0] != 4.0f) return 3;
"""
)
_LAUNCH_REDUCE_WITH_LOCAL_ACCESSOR = (
    _GET_REDUCE_KERNEL.format()
    + """
    p[0] = 0;
    q.submit([&](sycl::handler &h) {
      sycl::local_accessor<int, 1> local(sycl::range<1>(2), h);
      h.set_arg(0, p);
      h.set_arg(1, local);
      h.parallel_for(sycl::nd_range<1>(64, 2), kernel);
    }).wait_and_throw();
    if (p[0] != 2) return 3;
"""
)
_ARGUMENT_KIND = "sycl_kernel_argument_abi_changed"
_INVALID_ARGUMENT_SIZE = "INVALID_KERNEL_ARGUMENT_SIZE"
_ASPECT_KIND = "sycl_kernel_aspect_required"
_LAUNCH_SIZE_KIND = "sycl_kernel_launch_size_required"
_CPU_AOT_TARGET = "spir64_x86_64"
_GPU_AOT_FLAGS = ("-fsycl-targets=intel_gpu_pvc,intel_gpu_bmg",)
_MULTI_CPU_FLAGS = (
    "--offload-new-driver",
    f"-fsycl-targets=spir64,{_CPU_AOT_TARGET}",
    f"-Xsycl-target-frontend={_CPU_AOT_TARGET}",
    "-DABIFORGE_CPU_AOT_IMAGE",
)


def _launch_requirements(
    jit_size: int, submitted_size: int, *, fp64: bool = False
) -> dict[str, str]:
    requires_fp64 = "[[sycl::device_has(sycl::aspect::fp64)]]" if fp64 else ""
    return {
        "reduce": f"""
#ifdef ABIFORGE_CPU_AOT_IMAGE
#define ABI_REQUIRED_GROUP 4
#define ABI_REQUIRED_ASPECTS
#else
#define ABI_REQUIRED_GROUP {jit_size}
#define ABI_REQUIRED_ASPECTS {requires_fp64}
#endif
class sy_reduce;
void reduce(queue &q, float *p) {{
  q.parallel_for<sy_reduce>(nd_range<1>(64, {submitted_size}),
      [=](nd_item<1> it) [[sycl::reqd_work_group_size(ABI_REQUIRED_GROUP)]]
      ABI_REQUIRED_ASPECTS {{
        p[it.get_global_id(0)] += 1;
      }}).wait_and_throw();
}}
"""
    }


def _launch_hint(attribute: str) -> dict[str, str]:
    return {
        "reduce": f"""
class sy_reduce;
void reduce(queue &q, float *p) {{
  q.parallel_for<sy_reduce>(nd_range<1>(64, 8), [=](nd_item<1> it)
      [[sycl::{attribute}]] {{ p[it.get_global_id(0)] += 1; }}).wait_and_throw();
}}
"""
    }


def _target_specialization_default(generic_default: int) -> dict[str, str]:
    return {
        **_SPEC,
        "globals": f"""
#ifdef ABIFORGE_CPU_AOT_IMAGE
{_SC.format("int", 1)}
#else
{_SC.format("int", generic_default)}
#endif
""",
        "body": _GET,
    }


def _local_specialization_default(
    value: int, *, runtime_sum: bool = False
) -> dict[str, str]:
    reduce = _LOCAL_DEFAULT_REDUCE
    if runtime_sum:
        reduce = reduce.replace(
            "h.get_specialization_constant<local_default>();",
            "h.get_specialization_constant<local_default>() + static_cast<int>(p[2]);",
        )
    return {
        "api": "void sibling_default(sycl::queue &, float *);",
        "globals": _LOCAL_DEFAULT.format(value),
        "reduce": reduce,
    }


def _local_composite_declaration(value: int, *, padded: bool) -> str:
    initial = f"0, {value}, 3" if padded else f"{value}, 3"
    return f"namespace {{ constexpr sycl::specialization_id<Sample> local_default{{Sample{{{initial}}}}}; }}"


def _local_composite_default(value: int, *, padded: bool) -> dict[str, str]:
    members = "char tag; int value; char extra;" if padded else "int value; int extra;"
    total = "tag + value + extra" if padded else "value + extra"
    return {
        "api": f"struct Sample {{ {members} int total() const {{ return {total}; }} }};\n"
        "void sibling_default(sycl::queue &, float *);",
        "globals": _local_composite_declaration(value, padded=padded),
        "reduce": """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    auto sample = h.get_specialization_constant<local_default>();
    p[0] = sample.total();
  }).wait_and_throw();
}
""",
    }


def _queryable_kernel(*, requires_gpu: bool) -> dict[str, str]:
    attribute = "[[sycl::device_has(sycl::aspect::gpu)]]" if requires_gpu else ""
    return {
        "reduce": f"""class sy_reduce;
void reduce(queue &q, float *p) {{
  if (q.get_device().is_cpu()) {{
    p[0] += 1;
    return;
  }}
  q.single_task<sy_reduce>([=] {attribute} {{ p[0] += 1; }}).wait_and_throw();
}}
"""
    }


def _captured_argument(
    type_name: str, *, aggregate: bool = False, initial: int = 7
) -> str:
    if aggregate:
        declaration = (
            f"struct Payload {{ {type_name} number; int items[2]; }}; "
            f"Payload argument{{{initial}, {{1, 2}}}};"
        )
        value = "argument.number + argument.items[1]"
    else:
        declaration = f"{type_name} argument = {initial};"
        value = "argument"
    return (
        "class sy_reduce;\nvoid reduce(queue &q, float *p) { "
        f"{declaration} q.single_task<sy_reduce>([p, argument] {{ "
        f"p[0] = static_cast<float>({value}); }}).wait_and_throw(); }}"
    )


def _functor_argument(value_type: str) -> dict[str, str]:
    return {
        "reduce": f"""struct sy_reduce {{
  float *out;
  {value_type} value;
  void operator()() const {{ out[0] = static_cast<float>(value); }}
}};
void reduce(queue &q, float *p) {{
  q.single_task(sy_reduce{{p, 7}}).wait_and_throw();
}}
"""
    }


def _local_accessor_capture(rank: int) -> dict[str, str]:
    shape, element = ("2", "local") if rank == 1 else ("1, 2", "local[0]")
    return {
        "reduce": f"""class sy_reduce;
void reduce(queue &q, float *p) {{
  q.submit([&](handler &h) {{
    local_accessor<int, {rank}> local(range<{rank}>({shape}), h);
    h.parallel_for<sy_reduce>(nd_range<1>(64, 2), [p, local](nd_item<1> it) {{
      int l = it.get_local_id(0);
      {element}[l] = l + 1;
      group_barrier(it.get_group());
      p[it.get_global_id(0)] = {element}[1 - l];
    }});
  }}).wait_and_throw();
}}
"""
    }


_GLOBAL_SCRATCH_REDUCE = """class sy_reduce;
void reduce(queue &q, float *p) {
  auto *scratch = sycl::malloc_shared<int>(64, q);
  if (!scratch) throw exception(make_error_code(errc::memory_allocation));
  q.submit([&](handler &h) {
    h.parallel_for<sy_reduce>(nd_range<1>(64, 2), [p, scratch](nd_item<1> it) {
      int l = it.get_local_id(0);
      int base = it.get_group(0) * 2;
      scratch[base + l] = l + 1;
      group_barrier(it.get_group());
      p[it.get_global_id(0)] = scratch[base + 1 - l];
    });
  }).wait_and_throw();
  sycl::free(scratch, q);
}
"""


def _atomic_compare_exchange(value_type: str) -> dict[str, str]:
    return {
        "reduce": f"""class sy_reduce;
void reduce(queue &q, float *p) {{
  using Value = {value_type};
  auto *scratch = sycl::malloc_shared<Value>(1, q);
  if (!scratch) throw exception(make_error_code(errc::memory_allocation));
  *scratch = 2;
  q.single_task<sy_reduce>([p, scratch] {{
    atomic_ref<Value, memory_order::relaxed, memory_scope::device,
               access::address_space::global_space> value(*scratch);
    Value expected = 1;
    bool rejected = !value.compare_exchange_strong(expected, 7,
        memory_order::acq_rel, memory_order::acquire);
    p[0] = rejected ? static_cast<float>(expected) : -1.0f;
    bool replaced = value.compare_exchange_strong(expected, 7,
        memory_order::acq_rel, memory_order::acquire);
    p[1] = replaced ? static_cast<float>(value.load()) : -1.0f;
  }}).wait_and_throw();
  sycl::free(scratch, q);
}}
"""
    }


_ATOMIC_COMPARE_EXCHANGE_CHECK = "if (p[0] != 2 || p[1] != 7 || p[2] != 2) return 2;"


@dataclass(frozen=True)
class SyclEdit:
    """One edit: the fields it changes on each side and its ground truth."""

    name: str
    old: dict[str, str]
    new: dict[str, str]
    why: str
    #: The SYCL kinds the checker must report, and nothing else from ``sycl_``.
    expected: frozenset[str]
    verdict_min: str = "BREAKING"
    verdict_max: str | None = None
    flags: tuple[str, ...] = ()
    #: "runs" / "fails" for the old-built consumer on the new library; None
    #: when this device and consumer witness nothing.
    consumer: str | None = None
    #: Also give the checker the public header (header-visible edits).
    headers: bool = False
    #: Further non-SYCL kinds the edit must produce.
    also: frozenset[str] = field(default_factory=frozenset)
    #: An extra assertion for the old-built consumer.
    consumer_check: str = ""
    #: A diagnostic emitted by the runtime if the edit breaks this consumer.
    consumer_error: str = ""
    requires_ocloc: bool = False
    requires_opencl_aot: bool = False
    #: Per kind, exact symbol, field or scope, and old/new values.
    image_changes: dict[str, frozenset[tuple[str, str, str, str]]] = field(
        default_factory=dict
    )
    #: Build the replacement with these flags when the edit changes packaging.
    new_flags: tuple[str, ...] | None = None
    #: Unchanged translation units linked into both libraries.
    extra_sources: dict[str, str] = field(default_factory=dict)
    #: Assertions for a consumer rebuilt with the new headers and library.
    rebuilt_consumer_check: str | None = None

    def unavailable(self, toolchain: SyclToolchain) -> str | None:
        if reason := toolchain.available():
            return reason
        if self.requires_ocloc and shutil.which("ocloc") is None:
            return "needs ocloc for Intel GPU AOT"
        if self.requires_opencl_aot and shutil.which("opencl-aot") is None:
            return "needs opencl-aot for Intel CPU AOT"
        return None


_ORDER = ("NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK", "BREAKING")


def _overloads(queue: bool) -> dict[str, str]:
    api, extra = [], [_EXPORT]
    for n in ("sq_compute", "sq_train"):
        api.append(f"int {n}(float *p, unsigned long n);")
        extra.append(f"int {n}(float *p, unsigned long n) {{ return (int)n; }}")
        if queue:
            api.append(f"int {n}(sycl::queue &q, float *p, unsigned long n);")
            extra.append(
                f"int {n}(sycl::queue &q, float *p, unsigned long n) "
                "{ q.single_task([=]{ p[0] += n; }).wait(); return (int)n; }"
            )
    return {"api": "\n".join(api), "extra": "\n".join(extra)}


def _interop(native: str, obj: str) -> dict[str, str]:
    """A public function returning a native OpenCL handle (``get_native``)."""
    decl = (
        "typedef struct _cl_context *cl_context;\n"
        "typedef struct _cl_command_queue *cl_command_queue;\n"
        f"{native} sy_native(sycl::queue &q);"
    )
    return {
        "api": decl,
        "extra": _EXPORT + f"\n{native} sy_native(queue &q) "
        f"{{ return get_native<backend::opencl>({obj}); }}",
    }


def _usm_default_allocation(kind: int) -> dict[str, str]:
    return {
        "api": "namespace sycl { inline namespace _V1 { namespace usm { enum class alloc : int; }}}\n"
        "float *allocate_samples(sycl::queue &q, sycl::usm::alloc kind = "
        f"static_cast<sycl::usm::alloc>({kind}));",
        "extra": _EXPORT
        + """
float *allocate_samples(queue &q, sycl::usm::alloc kind) {
  return sycl::malloc<float>(1, q, kind);
}
""",
    }


def _multi_ptr_conversion_default(origin: str) -> dict[str, str]:
    return {
        "api": "enum class address_origin { global_storage, local_storage, private_storage };\n"
        "void copy_from_address_space(sycl::queue &, float *, "
        f"address_origin origin = address_origin::{origin});",
        "extra": _EXPORT
        + """
void copy_from_address_space(queue &q, float *p, address_origin origin) {
  q.submit([&](handler &h) {
    local_accessor<float, 1> local(range<1>(1), h);
    h.parallel_for(nd_range<1>(1, 1), [=](nd_item<1>) {
      using access::address_space;
      using access::decorated;
      auto load = [](auto original) {
        multi_ptr<float, address_space::generic_space, decorated::yes> generic;
        generic = original;
        using Specific = multi_ptr<float, decltype(original)::address_space, decorated::no>;
        return *static_cast<Specific>(generic);
      };
      switch (origin) {
      case address_origin::global_storage:
        p[1] = load(address_space_cast<address_space::global_space, decorated::yes>(p));
        break;
      case address_origin::local_storage:
        local[0] = 41;
        p[1] = load(local.get_multi_ptr<decorated::yes>());
        break;
      case address_origin::private_storage:
        float value = 59;
        p[1] = load(address_space_cast<address_space::private_space, decorated::yes>(&value));
        break;
      }
    });
  }).wait_and_throw();
}
""",
    }


def _placeholder_window_default(offset: int) -> dict[str, str]:
    return {
        "api": f"void update_buffer_window(sycl::queue &q, float *out, std::size_t offset = {offset});",
        "extra": _EXPORT
        + """
void update_buffer_window(queue &q, float *out, std::size_t offset) {
  float values[] = {10, 20, 30};
  buffer<float, 1> data(values, range<1>(3));
  using Window = accessor<float, 1, access_mode::read_write,
                          target::device, access::placeholder::true_t>;
  Window window(data, range<1>(1), id<1>(offset));
  q.submit([&](handler &h) {
    h.require(window);
    h.single_task([=] { window[0] += 5; });
  });
  q.submit([&](handler &h) {
    h.require(window);
    h.single_task([=] { window[0] *= 2; });
  });
  host_accessor result(data, read_only);
  for (std::size_t i = 0; i < 3; ++i) out[i] = result[i];
}
""",
    }


def _sub_buffer_default(extent: int) -> dict[str, str]:
    return {
        "api": f"bool update_sub_buffer(sycl::queue &q, float *out, std::size_t extent = {extent});",
        "extra": _EXPORT
        + """
bool update_sub_buffer(queue &q, float *out, std::size_t extent) {
  float values[] = {3, 7, 11, 19};
  buffer<float, 1> parent(values, range<1>(4));
  buffer<float, 1> child(parent, id<1>(0), range<1>(extent));
  auto rejects = [](buffer<float, 1> &source, std::size_t offset) {
    try {
      buffer<float, 1> invalid(source, id<1>(offset), range<1>(1));
    } catch (const exception &e) {
      return e.code() == make_error_code(errc::invalid);
    }
    return false;
  };
  if (parent.is_sub_buffer() || !child.is_sub_buffer() ||
      !rejects(child, 0) || !rejects(parent, 4)) return false;
  q.submit([&](handler &h) {
    accessor view(child, h, read_write);
    h.parallel_for(range<1>(extent), [=](id<1> i) { view[i] += 10; });
  });
  host_accessor result(parent, read_only);
  for (std::size_t i = 0; i < 4; ++i) out[i] = result[i];
  return true;
}
""",
    }


def _buffer_writeback_default(enabled: str) -> dict[str, str]:
    return {
        "api": f"void write_buffer_copy(sycl::queue &q, float *out, bool enabled = {enabled});",
        "extra": _EXPORT
        + """
void write_buffer_copy(queue &q, float *out, bool enabled) {
  float final_data[] = {-1, -1};
  {
    auto data = [&] {
      buffer<float, 1> original(range<1>(2));
      original.set_final_data(final_data);
      original.set_write_back(enabled);
      return buffer<float, 1>(original);
    }();
    q.submit([&](handler &h) {
      accessor values(data, h, write_only);
      h.single_task([=] { values[0] = 23; values[1] = 29; });
    });
  }
  out[0] = final_data[0];
  out[1] = final_data[1];
}
""",
    }


def _queue_profiling_default(enabled: str) -> dict[str, str]:
    return {
        "api": f"sycl::queue make_profile_queue(const sycl::queue &parent, bool enabled = {enabled});",
        "extra": _EXPORT
        + """
queue make_profile_queue(const queue &parent, bool enabled) {
  property_list properties;
  if (enabled) properties = property_list{property::queue::enable_profiling{}};
  return queue(parent.get_context(), parent.get_device(), properties);
}
""",
    }


def _queue_order_default(enabled: str) -> dict[str, str]:
    return {
        "api": f"sycl::queue make_ordered_queue(const sycl::queue &parent, bool enabled = {enabled});",
        "extra": _EXPORT
        + """
queue make_ordered_queue(const queue &parent, bool enabled) {
  property_list properties;
  if (enabled) properties = property_list{property::queue::in_order{}};
  return queue(parent.get_context(), parent.get_device(), properties);
}
""",
    }


def _aspect_selector_fields(deny_cpu: str) -> dict[str, str]:
    return {
        "api": f'extern "C" int select_cpu(const sycl::queue &q, bool deny_cpu = {deny_cpu});',
        "extra": _EXPORT
        + """
int select_cpu(const queue &q, bool deny_cpu) {
  const auto criteria = aspect_selector(std::vector<aspect>{aspect::cpu},
      std::vector<aspect>{deny_cpu ? aspect::cpu : aspect::gpu});
  if ((criteria(q.get_device()) >= 0) == deny_cpu) return -1;
  try {
    return device(criteria).is_cpu() ? 1 : -1;
  } catch (const exception &error) {
    return error.code() == errc::runtime ? 0 : -1;
  }
}
""",
    }


_ASPECT_SELECTOR_CHECK = """
    if (select_cpu(q) != EXPECTED || select_cpu(q, false) != 1 ||
        select_cpu(q, true) != 0) return 2;
"""
_ASPECT_SELECTOR_DEFAULT = SyclEdit(
    "aspect_selector_deny_cpu_default_changed",
    _aspect_selector_fields("false"),
    _aspect_selector_fields("true"),
    "the frozen client can select a CPU while the rebuilt client's default denies it",
    frozenset(),
    verdict_min="COMPATIBLE",
    verdict_max="COMPATIBLE",
    headers=True,
    also=frozenset({"param_default_value_changed"}),
    consumer="runs",
    consumer_check=_ASPECT_SELECTOR_CHECK.replace("EXPECTED", "1"),
    rebuilt_consumer_check=_ASPECT_SELECTOR_CHECK.replace("EXPECTED", "0"),
    image_changes={
        "param_default_value_changed": frozenset({("select_cpu", "", "false", "true")})
    },
)


def _host_task(*, interop: bool) -> dict[str, str]:
    handle = ", sycl::interop_handle" if interop else ""
    signature = (
        "void schedule_host_task(sycl::queue &q, float *p, "
        f"void (*task)(float *{handle}))"
    )
    callback = (
        "[=](interop_handle handle) { task(p, handle); }"
        if interop
        else "[=] { task(p); }"
    )
    return {
        "api": "namespace sycl { inline namespace _V1 { class interop_handle; }}\n"
        + signature
        + ";",
        "extra": _EXPORT
        + "\n"
        + signature
        + f""" {{
  auto predecessor = q.single_task([=] {{ p[0] = 61; }});
  q.submit([&](handler &h) {{
    h.depends_on(predecessor);
    h.host_task({callback});
  }}).wait_and_throw();
}}
""",
    }


def _async_error(*, exception_list: bool) -> dict[str, str]:
    callback = "sycl::exception_list" if exception_list else "const sycl::exception &"
    signature = f"void observe_async_error(void (*report)({callback}))"
    queue = (
        "  queue q(report);"
        if exception_list
        else """  queue q([report](sycl::exception_list errors) {
    for (const auto &error : errors) {
      try { std::rethrow_exception(error); }
      catch (const sycl::exception &e) { report(e); }
    }
  });"""
    )
    return {
        "api": "namespace sycl { inline namespace _V1 { class exception_list; class exception; }}\n"
        + signature
        + ";",
        "extra": _EXPORT
        + "\n"
        + signature
        + " {\n"
        + queue
        + """
  q.submit([](handler &h) {
    h.host_task([] {
      throw sycl::exception(sycl::make_error_code(sycl::errc::runtime), "async contract error");
    });
  }).wait_and_throw();
}
""",
    }


_BASE_EDITS: tuple[SyclEdit, ...] = (
    SyclEdit(
        "aspect_required",
        {},
        {"attrs": "[[sycl::device_has(sycl::aspect::fp64)]]"},
        "the kernel now needs fp64: a device without it refuses the launch",
        frozenset({"sycl_kernel_aspect_required"}),
        consumer="runs",  # the CPU device has fp64
    ),
    SyclEdit(
        "aspect_dropped",
        {"attrs": "[[sycl::device_has(sycl::aspect::fp64)]]"},
        {},
        "the kernel no longer needs fp64: every device that ran it still does",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        consumer="runs",
    ),
    SyclEdit(
        "work_group_size_dropped",
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        _ND,
        "the fixed work-group size is gone: every launch that worked still does",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        consumer="runs",
    ),
    SyclEdit(
        "fp64_by_computation",
        {"body": "p[it] = p[it] * 2.0f;"},
        {"body": "p[it] = (float)(p[it] / 3.0);"},
        "the kernel starts computing in double: the compiler records fp64",
        frozenset({"sycl_kernel_aspect_required"}),
        consumer="runs",
    ),
    SyclEdit(
        "atomic64_by_compare_exchange",
        _atomic_compare_exchange("unsigned int"),
        _atomic_compare_exchange("unsigned long long"),
        "widening the atomic value adds atomic64 to the compare-exchange kernel",
        frozenset({_ASPECT_KIND}),
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="runs",
        consumer_check=_ATOMIC_COMPARE_EXCHANGE_CHECK,
        image_changes={
            _ASPECT_KIND: frozenset({("_ZTS9sy_reduce", "", "none", "atomic64")}),
        },
    ),
    SyclEdit(
        "atomic32_value_signedness_changed",
        _atomic_compare_exchange("unsigned int"),
        _atomic_compare_exchange("int"),
        "changing a 32-bit atomic value to signed preserves its kernel requirements",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="runs",
        consumer_check=_ATOMIC_COMPARE_EXCHANGE_CHECK,
    ),
    SyclEdit(
        "work_group_size_required",
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        "a launch with another work-group size now fails",
        frozenset({"sycl_kernel_launch_size_required"}),
        consumer="runs",  # the library launches with 32
    ),
    SyclEdit(
        "work_group_dimensions_changed",
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        {**_ND_2D, "attrs": "[[sycl::reqd_work_group_size(1, 32)]]"},
        "the same padded sizes now require a two-dimensional launch",
        frozenset({"sycl_kernel_launch_size_required"}),
        consumer="runs",  # the new library issues the matching launch
    ),
    SyclEdit(
        "jit_requirements_changed_with_cpu_aot",
        _launch_requirements(8, 4),
        _launch_requirements(16, 4, fp64=True),
        "the JIT image adds fp64 and changes its required group size while CPU AOT keeps size four",
        frozenset({_LAUNCH_SIZE_KIND, _ASPECT_KIND}),
        flags=_MULTI_CPU_FLAGS,
        requires_opencl_aot=True,
        consumer="runs",  # The CPU runtime picks the unchanged AOT image.
        consumer_check=_LAUNCH_REDUCE_WITH_GROUP.format(size=4),
        image_changes={
            _LAUNCH_SIZE_KIND: frozenset(
                {
                    (
                        "_ZTS9sy_reduce",
                        "spir64",
                        "{'reqd_work_group_size': [8, 1, 1], 'work_group_num_dim': [1]}",
                        "{'reqd_work_group_size': [16, 1, 1], 'work_group_num_dim': [1]}",
                    )
                }
            ),
            _ASPECT_KIND: frozenset({("_ZTS9sy_reduce", "spir64", "none", "fp64")}),
        },
    ),
    SyclEdit(
        "jit_work_group_size_changed",
        _launch_requirements(8, 8),
        _launch_requirements(16, 16),
        "the JIT image rejects an old client that still launches a group of eight",
        frozenset({_LAUNCH_SIZE_KIND}),
        flags=("--offload-new-driver", "-fsycl-targets=spir64"),
        consumer="fails",
        consumer_check=_LAUNCH_REDUCE_WITH_GROUP.format(size=8),
        consumer_error="doesn't match the required work-group size",
    ),
    SyclEdit(
        "sub_group_size_required",
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_sub_group_size(16)]]"},
        "a device without sub-group size 16 refuses the kernel",
        frozenset({"sycl_kernel_launch_size_required"}),
    ),
    SyclEdit(
        "work_group_size_hint_changed",
        _launch_hint("work_group_size_hint(8)"),
        _launch_hint("work_group_size_hint(16)"),
        "the old client can still launch eight work-items per group",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=("-Werror=unknown-attributes", "-Werror=ignored-attributes"),
        consumer="runs",
        consumer_check=_LAUNCH_REDUCE_WITH_GROUP.format(size=8),
    ),
    SyclEdit(
        "vector_type_hint_changed",
        _launch_hint("vec_type_hint(sycl::float4)"),
        _launch_hint("vec_type_hint(sycl::float8)"),
        "the old client keeps the same kernel argument and launch geometry",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=("-Werror=unknown-attributes", "-Werror=ignored-attributes"),
        consumer="runs",
        consumer_check=_LAUNCH_REDUCE_WITH_GROUP.format(size=8),
    ),
    SyclEdit(
        "zero_argument_kernel_removed",
        {
            "reduce": "class sy_reduce;\nvoid reduce(queue &q, float *p) "
            "{ q.single_task<sy_reduce>([]{}).wait(); p[0] += 1; }"
        },
        {"reduce": "void reduce(queue &, float *p) { p[0] += 1; }"},
        "a nameable kernel with no arguments is withdrawn from the kernel inventory",
        frozenset({"sycl_kernel_removed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="fails",
        consumer_check=_FIND_REDUCE,
    ),
    SyclEdit(
        "kernel_scalar_width_changed",
        {"reduce": _captured_argument("int")},
        {"reduce": _captured_argument("long")},
        "the device kernel keeps its name, but an old launch passes four bytes for an eight-byte argument",
        frozenset({_ARGUMENT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="fails",
        consumer_check=_LAUNCH_REDUCE.format(setup="int argument = 9;", value=9),
        consumer_error=_INVALID_ARGUMENT_SIZE,
    ),
    SyclEdit(
        "implicit_functor_kernel_scalar_width_changed",
        _functor_argument("int"),
        _functor_argument("long"),
        "the function object's type still names the kernel as its scalar member grows",
        frozenset({_ARGUMENT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=("-fsycl-targets=spir64",),
        consumer="fails",
        consumer_check=_LAUNCH_REDUCE.format(setup="int argument = 9;", value=9),
        consumer_error=_INVALID_ARGUMENT_SIZE,
        image_changes={
            _ARGUMENT_KIND: frozenset(
                {("_ZTS9sy_reduce", "spir64", "(ptr64[5], i32)", "(ptr64[5], i64)")}
            )
        },
    ),
    SyclEdit(
        "kernel_byval_layout_changed",
        {"reduce": _captured_argument("int", aggregate=True)},
        {"reduce": _captured_argument("long", aggregate=True)},
        "widening the captured record member changes the kernel's by-value argument layout",
        frozenset({_ARGUMENT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="fails",
        consumer_check=_LAUNCH_REDUCE.format(
            setup="struct Payload { int number; int items[2]; }; Payload argument{9, {1, 2}};",
            value=11,
        ),
        consumer_error=_INVALID_ARGUMENT_SIZE,
    ),
    SyclEdit(
        "kernel_body_changed_argument_abi_stable",
        {"reduce": _captured_argument("int")},
        {"reduce": _captured_argument("int", initial=11)},
        "changing the producer's input value does not change the kernel argument ABI",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        consumer="runs",
        consumer_check=_LAUNCH_REDUCE.format(setup="int argument = 9;", value=9),
    ),
    SyclEdit(
        "gpu_aot_kernel_scalar_width_changed",
        {"reduce": _captured_argument("int")},
        {"reduce": _captured_argument("long")},
        "the native kernels keep their names while their explicit scalar arguments widen",
        frozenset({_ARGUMENT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=_GPU_AOT_FLAGS,
        requires_ocloc=True,
        image_changes={
            _ARGUMENT_KIND: frozenset(
                (
                    "_ZTS9sy_reduce",
                    target,
                    "(pointer<global>:8B, byval:4B)",
                    "(pointer<global>:8B, byval:8B)",
                )
                for target in ("spir64_gen@12.60.7", "spir64_gen@20.1.0")
            )
        },
    ),
    SyclEdit(
        "gpu_aot_kernel_body_changed_argument_abi_stable",
        {"reduce": _captured_argument("int")},
        {"reduce": _captured_argument("int", initial=11)},
        "a changed native kernel body keeps the explicit argument ABI",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=_GPU_AOT_FLAGS,
        requires_ocloc=True,
        image_changes={_ARGUMENT_KIND: frozenset()},
    ),
    SyclEdit(
        "kernel_removed",
        {},
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
        "sy_reduce is gone: a kernel_id or kernel_bundle lookup fails",
        frozenset({"sycl_kernel_removed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="runs",  # the host entry point is unchanged
    ),
    SyclEdit(
        "native_opencl_program_for_removed_kernel",
        {"api": _OPENCL_NATIVE_HEADER},
        {
            "api": _OPENCL_NATIVE_HEADER,
            "reduce": "void reduce(queue &q, float *p) { p[0] += 1; }",
        },
        "removing the named kernel prevents the client from recovering and launching "
        "its native OpenCL kernel",
        frozenset({"sycl_kernel_removed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        consumer="fails",
        consumer_check=_NATIVE_BUNDLE_CHECK,
        consumer_error=_NATIVE_BUNDLE_KERNEL_ABSENT,
        image_changes={
            "sycl_kernel_removed": frozenset({("_ZTS9sy_reduce", "", "", "")})
        },
    ),
    SyclEdit(
        "opencl_native_event_fill_default_changed",
        _native_event_default(13),
        _native_event_default(17),
        "both clients wait for the imported OpenCL event and observe the default "
        "compiled into their own call",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_NATIVE_EVENT_CHECK.replace("EXPECTED", "13.0f"),
        rebuilt_consumer_check=_NATIVE_EVENT_CHECK.replace("EXPECTED", "17.0f"),
        image_changes={
            "param_default_value_changed": frozenset(
                {
                    (
                        "_Z23fill_after_native_eventRN4sycl3_V15queueERKNS0_5eventEPfi",
                        "",
                        "13",
                        "17",
                    )
                }
            ),
        },
    ),
    SyclEdit(
        "opencl_native_buffer_multiplier_default_changed",
        _native_buffer_default(2),
        _native_buffer_default(3),
        "the clients can read the retained OpenCL buffer after the SYCL wrapper "
        "releases it and observe the scaling factor compiled into each call",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_NATIVE_BUFFER_CHECK.replace("FACTOR", "2"),
        rebuilt_consumer_check=_NATIVE_BUFFER_CHECK.replace("FACTOR", "3"),
        image_changes={
            "param_default_value_changed": frozenset(
                {
                    (
                        "_Z19scale_native_bufferRN4sycl3_V15queueEP7_cl_memRKNS0_5eventEi",
                        "",
                        "2",
                        "3",
                    )
                }
            ),
        },
    ),
    SyclEdit(
        "linked_opencl_kernel_argument_default_changed",
        _linked_opencl_default(32),
        _linked_opencl_default(64),
        "the frozen and rebuilt clients each launch a kernel linked from two compiled "
        "OpenCL C objects with the scalar width selected by their public default",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=(*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL"),
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_linked_opencl_check("cl_int", "cl_long"),
        rebuilt_consumer_check=_linked_opencl_check("cl_long", "cl_int"),
        image_changes={
            "param_default_value_changed": frozenset(
                {("_Z19link_opencl_programRN4sycl3_V15queueEi", "", "32", "64")}
            ),
        },
    ),
    SyclEdit(
        "spirv_image_compressed",
        {},
        {},
        "the same registered SPIR-V image runs after compression",
        frozenset({"sycl_image_packaging_changed"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=("--offload-new-driver", "-fsycl-targets=spir64"),
        new_flags=(
            "--offload-new-driver",
            "-fsycl-targets=spir64",
            "--offload-compress",
        ),
        consumer="runs",
        consumer_check="if (p[0] != 3.0f) return 3;",
        image_changes={
            "sycl_image_packaging_changed": frozenset(
                {
                    (
                        "sycl::images",
                        "",
                        "spir64 (SPIR-V, spir64)",
                        "spir64 (Zstd+SPIR-V, spir64)",
                    ),
                }
            ),
        },
    ),
    SyclEdit(
        "cpu_aot_image_removed",
        {},
        {},
        "the CPU AOT target is removed while the old client still runs through JIT",
        frozenset({"sycl_image_target_removed"}),
        flags=("--offload-new-driver", f"-fsycl-targets=spir64,{_CPU_AOT_TARGET}"),
        new_flags=("--offload-new-driver", "-fsycl-targets=spir64"),
        requires_opencl_aot=True,
        consumer="runs",
        consumer_check="if (p[0] != 3.0f) return 3;",
        image_changes={
            "sycl_image_target_removed": frozenset({(_CPU_AOT_TARGET, "", "", "")}),
        },
    ),
    SyclEdit(
        "input_bundle_jit_image_removed",
        {},
        {},
        "removing the JIT target makes the named kernel unavailable in the input state",
        frozenset({"sycl_image_target_removed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=("--offload-new-driver", f"-fsycl-targets=spir64,{_CPU_AOT_TARGET}"),
        new_flags=("--offload-new-driver", f"-fsycl-targets={_CPU_AOT_TARGET}"),
        requires_opencl_aot=True,
        consumer="fails",
        consumer_check=_INPUT_BUNDLE_CHECK,
        consumer_error=_INPUT_BUNDLE_ABSENT,
        image_changes={
            "sycl_image_target_removed": frozenset({("spir64", "", "", "")}),
        },
    ),
    SyclEdit(
        "kernel_compatibility_query_after_aspect_change",
        _queryable_kernel(requires_gpu=False),
        _queryable_kernel(requires_gpu=True),
        "the CPU can build and launch a selected input image until its kernel "
        "requires the GPU aspect; the sibling image remains available",
        frozenset({_ASPECT_KIND}),
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="fails",
        consumer_check=_KERNEL_COMPATIBILITY_CHECK,
        consumer_error=_KERNEL_INCOMPATIBLE,
        image_changes={
            _ASPECT_KIND: frozenset({("_ZTS9sy_reduce", "", "none", "gpu")}),
        },
    ),
    SyclEdit(
        "spec_constant_resized",
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("long", 1), "body": _GET},
        "a consumer setting it through the old type writes half of it",
        frozenset({"sycl_spec_constant_size_changed"}),
        consumer="runs",  # this consumer never sets it
    ),
    SyclEdit(
        "spec_constant_default_changed",
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("int", 5), "body": _GET},
        "kernels compute differently for every consumer that never sets it",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="fails",
        consumer_error="specialization default output changed",
        consumer_check="""
    if (p[1] == 5.0f) {
      std::puts("specialization default output changed");
      return 2;
    }
    if (p[1] != 1.0f) return 3;
""",
    ),
    SyclEdit(
        "bundle_default_for_member_unused_by_kernel",
        _bundle_default_member(3),
        _bundle_default_member(5),
        "the public bundle query exposes a default member the kernel does not read",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="fails",
        consumer_error="input bundle exposed the replacement default",
        consumer_check="""
    if (p[0] != 1) return 2;
    int value = reported_default(q);
    if (value == 5) {
      std::puts("input bundle exposed the replacement default");
      return 3;
    }
    if (value != 3) return 4;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_115private_defaultE",
                        "byte offset 4",
                        "0x03000000",
                        "0x05000000",
                    )
                }
            ),
        },
    ),
    SyclEdit(
        "target_specific_spec_constant_default_changed",
        _target_specialization_default(1),
        _target_specialization_default(5),
        "only the SPIR-V image uses a different default value",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=_MULTI_CPU_FLAGS,
        requires_opencl_aot=True,
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {("_ZL5sy_sc", "spir64", "0x01000000", "0x05000000")}
            ),
        },
    ),
    SyclEdit(
        "same_target_local_spec_constant_default_changed",
        _local_specialization_default(1),
        _local_specialization_default(5),
        "two translation units use the same local spelling, and only one kernel's default changes",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="fails",
        consumer_error="only the first kernel's local default changed",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 7.0f) return 2;
    if (p[0] == 5.0f) {
      std::puts("only the first kernel's local default changed");
      return 3;
    }
    if (p[0] != 1.0f) return 4;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64",
                        "0x01000000",
                        "0x05000000",
                    )
                }
            ),
        },
        extra_sources={"sibling.cpp": _LOCAL_DEFAULT_SIBLING},
    ),
    SyclEdit(
        "spec_constant_removed",
        _BUNDLE_CONSTANT_USED,
        _BUNDLE_CONSTANT_UNUSED,
        "the old input bundle no longer contains the specialization constant",
        frozenset({_SPEC_REMOVED_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="fails",
        consumer_check=_BUNDLE_CONSTANT_CHECK,
        consumer_error=_BUNDLE_CONSTANT_ABSENT,
        image_changes={_SPEC_REMOVED_KIND: frozenset({("_Z5sy_sc", "", "", "")})},
    ),
    SyclEdit(
        "kernel_spec_constant_removed",
        {**_BUNDLE_CONSTANT_USED, "reduce": _BUNDLE_CONSTANT_OTHER_KERNEL},
        {**_BUNDLE_CONSTANT_UNUSED, "reduce": _BUNDLE_CONSTANT_OTHER_KERNEL},
        "a bundle for one named kernel loses a constant retained by another image",
        frozenset({_SPEC_REMOVED_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        flags=_PER_KERNEL_SPIR64_FLAGS,
        consumer="fails",
        consumer_check=_BUNDLE_CONSTANT_CHECK,
        consumer_error=_BUNDLE_CONSTANT_ABSENT,
        image_changes={
            _SPEC_REMOVED_KIND: frozenset(
                {("_Z5sy_sc", "_ZTS7sy_kern on spir64", "", "")}
            ),
        },
    ),
    SyclEdit(
        "device_global_resized",
        {"globals": _DG.format("int"), "body": "p[it] = sy_dg;"},
        {"globals": _DG.format("long"), "body": "p[it] = sy_dg;"},
        "host copies made with the old type move half of it",
        frozenset({"sycl_device_global_size_changed"}),
    ),
    SyclEdit(
        "device_export_removed",
        {},
        {"extra": ""},
        "sy_scal is no longer exported: a consumer image calling it fails to "
        "link when the runtime builds its program",
        frozenset({"sycl_device_export_removed"}),
        flags=(DEPS,),
        consumer="fails",
    ),
    SyclEdit(
        "device_export_signature_changed",
        {},
        {"extra": "SYCL_EXTERNAL float sy_scal(double x) { return x + 1; }"},
        "sy_scal(float) becomes sy_scal(double): the image exports another "
        "mangled name, so a consumer image importing the old one fails to link",
        frozenset({"sycl_device_export_removed"}),
        flags=(DEPS,),
        consumer="fails",
    ),
    SyclEdit(
        "interop_native_type_changed",
        _interop("cl_context", "q.get_context()"),
        _interop("cl_command_queue", "q"),
        "the library hands out get_native<opencl> of the queue instead of its "
        "context: a consumer using the handle as a cl_context misuses it",
        frozenset(),
        headers=True,
        also=frozenset({"func_return_changed"}),
    ),
    SyclEdit(
        "usm_default_allocation_kind_changed",
        _usm_default_allocation(2),  # shared
        _usm_default_allocation(0),  # host
        "old binaries retain the original USM allocation kind baked in at the call site",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_USM_ALLOCATION_CHECK.replace("EXPECTED_KIND", "shared"),
        rebuilt_consumer_check=_USM_ALLOCATION_CHECK.replace("EXPECTED_KIND", "host"),
    ),
    SyclEdit(
        "usm_device_allocation_default_changed",
        _usm_default_allocation(1),  # device
        _usm_default_allocation(2),  # shared
        "frozen callers retain device USM and rebuilt callers request shared USM; "
        "each copy chain can use two queues in the allocation context",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_USM_CONTEXT_CHECK.replace("EXPECTED_KIND", "device"),
        rebuilt_consumer_check=_USM_CONTEXT_CHECK.replace("EXPECTED_KIND", "shared"),
    ),
    SyclEdit(
        "multi_ptr_conversion_default_space_changed",
        _multi_ptr_conversion_default("global_storage"),
        _multi_ptr_conversion_default("local_storage"),
        "the frozen client keeps the global default and rebuilt callers read "
        "from local storage; all three explicit conversions preserve their values",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_MULTI_PTR_CONVERSION_CHECK.replace("EXPECTED_SAMPLE", "p[0]"),
        rebuilt_consumer_check=_MULTI_PTR_CONVERSION_CHECK.replace(
            "EXPECTED_SAMPLE", "41"
        ),
    ),
    SyclEdit(
        "placeholder_buffer_window_default_offset_changed",
        _placeholder_window_default(0),
        _placeholder_window_default(1),
        "frozen and rebuilt callers update different buffer windows; each window "
        "orders the two commands through its explicitly bound accessor",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_PLACEHOLDER_WINDOW_CHECK.replace("FIRST", "30").replace(
            "SECOND", "20"
        ),
        rebuilt_consumer_check=_PLACEHOLDER_WINDOW_CHECK.replace("FIRST", "10").replace(
            "SECOND", "50"
        ),
    ),
    SyclEdit(
        "sub_buffer_default_extent_changed",
        _sub_buffer_default(1),
        _sub_buffer_default(2),
        "a sub-buffer writes through to its parent with the extent requested by "
        "the caller; nested and out-of-bounds views raise errc::invalid",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_SUB_BUFFER_CHECK.replace("EXPECTED_SECOND", "7"),
        rebuilt_consumer_check=_SUB_BUFFER_CHECK.replace("EXPECTED_SECOND", "17"),
    ),
    SyclEdit(
        "buffer_final_data_writeback_default_changed",
        _buffer_writeback_default("true"),
        _buffer_writeback_default("false"),
        "frozen clients retain final-data write-back after the last buffer reference "
        "is destroyed, while rebuilt clients suppress it",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_BUFFER_WRITEBACK_CHECK.replace("EXPECTED_FIRST", "23").replace(
            "EXPECTED_SECOND", "29"
        ),
        rebuilt_consumer_check=_BUFFER_WRITEBACK_CHECK.replace(
            "EXPECTED_FIRST", "-1"
        ).replace("EXPECTED_SECOND", "-1"),
    ),
    SyclEdit(
        "queue_profiling_default_changed",
        _queue_profiling_default("true"),
        _queue_profiling_default("false"),
        "the new default disables profiling on queues created by rebuilt callers",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_QUEUE_PROFILING_CHECK.replace("EXPECTED_PROFILING", "true"),
        rebuilt_consumer_check=_QUEUE_PROFILING_CHECK.replace(
            "EXPECTED_PROFILING", "false"
        ),
    ),
    SyclEdit(
        "queue_in_order_default_changed",
        _queue_order_default("true"),
        _queue_order_default("false"),
        "frozen callers retain in-order queues; rebuilt callers need an explicit "
        "event dependency to guarantee the same ordering",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        headers=True,
        also=frozenset({"param_default_value_changed"}),
        consumer="runs",
        consumer_check=_QUEUE_ORDER_CHECK.replace("EXPECTED_ORDER", "true"),
        rebuilt_consumer_check=_QUEUE_ORDER_CHECK.replace("EXPECTED_ORDER", "false"),
    ),
    _ASPECT_SELECTOR_DEFAULT,
    replace(
        _ASPECT_SELECTOR_DEFAULT,
        name="aspect_selector_equivalent_default",
        new=_aspect_selector_fields("(false)"),
        why="parenthesizing the default preserves the device selection",
        verdict_min="NO_CHANGE",
        verdict_max="NO_CHANGE",
        also=frozenset(),
        rebuilt_consumer_check=_ASPECT_SELECTOR_DEFAULT.consumer_check,
        image_changes={"param_default_value_changed": frozenset()},
    ),
    SyclEdit(
        "local_accessor_capture_rank_changed",
        _local_accessor_capture(1),
        _local_accessor_capture(2),
        "the same number of local elements still uses the same kernel argument ABI",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=("-fsycl-targets=spir64",),
        consumer="runs",
        consumer_check=_LAUNCH_REDUCE_WITH_LOCAL_ACCESSOR,
        image_changes={_ARGUMENT_KIND: frozenset()},
    ),
    SyclEdit(
        "local_accessor_capture_became_global_usm",
        _local_accessor_capture(1),
        {"reduce": _GLOBAL_SCRATCH_REDUCE},
        "the kernel now expects a global USM pointer where the client sets a local allocation",
        frozenset({_ARGUMENT_KIND}),
        flags=("-fsycl-targets=spir64",),
        consumer="fails",
        consumer_check=_LAUNCH_REDUCE_WITH_LOCAL_ACCESSOR,
        consumer_error="INVALID_KERNEL_ARGUMENT",
        image_changes={
            _ARGUMENT_KIND: frozenset(
                {
                    (
                        "_ZTS9sy_reduce",
                        "spir64",
                        "(ptr64[5], ptr64[4], unread, unread, unread)",
                        "(ptr64[5], ptr64[5])",
                    )
                }
            ),
        },
    ),
    SyclEdit(
        "host_task_interop_callback_removed",
        _host_task(interop=True),
        _host_task(interop=False),
        "the public host-task callback loses the interop handle it previously "
        "used to query its native queue",
        frozenset(),
        headers=True,
        also=frozenset({"func_params_changed"}),
        consumer="fails",
        consumer_error="undefined symbol: _Z18schedule_host_task",
        consumer_check="""
    schedule_host_task(q, p, [](float *v, sycl::interop_handle handle) {
      if (handle.get_backend() == sycl::backend::opencl &&
          handle.get_native_queue<sycl::backend::opencl>() != nullptr &&
          v[0] == 61) v[0] = 62;
    });
    if (p[0] != 62) return 2;
""",
    ),
    SyclEdit(
        "async_handler_exception_list_replaced",
        _async_error(exception_list=True),
        _async_error(exception_list=False),
        "the old callback consumes an exception list at event synchronization",
        frozenset(),
        headers=True,
        also=frozenset({"func_params_changed"}),
        consumer="fails",
        consumer_error="undefined symbol: _Z19observe_async_error",
        consumer_check="""
    static std::atomic_bool saw{false};
    observe_async_error([](sycl::exception_list errors) {
      for (const auto &error : errors) {
        try { std::rethrow_exception(error); }
        catch (const sycl::exception &e) {
          saw = e.code() == sycl::make_error_code(sycl::errc::runtime)
                && std::string_view(e.what()).find("async contract error") != std::string_view::npos;
        }
      }
    });
    if (!saw.load()) return 2;
""",
    ),
    SyclEdit(
        "queue_overloads_withdrawn",
        _overloads(True),
        _overloads(False),
        "every sycl::queue& overload is gone while the host ones stay",
        frozenset({"sycl_overload_set_removed"}),
        headers=True,
    ),
    SyclEdit(
        "unnamed_lambda_host_signature",
        {
            "reduce": "void reduce(queue &q, float *p) { q.single_task([=]{ p[0] += 1; }).wait(); }"
        },
        {
            "reduce_decl": "void reduce(sycl::queue &q, double *p);",
            "reduce": "void reduce(queue &q, double *p) { q.single_task([=]{ p[0] += 1; }).wait(); }",
        },
        "the host signature changes; the unnamed-lambda kernel inside is "
        "renamed with it, which no consumer can name",
        frozenset(),
        headers=True,
        also=frozenset({"func_params_changed"}),
        consumer="fails",  # its reduce(queue&, float*) is gone
    ),
    SyclEdit(
        "local_kernel_name_removed",
        {
            "reduce": "void reduce(queue &q, float *p) "
            "{ q.single_task<class sy_local>([=]{ p[0] += 1; }).wait(); }"
        },
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
        "a kernel named by a class declared inside a function is a local "
        "type: no consumer can name it, so its removal is no finding",
        frozenset(),
        verdict_min="COMPATIBLE",
        consumer="runs",
    ),
    SyclEdit(
        "static_device_code_export_removed",
        {},
        {"extra": ""},
        "without dynamic device linking no image exports or imports device "
        "code, so no device-export finding is decided",
        frozenset(),
        verdict_min="COMPATIBLE",
        consumer="runs",
    ),
    SyclEdit(
        "unchanged_rebuild",
        {},
        {},
        "the same source rebuilt",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        consumer="runs",
    ),
)
_CPU_AOT_WIDTHS = {
    "kernel_scalar_width_changed": (4, 8),
    "kernel_byval_layout_changed": (12, 16),
    "kernel_body_changed_argument_abi_stable": None,
}


def _cpu_aot_edit(edit: SyclEdit, widths: tuple[int, int] | None) -> SyclEdit:
    changes = frozenset()
    if widths is not None:
        old, new = widths
        changes = frozenset(
            {
                (
                    "_ZTS9sy_reduce",
                    _CPU_AOT_TARGET,
                    f"(pointer<global>:8B, byval:{old}B)",
                    f"(pointer<global>:8B, byval:{new}B)",
                )
            }
        )
    return replace(
        edit,
        name=f"cpu_aot_{edit.name}",
        flags=(f"-fsycl-targets={_CPU_AOT_TARGET}",),
        requires_opencl_aot=True,
        image_changes={_ARGUMENT_KIND: changes},
    )


def _composite_specialization_edit(*, padded: bool, debug: bool = False) -> SyclEdit:
    layout = "padded_composite" if padded else "composite"
    suffix = "_with_debug_info" if debug else ""
    default_bytes = "0x00000000{}00000003000000" if padded else "0x{}00000003000000"
    flags: tuple[str, ...] = ("-fsycl-targets=spir64", "-fsycl-device-code-split=off")
    if debug:
        flags += ("-g",)
    return SyclEdit(
        f"same_image_local_{layout}_spec_constant_default_changed{suffix}",
        _local_composite_default(1, padded=padded),
        _local_composite_default(5, padded=padded),
        "one of two kernels using same-named local aggregates observes a changed default",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=flags,
        consumer="fails",
        consumer_error="only the first kernel's composite default changed",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 7.0f) return 2;
    if (p[0] == 8.0f) {
      std::puts("only the first kernel's composite default changed");
      return 3;
    }
    if (p[0] != 4.0f) return 4;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64",
                        default_bytes.format("01"),
                        default_bytes.format("05"),
                    )
                }
            ),
        },
        extra_sources={
            "sibling.cpp": _LOCAL_COMPOSITE_SIBLING.replace(
                "DECLARATION", _local_composite_declaration(4, padded=padded)
            ),
        },
    )


def _resized_composite_specialization_edit() -> SyclEdit:
    edit = _composite_specialization_edit(padded=False)
    # The sibling retains Sample. Give the modified layout a distinct C++ type.
    wide = "struct WideSample { long value; int extra; int total() const { return value + extra; } };"
    kind = "sycl_spec_constant_size_changed"
    return replace(
        edit,
        name="same_image_local_composite_spec_constant_resized",
        new={
            **edit.new,
            "globals": wide
            + "\n"
            + edit.new["globals"].replace("Sample", "WideSample"),
        },
        why="only the first of two same-named local specialization constants changes size",
        expected=frozenset({kind}),
        verdict_min="BREAKING",
        verdict_max=None,
        image_changes={
            kind: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64",
                        "8",
                        "16",
                    )
                }
            )
        },
    )


_VECTOR_SPECIALIZATION = """using Sample = int __attribute__((ext_vector_type(2)));
namespace {{ constexpr sycl::specialization_id<Sample> local_default{{Sample{{{}, {}}}}}; }}
"""


_SYCL_VECTOR_SPECIALIZATION = _VECTOR_SPECIALIZATION.replace(
    "int __attribute__((ext_vector_type(2)))", "sycl::vec<int, 2>"
)


def _vector_specialization_fields(
    first: int, second: int, *, lane: str | None = None, sycl_vec: bool = False
) -> dict[str, str]:
    declaration = _SYCL_VECTOR_SPECIALIZATION if sycl_vec else _VECTOR_SPECIALIZATION
    index = lane if lane is not None else ("0" if sycl_vec else "1")
    return {
        "api": "void sibling_default(sycl::queue &, float *);",
        "globals": declaration.format(first, second),
        "reduce": """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    p[0] = h.get_specialization_constant<local_default>()[LANE];
  }).wait_and_throw();
}
""".replace("LANE", index),
    }


def _vector_specialization_sibling(
    declaration: str, lane: str, defaults: tuple[int, ...] = (4, 7)
) -> str:
    return (
        '#include <sycl/sycl.hpp>\n#include "api.h"\n'
        + declaration.format(*defaults)
        + """class sibling_default_kernel;
void sibling_default(sycl::queue &q, float *p) {
  q.single_task<sibling_default_kernel>([=](sycl::kernel_handler h) {
    p[1] = h.get_specialization_constant<local_default>()[LANE];
  }).wait_and_throw();
}
""".replace("LANE", lane)
    )


def _conditional_vector_specialization_fields(
    first: int, second: int
) -> dict[str, str]:
    return {
        **_vector_specialization_fields(first, second, sycl_vec=True),
        "reduce": """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    const auto sample = h.get_specialization_constant<local_default>();
    if (p[2] > 0.0f) {
      p[0] = sample[0];
      p[3] *= sample[0];
    } else {
      p[0] = -1.0f;
      p[4] += 1.0f;
    }
  }).wait_and_throw();
}
""",
    }


def _branch_join_specialization_fields(
    left: tuple[int, int], right: tuple[int, int], *, native_vector: bool = False
) -> dict[str, str]:
    declaration = (
        "using Sample = int __attribute__((ext_vector_type(2)));"
        if native_vector
        else "struct Sample { int first; int second; };"
    )
    projection = "sample[0]" if native_vector else "sample.first"
    return {
        "api": "void sibling_default(sycl::queue &, float *);",
        "globals": f"""{declaration}
namespace {{
constexpr sycl::specialization_id<Sample> left_default{{Sample{{{left[0]}, {left[1]}}}}};
constexpr sycl::specialization_id<Sample> right_default{{Sample{{{right[0]}, {right[1]}}}}};
}}
""",
        "reduce": """class sy_reduce;
void reduce(queue &q, float *p) {
  q.single_task<sy_reduce>([=](kernel_handler h) {
    Sample sample;
    if (p[2] > 0.0f) {
      sample = h.get_specialization_constant<left_default>();
      p[3] += 1.0f;
    } else {
      sample = h.get_specialization_constant<right_default>();
      p[4] += 1.0f;
    }
    p[0] = SELECTED_MEMBER;
  }).wait_and_throw();
}
""".replace("SELECTED_MEMBER", projection),
    }


def _branch_join_specialization_sibling(*, native_vector: bool = False) -> str:
    globals_source = _branch_join_specialization_fields(
        (17, 23), (19, 29), native_vector=native_vector
    )["globals"]
    first = "left[0] + right[0]" if native_vector else "left.first + right.first"
    return (
        '#include <sycl/sycl.hpp>\n#include "api.h"\n'
        + globals_source
        + """class same_name_branch_sibling;
void sibling_default(sycl::queue &q, float *p) {
  q.single_task<same_name_branch_sibling>([=](sycl::kernel_handler h) {
    const auto left = h.get_specialization_constant<left_default>();
    const auto right = h.get_specialization_constant<right_default>();
    p[1] = SIBLING_VALUE;
  }).wait_and_throw();
}
""".replace("SIBLING_VALUE", first)
    )


def _branch_join_specialization_edits() -> tuple[SyclEdit, ...]:
    selected = SyclEdit(
        "same_image_branch_join_selected_spec_defaults_changed",
        _branch_join_specialization_fields((1, 3), (7, 11)),
        _branch_join_specialization_fields((5, 3), (9, 11)),
        "the joined read observes the new first member from either branch",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=("-fsycl-targets=spir64", "-fsycl-device-code-split=off"),
        consumer="fails",
        consumer_error="both selected specialization defaults changed",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 36.0f) return 6;
    p[2] = 0.0f;
    p[4] = 12.0f;
    reduce(q, p);
    const float right = p[0];
    if (p[4] != 13.0f) return 2;
    p[2] = 1.0f;
    p[3] = 12.0f;
    reduce(q, p);
    if (p[3] != 13.0f) return 3;
    if (p[0] == 5.0f && right == 9.0f) {
      std::puts("both selected specialization defaults changed");
      return 4;
    }
    if (p[0] != 1.0f || right != 7.0f) return 5;
""",
        extra_sources={"sibling.cpp": _branch_join_specialization_sibling()},
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_112left_defaultE",
                        "_ZTS9sy_reduce on spir64 at byte offset 0",
                        "0x01000000",
                        "0x05000000",
                    ),
                    (
                        "_ZN12_GLOBAL__N_113right_defaultE",
                        "_ZTS9sy_reduce on spir64 at byte offset 0",
                        "0x07000000",
                        "0x09000000",
                    ),
                }
            )
        },
    )
    unused = replace(
        selected,
        name="same_image_branch_join_unused_spec_defaults_changed",
        new=_branch_join_specialization_fields((1, 5), (7, 13)),
        why="neither branch contributes the changed second member to the read",
        expected=frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        consumer="runs",
        consumer_error="",
        image_changes={_SPEC_DEFAULT_KIND: frozenset()},
    )
    merged = replace(
        selected,
        name="same_image_phi_selected_spec_defaults_changed",
        old=_branch_join_specialization_fields((1, 3), (7, 11), native_vector=True),
        new=_branch_join_specialization_fields((5, 3), (9, 11), native_vector=True),
        why="the native vector merge preserves both candidates for the selected lane",
        extra_sources={
            "sibling.cpp": _branch_join_specialization_sibling(native_vector=True)
        },
    )
    unused_merged = replace(
        unused,
        name="same_image_phi_unused_spec_defaults_changed",
        old=merged.old,
        new=_branch_join_specialization_fields((1, 5), (7, 13), native_vector=True),
        why="changing the unread lane of either merged vector preserves both results",
        extra_sources=merged.extra_sources,
    )
    return selected, unused, merged, unused_merged


def _vector_specialization_edits() -> tuple[SyclEdit, ...]:
    sibling = _vector_specialization_sibling(_VECTOR_SPECIALIZATION, "0")
    selected = SyclEdit(
        "same_image_selected_spec_constant_member_default_changed",
        _vector_specialization_fields(1, 3),
        _vector_specialization_fields(1, 5),
        "the named kernel returns the new default of the vector lane it reads",
        frozenset({_SPEC_DEFAULT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=("-fsycl-targets=spir64", "-fsycl-device-code-split=off"),
        consumer="fails",
        consumer_error="selected specialization lane changed result",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 4.0f) return 2;
    if (p[0] == 5.0f) {
      std::puts("selected specialization lane changed result");
      return 3;
    }
    if (p[0] != 3.0f) return 4;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64 at byte offset 4",
                        "0x03000000",
                        "0x05000000",
                    ),
                }
            )
        },
        extra_sources={"sibling.cpp": sibling},
    )
    unused = replace(
        selected,
        name="same_image_unused_spec_constant_member_default_changed",
        new=_vector_specialization_fields(5, 3),
        why="each kernel returns the same value from the lane it selects",
        expected=frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        consumer="runs",
        consumer_error="",
        image_changes={_SPEC_DEFAULT_KIND: frozenset()},
    )
    mask_index = "static_cast<int>(p[2]) & 1"
    dynamic = replace(
        selected,
        name="same_image_runtime_indexed_spec_constant_default_changed",
        old=_vector_specialization_fields(1, 3, lane=mask_index),
        new=_vector_specialization_fields(1, 5, lane=mask_index),
        why="the old client chooses both lanes at runtime and observes the changed default",
        consumer_error="runtime-selected specialization lane changed result",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 4.0f) return 2;
    p[2] = 0.0f;
    reduce(q, p);
    if (p[0] != 1.0f) return 3;
    p[2] = 1.0f;
    reduce(q, p);
    if (p[0] == 5.0f) {
      std::puts("runtime-selected specialization lane changed result");
      return 4;
    }
    if (p[0] != 3.0f) return 5;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64",
                        "0x0100000003000000",
                        "0x0100000005000000",
                    ),
                }
            )
        },
    )
    four_lane_declaration = _VECTOR_SPECIALIZATION.replace(
        "ext_vector_type(2)", "ext_vector_type(4)"
    ).replace("{}, {}", "{}, {}, {}, {}")

    def four_lane_fields(
        second: int, third: int, fourth: int = 11, *, lane: str = mask_index
    ) -> dict[str, str]:
        return {
            **_vector_specialization_fields(1, second, lane=lane),
            "globals": four_lane_declaration.format(1, second, third, fourth),
        }

    masked = replace(
        dynamic,
        name="same_image_masked_spec_constant_member_default_changed",
        old=four_lane_fields(3, 7),
        new=four_lane_fields(5, 7),
        why="the runtime index mask allows the client to observe the changed lane",
        image_changes=selected.image_changes,
        extra_sources={
            "sibling.cpp": _vector_specialization_sibling(
                four_lane_declaration, "0", (4, 7, 9, 12)
            ),
        },
    )
    masked_unused = replace(
        masked,
        name="same_image_masked_out_spec_constant_default_changed",
        new=four_lane_fields(3, 9),
        why="the runtime index mask prevents either kernel from reading the changed lane",
        expected=unused.expected,
        verdict_min=unused.verdict_min,
        verdict_max=unused.verdict_max,
        consumer=unused.consumer,
        consumer_error=unused.consumer_error,
        image_changes=unused.image_changes,
    )
    remainder_index = "static_cast<unsigned>(p[2]) % 3u"
    remainder_check = """
    sibling_default(q, p);
    if (p[1] != 4.0f) return 2;
    for (unsigned i = 0; i < 6; ++i) {
      p[2] = static_cast<float>(i);
      reduce(q, p);
      const float expected[] = {1.0f, 3.0f, 7.0f};
      if (i % 3 == 2 && p[0] == 9.0f) {
        std::puts("remainder-selected specialization lane changed result");
        return 3;
      }
      if (p[0] != expected[i % 3]) return 4;
    }
"""
    remainder = replace(
        masked,
        name="same_image_remainder_spec_constant_member_default_changed",
        old=four_lane_fields(3, 7, lane=remainder_index),
        new=four_lane_fields(3, 9, lane=remainder_index),
        why="an unsigned remainder by three can select the changed third lane",
        consumer_error="remainder-selected specialization lane changed result",
        consumer_check=remainder_check,
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64 at byte offset 8",
                        "0x07000000",
                        "0x09000000",
                    )
                }
            )
        },
    )
    remainder_unused = replace(
        masked_unused,
        name="same_image_remainder_unreachable_spec_constant_default_changed",
        old=remainder.old,
        new=four_lane_fields(3, 7, 13, lane=remainder_index),
        why="an unsigned remainder by three cannot select the changed fourth lane",
        consumer_check=remainder_check,
    )
    stored = replace(
        selected,
        name="same_image_stored_spec_constant_member_default_changed",
        old=_vector_specialization_fields(1, 3, sycl_vec=True),
        new=_vector_specialization_fields(5, 3, sycl_vec=True),
        why="the kernel reads the changed sycl::vec lane through private storage",
        consumer_error="stored specialization lane changed result",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 7.0f) return 2;
    if (p[0] == 5.0f) {
      std::puts("stored specialization lane changed result");
      return 3;
    }
    if (p[0] != 1.0f) return 4;
""",
        image_changes={
            _SPEC_DEFAULT_KIND: frozenset(
                {
                    (
                        "_ZN12_GLOBAL__N_113local_defaultE",
                        "_ZTS9sy_reduce on spir64 at byte offset 0",
                        "0x01000000",
                        "0x05000000",
                    ),
                }
            )
        },
        extra_sources={
            "sibling.cpp": _vector_specialization_sibling(
                _SYCL_VECTOR_SPECIALIZATION, "1"
            )
        },
    )
    unused_stored = replace(
        stored,
        name="same_image_unused_stored_spec_constant_member_default_changed",
        new=_vector_specialization_fields(1, 5, sycl_vec=True),
        why="changing a stored but unread lane preserves both kernels' results",
        expected=frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        consumer="runs",
        consumer_error="",
        image_changes={_SPEC_DEFAULT_KIND: frozenset()},
    )
    conditional_check = (
        """
    p[2] = 0.0f;
    p[4] = 12.0f;
    reduce(q, p);
    if (p[0] != -1.0f || p[4] != 13.0f) return 5;
    p[2] = 1.0f;
    p[3] = 2.0f;
    reduce(q, p);
"""
        + stored.consumer_check
        + "    if (p[3] != 2.0f) return 6;\n"
    )
    conditional = replace(
        stored,
        name="same_image_conditionally_read_spec_constant_default_changed",
        old=_conditional_vector_specialization_fields(1, 3),
        new=_conditional_vector_specialization_fields(5, 3),
        why="the branch reads the changed lane from the entry block's private store",
        consumer_check=conditional_check,
    )
    unused_conditional = replace(
        unused_stored,
        name="same_image_unused_conditional_spec_constant_default_changed",
        old=conditional.old,
        new=_conditional_vector_specialization_fields(1, 5),
        why="neither branch uses the changed lane of the stored vector",
        consumer_check=conditional_check,
    )
    return (
        selected,
        unused,
        dynamic,
        masked,
        masked_unused,
        remainder,
        remainder_unused,
        stored,
        unused_stored,
        conditional,
        unused_conditional,
    )


def _legacy_image_fields(
    dimension: int, *, increment: int = 0, sampled: bool = True
) -> dict[str, str]:
    extent = "1, 1" if dimension == 2 else "1, 1, 1"
    coordinates = "2(0, 0)" if dimension == 2 else "4(0, 0, 0, 0)"
    sample = (
        """  sampler sample(coordinate_normalization_mode::unnormalized,
                 addressing_mode::clamp_to_edge, filtering_mode::nearest);
"""
        if sampled
        else ""
    )
    capture = ", sample" if sampled else ""
    read = f"float{coordinates}, sample" if sampled else f"int{coordinates}"
    return {
        "reduce": f"""class sy_reduce;
void reduce(queue &q, float *p) {{
  const int4 pixel(11, 22, 33, 44);
  image<{dimension}> input(&pixel, image_channel_order::rgba,
                           image_channel_type::signed_int32, range<{dimension}>({extent}));
{sample}  q.submit([&](handler &h) {{
    auto access = input.get_access<int4, access::mode::read>(h);
    h.single_task<sy_reduce>([p, access{capture}] {{
      p[0] = access.read({read})[0] + {increment};
    }});
  }}).wait_and_throw();
}}
""",
    }


def _legacy_image_argument_edits(*, target: str = "spir64") -> tuple[SyclEdit, ...]:
    if target == _CPU_AOT_TARGET:
        prefix, scope = "cpu_aot_", target
        pointer, image, sampler = "pointer<global>:8B", "image{}d_t:8B", "sampler_t:8B"
    elif target == "intel_gpu_bmg":
        prefix, scope = "bmg_aot_", "spir64_gen@20.1.0"
        pointer, image, sampler = (
            "pointer<global>:8B",
            "image{}d_t[read_only]:8B",
            "sampler_t:8B",
        )
    else:
        prefix, scope = "", target
        pointer, image, sampler = "ptr64[5]", "image{}d_t[read_only]", "sampler_t"
    shape = f"({pointer}, {image}, {sampler})"
    unsampled_shape = f"({pointer}, {image.format(2)})"
    resized = SyclEdit(
        f"{prefix}legacy_sampled_kernel_image_rank_changed",
        _legacy_image_fields(2),
        _legacy_image_fields(3),
        "a named kernel's sampled image argument changes rank and retains its sampler",
        frozenset({_ARGUMENT_KIND}),
        verdict_min="COMPATIBLE_WITH_RISK",
        verdict_max="COMPATIBLE_WITH_RISK",
        flags=(f"-fsycl-targets={target}", "-Wno-deprecated-declarations"),
        requires_opencl_aot=target == _CPU_AOT_TARGET,
        requires_ocloc=target == "intel_gpu_bmg",
        image_changes={
            _ARGUMENT_KIND: frozenset(
                {("_ZTS9sy_reduce", scope, shape.format(2), shape.format(3))}
            ),
        },
    )
    unchanged = replace(
        resized,
        name=f"{prefix}legacy_sampled_kernel_body_changed_argument_abi_stable",
        new=_legacy_image_fields(2, increment=2),
        why="the image rank, access qualifier and sampler stay stable when the kernel body changes",
        expected=frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        image_changes={_ARGUMENT_KIND: frozenset()},
    )
    sampler_removed = replace(
        resized,
        name=f"{prefix}legacy_kernel_sampler_argument_removed",
        new=_legacy_image_fields(2, sampled=False),
        why="a legacy kernel switches to an unsampled read of the same image argument",
        image_changes={
            _ARGUMENT_KIND: frozenset(
                {
                    (
                        "_ZTS9sy_reduce",
                        scope,
                        shape.format(2),
                        unsampled_shape,
                    )
                }
            ),
        },
    )
    return resized, unchanged, sampler_removed


def _same_image_local_specialization_edits() -> tuple[SyclEdit, SyclEdit]:
    separate = next(
        edit
        for edit in _BASE_EDITS
        if edit.name == "same_target_local_spec_constant_default_changed"
    )
    direct = replace(
        separate,
        name="same_image_local_spec_constant_default_changed",
        why="two same-named local constants share one image and only one kernel's default changes",
        flags=("-fsycl-targets=spir64", "-fsycl-device-code-split=off"),
    )
    arithmetic = replace(
        direct,
        name="same_image_spec_constant_arithmetic_default_changed",
        old=_local_specialization_default(1, runtime_sum=True),
        new=_local_specialization_default(5, runtime_sum=True),
        why="the first kernel adds a runtime input to its specialization default",
        consumer_error="arithmetic used the replacement specialization default",
        consumer_check="""
    sibling_default(q, p);
    if (p[1] != 7.0f) return 2;
    p[2] = 10.0f;
    reduce(q, p);
    if (p[0] == 15.0f) {
      std::puts("arithmetic used the replacement specialization default");
      return 3;
    }
    if (p[0] != 11.0f) return 4;
""",
    )
    return direct, arithmetic


EDITS = (
    *_BASE_EDITS,
    *_same_image_local_specialization_edits(),
    _composite_specialization_edit(padded=False),
    _composite_specialization_edit(padded=True),
    _composite_specialization_edit(padded=False, debug=True),
    _resized_composite_specialization_edit(),
    *_vector_specialization_edits(),
    *_branch_join_specialization_edits(),
    *_legacy_image_argument_edits(),
    *_legacy_image_argument_edits(target=_CPU_AOT_TARGET),
    *_legacy_image_argument_edits(target="intel_gpu_bmg"),
    *(
        _cpu_aot_edit(edit, _CPU_AOT_WIDTHS[edit.name])
        for edit in _BASE_EDITS
        if edit.name in _CPU_AOT_WIDTHS
    ),
)
EDIT_BY_NAME = {e.name: e for e in EDITS}


def available(toolchain: SyclToolchain = ICPX) -> str | None:
    """Why this runner cannot build here, or None."""
    return toolchain.available()


def _compile(cmd: list[str], cwd: Path) -> None:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{done.stderr[-3000:]}")


def build(
    directory: Path,
    fields: dict[str, str],
    flags: tuple[str, ...],
    toolchain: SyclToolchain = ICPX,
    *,
    extra_sources: dict[str, str] | None = None,
) -> Path:
    """One side: ``api.h`` and ``libsy.so`` in *directory*."""
    directory.mkdir(parents=True)
    merged = {**BASE, **fields}
    (directory / "api.h").write_text(
        _HEADER.format(
            queue_declaration=_QUEUE_DECLARATIONS[toolchain.family], **merged
        )
    )
    (directory / "lib.cpp").write_text(_LIB.format(**merged))
    sources = extra_sources or {}
    for name, source in sources.items():
        (directory / name).write_text(source)
    _compile(
        toolchain.command(
            "-fPIC", "-shared", *flags, "lib.cpp", *sources, "-o", "libsy.so"
        ),
        directory,
    )
    return directory / "libsy.so"


def _run(
    exe: Path,
    lib: Path,
    toolchain: SyclToolchain = ICPX,
    *,
    expected_error: str | tuple[str, ...] = "",
) -> str:
    """Run *exe* with *lib*'s directory first, then the compiler's SYCL runtime."""
    runtime = toolchain.runtime_libdir()
    paths = [str(lib), str(runtime), os.environ.get("LD_LIBRARY_PATH", "")]
    env = {**os.environ, "LD_LIBRARY_PATH": ":".join(p for p in paths if p)}
    if toolchain.family == "acpp":
        env.setdefault("ACPP_VISIBILITY_MASK", "omp")
    else:
        env.setdefault("ONEAPI_DEVICE_SELECTOR", "opencl:cpu")
    done = subprocess.run(
        [str(exe)], capture_output=True, text=True, env=env, timeout=120, check=False
    )
    if done.returncode == 0 and done.stdout.startswith("ok"):
        return "runs"
    diagnostics = done.stdout + done.stderr
    expected_messages = (
        (expected_error,) if isinstance(expected_error, str) else expected_error
    )
    if expected_error and not any(
        message in diagnostics for message in expected_messages
    ):
        return f"unexpected failure ({done.returncode}): {diagnostics[-500:]}"
    return "fails"


def run_consumer(
    old: Path,
    new: Path,
    flags: tuple[str, ...],
    toolchain: SyclToolchain = ICPX,
    *,
    check: str = "",
    expected_error: str = "",
) -> str:
    """Build the consumer against *old* and run it with *new*: runs/fails.

    The consumer must first run with *old*: otherwise (no usable device, a
    broken build) the answer is ``baseline-fails``, never an edit's failure.
    """
    old, new = old.resolve(), new.resolve()
    exe = _build_consumer(old, flags, toolchain, check)
    if _run(exe, old, toolchain) != "runs":
        return "baseline-fails"
    return _run(exe, new, toolchain, expected_error=expected_error)


def _build_consumer(
    directory: Path, flags: tuple[str, ...], toolchain: SyclToolchain, check: str
) -> Path:
    imports = DEPS in flags
    src = directory / "consumer.cpp"
    src.write_text(
        _CONSUMER.format(
            import_decl=_IMPORT_DECL if imports else "",
            import_call=_IMPORT_CALL if imports else "",
            check=check,
        )
    )
    exe = directory / "consumer"
    _compile(
        toolchain.command(*flags, str(src), f"-L{directory}", "-lsy", "-o", str(exe)),
        directory,
    )
    return exe


@dataclass
class Outcome:
    name: str
    verdict: str
    kinds: list[str]
    consumer: str | None
    problems: list[str]

    @property
    def passed(self) -> bool:
        return not self.problems


def _image_finding_problems(
    edit: SyclEdit,
    root: Path,
    sides: dict[str, AbiSnapshot],
    live: Judgement,
) -> list[str]:
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot

    problems = []
    stored = {}
    for side, snap in sides.items():
        path = root / side / "library.abi.json"
        stored[side] = round_trip_snapshot(snap, path)
    persisted = CHECKER.judge(stored["old"], stored["new"])
    for input_type, judged in (("live", live), ("stored", persisted)):
        for kind, expected in edit.image_changes.items():
            changes = {
                (
                    finding.symbol,
                    finding.field_name or "",
                    finding.old_value or "",
                    finding.new_value or "",
                )
                for finding in judged.findings
                if finding.kind.lower() == kind
            }
            if changes != expected:
                problems.append(
                    f"{input_type} {kind} findings {sorted(changes)} != {sorted(expected)}"
                )
    return problems


def judge(
    edit: SyclEdit,
    root: Path,
    *,
    execute: bool = True,
    toolchain: SyclToolchain = ICPX,
) -> Outcome:
    """Build *edit*, ask the checker, and run the consumer when declared."""
    root = root.resolve()
    from abiforge.checkers.abicheck import CHECKER, snapshot

    sides = {}
    new_flags = edit.flags if edit.new_flags is None else edit.new_flags
    for side, fields, flags in (
        ("old", edit.old, edit.flags),
        ("new", edit.new, new_flags),
    ):
        so = build(
            root / side, fields, flags, toolchain, extra_sources=edit.extra_sources
        )
        headers = [so.parent / "api.h"] if edit.headers else []
        sides[side] = snapshot(
            so,
            headers,
            version=side,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
    result = CHECKER.judge(sides["old"], sides["new"])
    kinds = sorted(k.lower() for k in result.kinds)
    problems = []
    sycl = {k for k in kinds if k.startswith("sycl_")}
    if sycl != edit.expected:
        problems.append(f"SYCL kinds {sorted(sycl)} != {sorted(edit.expected)}")
    if missing := edit.also - set(kinds):
        problems.append(f"missing {sorted(missing)}")
    if edit.image_changes:
        problems.extend(_image_finding_problems(edit, root, sides, result))
    if "exported_object_alignment_reduced" in kinds:
        problems.append("runtime-header placement noise")
    rank = _ORDER.index(result.verdict) if result.verdict in _ORDER else -1
    if rank < _ORDER.index(edit.verdict_min):
        problems.append(f"verdict {result.verdict} below {edit.verdict_min}")
    if edit.verdict_max and rank > _ORDER.index(edit.verdict_max):
        problems.append(f"verdict {result.verdict} above {edit.verdict_max}")
    ran = None
    if execute and edit.consumer is not None:
        ran = run_consumer(
            root / "old",
            root / "new",
            edit.flags,
            toolchain,
            check=edit.consumer_check,
            expected_error=edit.consumer_error,
        )
        if ran != edit.consumer:
            problems.append(f"consumer {ran}, expected {edit.consumer}")
    if execute and edit.rebuilt_consumer_check is not None:
        new = root / "new"
        exe = _build_consumer(new, new_flags, toolchain, edit.rebuilt_consumer_check)
        if _run(exe, new, toolchain) != "runs":
            problems.append("rebuilt consumer did not run with the replacement library")
    record(
        toolchain,
        edit.name,
        expected=edit.expected | edit.also,
        kinds=kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return Outcome(edit.name, result.verdict, kinds, ran, problems)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--select", default="", help="comma-separated edit names")
    parser.add_argument("--no-execute", action="store_true")
    parser.add_argument("--toolchain", default="icpx", help="a DPC++-family toolchain")
    args = parser.parse_args(argv)
    toolchain = next((t for t in selected("dpcpp") if t.name == args.toolchain), None)
    if toolchain is None:
        print(f"{args.toolchain} is not a selected DPC++ toolchain", file=sys.stderr)
        return 64
    if reason := available(toolchain):
        print(reason, file=sys.stderr)
        return 2
    names = [n for n in args.select.split(",") if n] or [e.name for e in EDITS]
    outcomes = []
    for name in names:
        edit = EDIT_BY_NAME[name]
        if reason := edit.unavailable(toolchain):
            record(
                toolchain, name, expected=edit.expected | edit.also, unavailable=reason
            )
            print(f"SKIP {name}: {reason}")
            continue
        outcomes.append(
            judge(
                edit, args.out / name, execute=not args.no_execute, toolchain=toolchain
            )
        )
    if not outcomes:
        return 2
    (args.out / "summary.json").write_text(
        json.dumps([o.__dict__ for o in outcomes], indent=1) + "\n"
    )
    for o in outcomes:
        print(
            f"{'PASS' if o.passed else 'FAIL'} {o.name}: {o.verdict} {'; '.join(o.problems)}"
        )
    return 0 if all(o.passed for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
