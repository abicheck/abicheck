# SPDX-License-Identifier: Apache-2.0
"""Compare public defaults that change a kernel's imported event dependencies."""

from __future__ import annotations

from abiforge.run.sycl_dpcpp import (
    _OPENCL_EVENT_HEADER,
    _PER_KERNEL_SPIR64_FLAGS,
    SyclEdit,
)

_DEFAULT_KIND = "param_default_value_changed"
_FLAGS = (*_PER_KERNEL_SPIR64_FLAGS, "-lOpenCL")


def _fields(default: str) -> dict[str, str]:
    return {
        "api": _OPENCL_EVENT_HEADER
        + f"""extern "C" void fill_after_events(sycl::queue &, const sycl::event &,
                                 const sycl::event &, sycl::event &, float *,
                                 bool both = {default});
""",
        "globals": "#include <vector>",
        "extra": """
class opencl_event_vector_fill;
void fill_after_events(queue &q, const event &first, const event &second,
                       event &done, float *p, bool both) {
    std::vector<event> dependencies{first};
    if (both) dependencies.push_back(second);
    done = q.submit([&](handler &h) {
        h.depends_on(dependencies);
        h.single_task<opencl_event_vector_fill>([=] { *p = 27; });
    });
}
""",
    }


_CLIENT = """
    constexpr auto backend = sycl::backend::opencl;
    auto context = q.get_context();
    auto native_context = sycl::get_native<backend>(context);
    cl_int status = CL_SUCCESS;
    auto first_native = clCreateUserEvent(native_context, &status);
    if (status != CL_SUCCESS) return 2;
    auto second_native = clCreateUserEvent(native_context, &status);
    if (status != CL_SUCCESS) return 3;
    auto first = sycl::make_event<backend>({first_native}, context);
    auto second = sycl::make_event<backend>({second_native}, context);
    p[0] = -1;
    sycl::event done;
    fill_after_events(q, first, second, done, p);
    const auto waiting_on = done.get_wait_list();
    if (clSetUserEventStatus(second_native, CL_COMPLETE) != CL_SUCCESS ||
        clSetUserEventStatus(first_native, CL_COMPLETE) != CL_SUCCESS) return 4;
    done.wait_and_throw();
    if (clReleaseEvent(first_native) != CL_SUCCESS ||
        clReleaseEvent(second_native) != CL_SUCCESS ||
        clReleaseContext(native_context) != CL_SUCCESS) return 5;
    if (std::count(waiting_on.begin(), waiting_on.end(), first) != 1 ||
        std::count(waiting_on.begin(), waiting_on.end(), second) != SECOND_COUNT ||
        p[0] != 27) return 6;
"""

_OLD_CHECK = _CLIENT.replace("SECOND_COUNT", "1")
EDITS = (
    SyclEdit(
        "opencl_event_vector_second_dependency_default_removed",
        _fields("true"),
        _fields("false"),
        "the rebuilt client stops putting the second imported event on the wait list",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        flags=_FLAGS,
        consumer="runs",
        headers=True,
        also=frozenset({_DEFAULT_KIND}),
        consumer_check=_OLD_CHECK,
        rebuilt_consumer_check=_CLIENT.replace("SECOND_COUNT", "0"),
        image_changes={
            _DEFAULT_KIND: frozenset({("fill_after_events", "", "true", "false")}),
        },
    ),
    SyclEdit(
        "opencl_event_vector_second_dependency_default_equivalent",
        _fields("true"),
        _fields("(true)"),
        "equivalent defaults keep both native event dependencies",
        frozenset(),
        verdict_min="NO_CHANGE",
        verdict_max="NO_CHANGE",
        flags=_FLAGS,
        consumer="runs",
        headers=True,
        consumer_check=_OLD_CHECK,
        image_changes={_DEFAULT_KIND: frozenset()},
    ),
)
