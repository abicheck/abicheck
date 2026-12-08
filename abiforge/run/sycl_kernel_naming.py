# SPDX-License-Identifier: Apache-2.0
"""Compare DPC++ modes that permit or require names for kernel lambdas."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.run.sycl_dpcpp import _compile
from abiforge.run.sycl_toolchains import SyclToolchain, record

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_ALLOW = "-fsycl-unnamed-lambda"
_REQUIRE = "-fno-sycl-unnamed-lambda"
_KIND = "ABI_RELEVANT_BUILD_FLAG_CHANGED"
_PROVIDER = """#include <sycl/sycl.hpp>
class PublicKernel;
extern "C" __attribute__((visibility("default"))) void submit_named(sycl::queue &queue) {
    queue.single_task<PublicKernel>([] {});
}
"""
_CLIENT = """#include <sycl/sycl.hpp>
void submit_implicit(sycl::queue &queue) {
    queue.single_task([] {});
}
"""


def _snapshot(
    directory: Path, toolchain: SyclToolchain, flags: tuple[str, ...]
) -> AbiSnapshot:
    from abiforge.checkers.abicheck import snapshot

    directory.mkdir()
    source = directory / "provider.cpp"
    source.write_text(_PROVIDER)
    command = toolchain.command(
        *flags,
        "-fPIC",
        "-fvisibility=hidden",
        "-fvisibility-inlines-hidden",
        "-c",
        source.name,
        "-o",
        "provider.o",
    )
    _compile(command, directory)
    library = directory / "libprovider.so"
    _compile(
        toolchain.command(*flags, "-shared", "provider.o", "-o", library.name),
        directory,
    )
    db = directory / "compile_commands.json"
    db.write_text(
        json.dumps(
            [{"directory": str(directory), "file": source.name, "arguments": command}]
        )
    )
    return snapshot(
        library,
        [],
        version=directory.name,
        is_cxx=True,
        backend="clang",
        gcc_options=None,
        build_info=db,
    )


def judge(root: Path, toolchain: SyclToolchain, *, require_name: bool) -> list[str]:
    """Check compiler acceptance and the exact build finding before and after storage."""
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot

    root = root.resolve()
    client = root / "client.cpp"
    client.write_text(_CLIENT)
    old_flags = ("-sycl-std=2020", _REQUIRE, _ALLOW)
    new_flags = (
        ("-sycl-std=2020", _ALLOW, _REQUIRE)
        if require_name
        else ("-sycl-std=2020", _ALLOW)
    )
    problems = []
    live = []
    for side, flags in (("old", old_flags), ("new", new_flags)):
        live.append(_snapshot(root / side, toolchain, flags))
        result = subprocess.run(
            toolchain.command(*flags, "-fsyntax-only", str(client)),
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if side == "new" and require_name:
            if result.returncode == 0 or "provide a kernel name" not in result.stderr:
                problems.append(
                    f"replacement did not reject the unnamed lambda: {result.stderr}"
                )
        elif result.returncode:
            problems.append(
                f"{side} compiler rejected the unnamed lambda: {result.stderr}"
            )

    stored = [
        round_trip_snapshot(snap, root / side / "provider.abi.json")
        for snap, side in zip(live, ("old", "new"), strict=True)
    ]
    expected = {(f"build-option:{_ALLOW}", _ALLOW, _REQUIRE)} if require_name else set()
    verdict = "COMPATIBLE_WITH_RISK" if require_name else "NO_CHANGE"
    observed = CHECKER.judge(*live)
    for label, result in (("live", observed), ("stored", CHECKER.judge(*stored))):
        findings = {
            (finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
            if finding.kind == _KIND
        }
        if findings != expected or result.verdict != verdict:
            problems.append(
                f"{label}: {result.verdict}, build flag findings {findings}"
            )
    record(
        toolchain,
        f"kernel_lambda_naming_{'restricted' if require_name else 'unchanged'}",
        expected=(_KIND,) if require_name else (),
        kinds=observed.kinds,
        verdict=observed.verdict,
        passed=not problems,
    )
    return problems
