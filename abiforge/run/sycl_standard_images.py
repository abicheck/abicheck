# SPDX-License-Identifier: Apache-2.0
"""Check a public API that accepts a SYCL 2020 device image accessor."""

from dataclasses import replace

from abiforge.run.sycl_headers import SyclHeaderEdit

_HEADER = """namespace sycl { inline namespace _V1 {
namespace access { enum class mode : int; }
enum class image_target : unsigned int;
template <class Pixel, int Dimensions, access::mode Mode, image_target Target>
class unsampled_image_accessor;
}}
template <class Pixel, sycl::access::mode Mode, sycl::image_target Target>
inline unsigned public_image_size(
    const sycl::unsampled_image_accessor<Pixel, RANK, Mode, Target> &accessor) {
    return static_cast<unsigned>(accessor.size());
}
"""
_CLIENT = """
unsigned read_dimensions(const sycl::unsampled_image_accessor<
    sycl::int4, 2, sycl::access_mode::read, sycl::image_target::device> &accessor) {
    return public_image_size(accessor);
}
"""

RANK_CHANGED = SyclHeaderEdit(
    "device_unsampled_image_accessor_rank_changed",
    "public_image_size",
    _HEADER.replace("RANK", "2"),
    _HEADER.replace("RANK", "3"),
    _CLIENT,
    ("header_only_function_params_changed",),
    ("sycl::int4, 2,", "sycl::int4, 3,"),
    persist=True,
)

BODY_ONLY = replace(
    RANK_CHANGED,
    name="device_unsampled_image_accessor_body_changed",
    new=RANK_CHANGED.old.replace("accessor.size()", "accessor.size() + 0"),
    expected=("template_body_changed",),
    expected_verdict="COMPATIBLE_WITH_RISK",
    client_edit=None,
)
