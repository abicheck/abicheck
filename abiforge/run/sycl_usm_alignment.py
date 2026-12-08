# SPDX-License-Identifier: Apache-2.0
"""Exercise aligned host, shared, and device USM against frozen clients."""

from __future__ import annotations

from abiforge.run.sycl_dpcpp import _EXPORT, SyclEdit
from abiforge.run.sycl_toolchains import SyclToolchain

_KIND = "param_default_value_changed"
_OLD_ALIGNMENT = 64
_NEW_ALIGNMENT = 256


def _fields(kind: str, alignment: int, *, queue_at_old_default: bool) -> dict[str, str]:
    device_context = (
        "q.get_context()" if kind == "host" else "q.get_device(), q.get_context()"
    )
    # Instantiate both library overloads on each side so changes to the
    # public default can be compared across the same ELF dependency surface.
    condition = "==" if queue_at_old_default else "!="
    return {
        "api": f"""#include <cstdint>
extern "C" int *allocate_aligned(sycl::queue &q, std::size_t alignment = {alignment});
""",
        "extra": _EXPORT
        + f"""
int *allocate_aligned(queue &q, std::size_t alignment) {{
  constexpr std::size_t count = 13;
  auto *allocation = alignment {condition} {_OLD_ALIGNMENT}
      ? sycl::aligned_alloc_{kind}<int>(alignment, count, q)
      : static_cast<int *>(sycl::aligned_alloc_{kind}(
            alignment, count * sizeof(int), {device_context}));
  if (allocation) q.fill(allocation, static_cast<int>(alignment), count).wait_and_throw();
  return allocation;
}}
""",
    }


_CHECK = """
    constexpr std::size_t alignment = EXPECTED_ALIGNMENT;
    constexpr std::size_t count = 13;
    auto *allocation = allocate_aligned(q);
    if (!allocation) return 2;
    const bool aligned = reinterpret_cast<std::uintptr_t>(allocation) % alignment == 0;
    const auto owner = sycl::get_pointer_device(allocation, q.get_context());
    int copied[count] = {};
    q.memcpy(copied, allocation, sizeof(copied)).wait_and_throw();
    sycl::free(allocation, q.get_context());
    if (!aligned || owner != q.get_device()) return 3;
    for (int value : copied) {
      if (value != static_cast<int>(alignment)) return 4;
    }
"""


def _edit(kind: str, *, change_default: bool) -> SyclEdit:
    new_alignment = _NEW_ALIGNMENT if change_default else _OLD_ALIGNMENT
    expected = (
        frozenset({("allocate_aligned", "", str(_OLD_ALIGNMENT), str(new_alignment))})
        if change_default
        else frozenset()
    )
    suffix = "default_changed" if change_default else "overload_changed"
    why = (
        "a rebuilt client uses the new alignment while the frozen client retains its default"
        if change_default
        else "switching allocation overloads preserves the public alignment default"
    )
    verdict = "COMPATIBLE" if change_default else "NO_CHANGE"
    return SyclEdit(
        f"{kind}_usm_alignment_{suffix}",
        _fields(kind, _OLD_ALIGNMENT, queue_at_old_default=True),
        _fields(kind, new_alignment, queue_at_old_default=change_default),
        why,
        frozenset(),
        verdict_min=verdict,
        verdict_max=verdict,
        headers=True,
        also=frozenset({_KIND}) if change_default else frozenset(),
        consumer="runs",
        consumer_check=_CHECK.replace("EXPECTED_ALIGNMENT", str(_OLD_ALIGNMENT)),
        rebuilt_consumer_check=_CHECK.replace("EXPECTED_ALIGNMENT", str(new_alignment)),
        image_changes={_KIND: expected},
    )


_SHARED_DEFAULT = _edit("shared", change_default=True)
EDITS = (
    _edit("device", change_default=True),
    _edit("host", change_default=True),
    _SHARED_DEFAULT,
    _edit("device", change_default=False),
)


def unavailable(edit: SyclEdit, toolchain: SyclToolchain) -> str | None:
    if edit is _SHARED_DEFAULT and toolchain.family == "acpp":
        return "the pinned AdaptiveCpp aligned_alloc_shared ignores the requested alignment"
    return edit.unavailable(toolchain)
