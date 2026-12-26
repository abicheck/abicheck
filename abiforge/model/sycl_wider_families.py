# SPDX-License-Identifier: Apache-2.0
"""Further families of the SYCL host-interface space.

``model.sycl_space`` appends them to its own. They hold the standard wrappers
over SYCL types, the callables and error types of the runtime, the migrations
between kinds of memory, and the DPC++ extensions with public types. The
wrappers are those that the headers of oneMKL, oneDAL, oneDPL, dpctl and DPC++
write: ``std::vector`` of devices, kernel ids, aspects and memory orders,
``std::future``, ``std::optional``, ``std::tuple`` and ``std::array``.

A family's first state is the one a library most often publishes. A pair inside
a family is a change that a release makes, so a type appears in each family that
it migrates in.
"""

from __future__ import annotations

_EXT = "sycl::ext::oneapi::experimental::"
_ANNOTATED = f"{_EXT}annotated_"
_MATRIX = f"{_EXT}matrix::"
_DEVICE_GLOBAL_SPACE = (
    "sycl::access::address_space::global_space, sycl::access::decorated::yes"
)


def _function(signature: str) -> str:
    """A function pointer, spelled so that a declarator can follow it."""
    return f"std::add_pointer_t<{signature}>"


def _joint_matrix(
    element: str = "float", use: str = "a", rows: int = 8, layout: str = "row_major"
) -> str:
    return (
        f"{_MATRIX}joint_matrix<sycl::sub_group, {element}, {_MATRIX}use::{use}, "
        f"{rows}, 8, {_MATRIX}layout::{layout}>"
    )


WIDER_FAMILIES: dict[str, tuple[str, ...]] = {
    "memory": (
        "sycl::buffer<float>",
        "float *",
        "const float *",
        "sycl::span<float>",
        "sycl::span<const float>",
        "std::vector<float>",
        "sycl::accessor<float>",
        "sycl::host_accessor<float>",
        f"sycl::multi_ptr<float, {_DEVICE_GLOBAL_SPACE}>",
    ),
    "container": (
        "std::vector<sycl::device>",
        "std::vector<sycl::queue>",
        "std::vector<sycl::event>",
        "std::vector<sycl::kernel_id>",
        "std::vector<sycl::aspect>",
        "std::vector<float *>",
        "std::vector<sycl::buffer<float>>",
        "std::vector<sycl::buffer<float, 1>>",
        "std::vector<float, sycl::usm_allocator<float, sycl::usm::alloc::shared>>",
    ),
    "ownership": (
        "sycl::queue",
        "std::optional<sycl::queue>",
        "std::shared_ptr<sycl::queue>",
        "std::unique_ptr<sycl::queue>",
        "std::reference_wrapper<sycl::queue>",
        "sycl::queue *",
    ),
    "completion": (
        "sycl::event",
        "std::vector<sycl::event>",
        "std::future<sycl::event>",
        "std::optional<sycl::event>",
        "std::pair<sycl::event, sycl::event>",
        "std::tuple<sycl::event, sycl::event>",
        "std::array<sycl::event, 2>",
        "sycl::device_event",
    ),
    "command_group": (
        "std::function<void(sycl::handler &)>",
        _function("void(sycl::handler &)"),
        "std::function<void(sycl::queue &)>",
        "std::function<sycl::event(sycl::queue &)>",
        "sycl::async_handler",
        "std::function<void(sycl::exception_list)>",
    ),
    "selector": (
        "std::function<int(const sycl::device &)>",
        _function("int(const sycl::device &)"),
        "sycl::device",
        "std::vector<sycl::aspect>",
        "sycl::ext::oneapi::filter_selector",
    ),
    "error": (
        "sycl::exception",
        "sycl::errc",
        "std::error_code",
        "std::exception_ptr",
        "sycl::exception_list",
        "std::string",
    ),
    "property": (
        "sycl::property_list",
        "sycl::property::queue::in_order",
        "sycl::property::queue::enable_profiling",
        "sycl::property::buffer::use_host_ptr",
        "sycl::property::buffer::use_mutex",
        "sycl::property::no_init",
        f"{_EXT}empty_properties_t",
    ),
    "reduction_operator": (
        "sycl::plus<float>",
        "std::plus<float>",
        "sycl::plus<>",
        "sycl::plus<void>",
        "sycl::multiplies<float>",
        "sycl::minimum<float>",
        "sycl::maximum<float>",
    ),
    "info": (
        "std::string",
        "std::vector<std::size_t>",
        "std::vector<sycl::memory_order>",
        "std::uint32_t",
        "std::uint64_t",
        "bool",
        "sycl::range<3>",
        "sycl::id<3>",
    ),
    "bindless": tuple(
        _EXT + name
        for name in (
            "image_descriptor",
            "image_mem_handle",
            "image_mem",
            "sampled_image_handle",
            "unsampled_image_handle",
            "bindless_image_sampler",
            "external_mem",
            "external_semaphore",
        )
    ),
    "graph": tuple(
        _EXT + name
        for name in (
            "command_graph<>",
            f"command_graph<{_EXT}graph_state::modifiable>",
            f"command_graph<{_EXT}graph_state::executable>",
            "node",
            "node_type",
            "dynamic_parameter<float *>",
            "dynamic_command_group",
        )
    ),
    "annotated": (
        f"{_ANNOTATED}ptr<int>",
        f"{_ANNOTATED}ptr<int, {_EXT}empty_properties_t>",
        f"{_ANNOTATED}ptr<float>",
        f"{_ANNOTATED}ptr<const int>",
        f"{_ANNOTATED}ref<int>",
        "int *",
    ),
    "work_group_memory": (
        f"{_EXT}work_group_memory<int>",
        f"{_EXT}work_group_memory<int, {_EXT}empty_properties_t>",
        f"{_EXT}work_group_memory<int[]>",
        f"{_EXT}work_group_memory<int[4]>",
        f"{_EXT}work_group_memory<float>",
        f"{_EXT}dynamic_work_group_memory<int[]>",
        "sycl::local_accessor<int>",
    ),
    "matrix": (
        _joint_matrix(),
        _joint_matrix("sycl::half"),
        _joint_matrix(use="b"),
        _joint_matrix(rows=4),
        _joint_matrix(layout="ext_intel_packed"),
        f"{_MATRIX}use",
        f"{_MATRIX}layout",
    ),
}

