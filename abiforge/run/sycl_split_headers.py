# SPDX-License-Identifier: Apache-2.0
"""Compare library releases built with the umbrella and split headers."""

from pathlib import Path

from abiforge.run.sycl_dpcpp import _run
from abiforge.run.sycl_headers import _compile
from abiforge.run.sycl_toolchains import SyclToolchain, record

_EDIT = "split_queue_property_preserves_public_surface"
_API = """using PublicProperty = sycl::property::queue::in_order;
__attribute__((visibility("default"))) bool uses_in_order(const sycl::queue &queue);
"""
_PROVIDER = """#include "api.hpp"
bool uses_in_order(const sycl::queue &queue) {
    return queue.has_property<PublicProperty>();
}
"""
_HEADERS = {
    "old": "#include <sycl/sycl.hpp>\n",
    "new": """#include <sycl/khr/split_headers/property_list.hpp>
#include <sycl/khr/split_headers/queue.hpp>
""",
}
_CLIENT = """#include "api.hpp"
#include <cstdio>
static_assert(sycl::is_property_v<PublicProperty>);
static_assert(sycl::is_property_of_v<PublicProperty, sycl::queue>);
int main() {
    sycl::queue ordered(sycl::property_list{PublicProperty{}});
    sycl::queue other;
    if (!uses_in_order(ordered) || uses_in_order(other)) return 1;
    std::puts("ok");
}
"""


def judge(root: Path, toolchain: SyclToolchain) -> list[str]:
    """Observe the same property through frozen and rebuilt clients."""
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot, snapshot

    live = []
    stored = []
    for side, includes in _HEADERS.items():
        directory = root / side
        directory.mkdir()
        (directory / "api.hpp").write_text(includes + _API)
        provider = directory / "provider.cpp"
        provider.write_text(_PROVIDER)
        library = directory / "libsplit.so"
        built = _compile(
            toolchain,
            "-shared",
            "-fPIC",
            "-fvisibility=hidden",
            str(provider),
            "-o",
            str(library),
        )
        if built.returncode:
            return [f"{side} provider: {built.stderr[-2000:]}"]
        client = directory / "client.cpp"
        client.write_text(_CLIENT)
        built = _compile(
            toolchain,
            str(client),
            "-L",
            str(directory),
            "-lsplit",
            "-o",
            str(directory / "client"),
        )
        if built.returncode:
            return [f"{side} client: {built.stderr[-2000:]}"]
        evidence = snapshot(
            library, [], version=side, is_cxx=True, backend="clang", gcc_options=None
        )
        live.append(evidence)
        stored.append(round_trip_snapshot(evidence, directory / "split.abi.json"))

    problems = []
    for client_side, library_side in (("old", "old"), ("old", "new"), ("new", "new")):
        status = _run(root / client_side / "client", root / library_side, toolchain)
        if status != "runs":
            problems.append(
                f"{client_side} client with {library_side} library: {status}"
            )

    result = CHECKER.judge(*live)
    for label, answer in (("live", result), ("stored", CHECKER.judge(*stored))):
        if answer.verdict != "NO_CHANGE" or answer.kinds:
            problems.append(f"{label}: {answer.verdict} {sorted(answer.kinds)}")
    record(
        toolchain,
        _EDIT,
        expected=(),
        kinds=result.kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems
