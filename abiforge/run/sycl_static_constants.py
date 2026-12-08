# SPDX-License-Identifier: Apache-2.0
"""Check device odr-use of public static const and constexpr declarations."""

from __future__ import annotations

from pathlib import Path

from abiforge.run.sycl_dpcpp import _compile, _run
from abiforge.run.sycl_source import _build_source_snapshot
from abiforge.run.sycl_toolchains import SyclToolchain, record

_KIND = "CONSTEXPR_VALUE_CHANGED"
_FLAGS = ("--offload-new-driver", "-fsycl-targets=spir64", "-sycl-std=2020")
_HEADER = """#pragma once
extern "C" int campaign_anchor();
#if defined(__SYCL_DEVICE_ONLY__)
static const int public_constant = {constant};
static constexpr int public_constexpr = {constexpr};
#endif
"""
_CLIENT = """#include <cstdio>
#include <sycl/sycl.hpp>
#include "public.hpp"
class StaticOdrUse;
int main() {
    int data[3] = {0, 0, 0};
    {
        sycl::queue queue;
        sycl::buffer<int> buffer(data, sycl::range<1>(3));
        queue.submit([&](sycl::handler& handler) {
            auto output = buffer.get_access<sycl::access::mode::read_write>(handler);
            handler.single_task<StaticOdrUse>([=] {
#if defined(__SYCL_DEVICE_ONLY__)
                const int* constant = &public_constant;
                const int* evaluated = &public_constexpr;
                // Keep the pointer use dependent on a runtime index as in the CTS.
                const auto index = output[0];
                output[1] = constant[index];
                output[2] = evaluated[index];
#else
                output[1] = output[0];
                output[2] = output[0];
#endif
            });
        }).wait_and_throw();
    }
    if (campaign_anchor() != 1 || data[1] != EXPECT_CONST || data[2] != EXPECT_CONSTEXPR)
        return 1;
    std::puts("ok");
}
"""


def judge(root: Path, toolchain: SyclToolchain, *, change_values: bool) -> list[str]:
    """Run frozen and rebuilt clients, then compare the recorded source facts."""
    from abiforge.checkers.abicheck import CHECKER

    root = root.resolve()
    new_values = ("13", "17") if change_values else ("+(7)", "+(11)")
    snapshots = []
    problems = []
    for side, values in (("old", ("7", "11")), ("new", new_values)):
        directory = root / side
        directory.mkdir()
        header = directory / "public.hpp"
        header.write_text(_HEADER.format(constant=values[0], constexpr=values[1]))
        snapshots.append(
            _build_source_snapshot(directory, header, side, toolchain, _FLAGS, _FLAGS)
        )
        (directory / "client.cpp").write_text(_CLIENT)
        _compile(
            toolchain.command(
                *_FLAGS,
                f"-DEXPECT_CONST={values[0]}",
                f"-DEXPECT_CONSTEXPR={values[1]}",
                "client.cpp",
                "-L.",
                "-lprovider",
                "-o",
                "client",
            ),
            directory,
        )
        if (outcome := _run(directory / "client", directory, toolchain)) != "runs":
            problems.append(f"{side} client: {outcome}")
    if (outcome := _run(root / "old" / "client", root / "new", toolchain)) != "runs":
        problems.append(f"frozen client against replacement: {outcome}")

    result = CHECKER.judge(*snapshots)
    findings = {
        (finding.kind, finding.symbol, finding.old_value, finding.new_value)
        for finding in result.findings
    }
    expected = (
        {
            (_KIND, "public_constant [SYCL device spir64]", "7", "13"),
            (_KIND, "public_constexpr [SYCL device spir64]", "11", "17"),
        }
        if change_values
        else set()
    )
    verdict = "API_BREAK" if change_values else "NO_CHANGE"
    if findings != expected or result.verdict != verdict:
        problems.append(f"{result.verdict} with findings {sorted(findings)}")
    record(
        toolchain,
        "device_static_constant_values_changed"
        if change_values
        else "equivalent_device_static_constants",
        expected={kind for kind, *_ in expected},
        kinds=result.kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems
