# SPDX-License-Identifier: Apache-2.0
"""Check a required sub-group width against frozen and rebuilt clients."""

from __future__ import annotations

from typing import TYPE_CHECKING

from abiforge.run.sycl_dpcpp import SyclEdit, _compile, _run

if TYPE_CHECKING:
    from pathlib import Path

    from abiforge.run.sycl_toolchains import SyclToolchain

_FLAGS = ("--offload-new-driver", "-fsycl-targets=spir64")
_UNAVAILABLE = "requires device sub-group widths 8 and 16"
_WIDTH_CHANGED = "kernel used a different required sub-group width"
_KIND = "sycl_kernel_launch_size_required"


def unavailable(toolchain: SyclToolchain, root: Path) -> str | None:
    if reason := toolchain.available():
        return reason
    source = root / "subgroups.cpp"
    source.write_text(
        """#include <algorithm>
#include <cstdio>
#include <sycl/sycl.hpp>
int main() {
    auto widths = sycl::queue{}.get_device().get_info<sycl::info::device::sub_group_sizes>();
    if (std::find(widths.begin(), widths.end(), 8) == widths.end() ||
        std::find(widths.begin(), widths.end(), 16) == widths.end()) {
        std::puts("UNAVAILABLE");
        return 1;
    }
    std::puts("ok");
}
""".replace("UNAVAILABLE", _UNAVAILABLE)
    )
    probe = root / "subgroups"
    _compile(toolchain.command(*_FLAGS, str(source), "-o", str(probe)), root)
    outcome = _run(probe, root, toolchain, expected_error=_UNAVAILABLE)
    if outcome == "fails":
        return _UNAVAILABLE
    if outcome != "runs":
        raise RuntimeError(f"sub-group capability probe: {outcome}")
    return None


def _kernel(width: str) -> dict[str, str]:
    return {
        "extra": "",
        "reduce": f"""class sy_reduce;
void reduce(queue &q, float *p) {{
  q.parallel_for<sy_reduce>(nd_range<1>(32, 32), [=](nd_item<1> item)
        [[sycl::reqd_sub_group_size({width})]] {{
    p[item.get_global_linear_id()] = item.get_sub_group().get_local_range().size();
  }}).wait_and_throw();
}}
""",
    }


def _observed_width(width: int) -> str:
    return f"""
    if (p[0] != {width}) {{
      std::puts("{_WIDTH_CHANGED}");
      return 6;
    }}
"""


EDITS = (
    SyclEdit(
        "required_sub_group_width_changed",
        _kernel("8"),
        _kernel("16"),
        "the frozen consumer observes a changed required sub-group width",
        frozenset({_KIND}),
        flags=_FLAGS,
        headers=True,
        consumer="fails",
        consumer_check=_observed_width(8),
        consumer_error=_WIDTH_CHANGED,
        rebuilt_consumer_check=_observed_width(16),
        image_changes={
            _KIND: frozenset(
                {
                    (
                        "_ZTS9sy_reduce",
                        "",
                        "{'reqd_sub_group_size': [8]}",
                        "{'reqd_sub_group_size': [16]}",
                    )
                }
            ),
        },
    ),
    SyclEdit(
        "required_sub_group_width_equivalent",
        _kernel("8"),
        _kernel("(8)"),
        "the equivalent attribute expression preserves the required width",
        frozenset(),
        verdict_min="NO_CHANGE",
        verdict_max="NO_CHANGE",
        flags=_FLAGS,
        headers=True,
        consumer="runs",
        consumer_check=_observed_width(8),
        image_changes={_KIND: frozenset()},
    ),
)