#: States from which no record derives, besides pointers and SYCL enumerations.
NOT_CLASSES = frozenset(
    {
        "sycl::errc",
        "std::uint32_t",
        "std::uint64_t",
        "bool",
        f"{_EXT}node_type",
        f"{_MATRIX}use",
        f"{_MATRIX}layout",
        *(state for state in WIDER_FAMILIES["command_group"] if "pointer" in state),
        *(state for state in WIDER_FAMILIES["selector"] if "pointer" in state),
    }
)

#: States that no function takes or returns by value.
WIDER_UNCOPYABLE = (f"{_ANNOTATED}ref<",)

_PROPERTIES = "sycl/ext/oneapi/properties.hpp"
_GRAPH = "sycl/ext/oneapi/experimental/graph.hpp"

#: The further headers that the families' spellings need.
WIDER_INCLUDES: dict[str, tuple[str, ...]] = {
    "memory": ("vector",),
    "container": ("vector",),
    "ownership": ("functional", "memory", "optional"),
    "completion": (
        "array",
        "future",
        "optional",
        "tuple",
        "utility",
        "vector",
        "sycl/device_event.hpp",
    ),
    "command_group": ("functional", "type_traits", "sycl/async_handler.hpp"),
    "selector": (
        "functional",
        "type_traits",
        "vector",
        "sycl/ext/oneapi/filter_selector.hpp",
    ),
    "error": ("exception", "string", "system_error", "sycl/exception.hpp"),
    "property": ("sycl/properties/all_properties.hpp", _PROPERTIES),
    "reduction_operator": ("functional", "sycl/functional.hpp"),
    "info": ("cstdint", "string", "vector"),
    "bindless": ("sycl/ext/oneapi/bindless_images.hpp",),
    "graph": (_GRAPH,),
    "annotated": (
        "sycl/ext/oneapi/experimental/annotated_ptr/annotated_ptr.hpp",
        _PROPERTIES,
    ),
    "work_group_memory": (
        "sycl/ext/oneapi/experimental/work_group_memory.hpp",
        _PROPERTIES,
        _GRAPH,
    ),
    "matrix": ("sycl/ext/oneapi/matrix/matrix.hpp",),
}
