# SPDX-License-Identifier: Apache-2.0
"""Public header witnesses for hierarchical SYCL work-item storage."""

from __future__ import annotations

from pathlib import Path

from abiforge.run.sycl_headers import SyclHeaderEdit, judge_header
from abiforge.run.sycl_toolchains import SyclToolchain

_DPCPP_DECL = """namespace sycl { inline namespace _V1 {
template<class T, int D> class private_memory;
}}
"""
_ACPP_DECL = """namespace hipsycl::sycl {
template<class T, int D> class private_memory;
}
namespace sycl { using hipsycl::sycl::private_memory; }
"""
_HEADER = """template<class Item>
inline void store_work_item(sycl::private_memory<SCALAR, 1>& memory, Item item) {
    memory(item) = static_cast<SCALAR>(item.get_global().get_linear_id()) + 10;
}
"""
_CLIENT = """class PublicHierarchy;
void submit_hierarchy(sycl::queue& queue, sycl::buffer<int, 1>& buffer) {
    queue.submit([&](sycl::handler& handler) {
        auto result = buffer.get_access<sycl::access_mode::write>(handler);
        handler.parallel_for_work_group<PublicHierarchy>(
            sycl::range<1>(2), sycl::range<1>(4), [=](sycl::group<1> group) {
                sycl::private_memory<int, 1> state(group);
                group.parallel_for_work_item([&](sycl::h_item<1> item) {
                    store_work_item(state, item);
                });
                group.parallel_for_work_item([&](sycl::h_item<1> item) {
                    result[item.get_global().get_linear_id()] = state(item);
                });
            });
    });
}
"""


def judge_private_memory_type(root: Path, toolchain: SyclToolchain) -> list[str]:
    """Compile a hierarchical client on both sides of a private-memory type edit."""
    header = (_DPCPP_DECL if toolchain.family == "dpcpp" else _ACPP_DECL) + _HEADER
    return judge_header(
        SyclHeaderEdit(
            "hierarchical_private_memory_element_changed",
            "store_work_item",
            header.replace("SCALAR", "int"),
            header.replace("SCALAR", "long"),
            _CLIENT,
            ("header_only_function_params_changed", "template_param_type_changed"),
            client_edit=(
                "private_memory<int, 1> state",
                "private_memory<long, 1> state",
            ),
            persist=True,
        ),
        root,
        toolchain,
    )
