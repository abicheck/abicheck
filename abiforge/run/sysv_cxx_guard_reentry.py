# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen client calling a second local static from an initializer."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_reentry import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compile_database
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_unchanged_guard_evidence,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
using Initializer = int (*)(unsigned);
extern "C" int cached(unsigned, Initializer);
"""

_PROVIDER = """\
#include "api.h"

namespace {
volatile bool shared_barrier = SHARED;
thread_local bool inside[2];

template<unsigned Slot> int load(Initializer init) {
    static const int value = init(Slot);
    return value;
}
}

extern "C" int cached(unsigned slot, Initializer init) {
    if (slot > 1) return -1;
    bool& busy = inside[shared_barrier ? 0 : slot];
    if (busy) return -1;
    busy = true;
    try {
        int value = slot == 0 ? load<0>(init) : load<1>(init);
        busy = false;
        RETURN_VALUE
    } catch (...) {
        busy = false;
        return -1;
    }
}
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cxxabi.h>
#include <dlfcn.h>

namespace {
using Guard = __cxxabiv1::__guard;
using Acquire = int (*)(Guard*);
Acquire real_acquire;
Guard* outer_guard;
enum class Phase { idle, owner, nested };
Phase phase;
bool peer;
int root_attempts, leaf_attempts, nested_result, distinct_nested_entries;

int leaf(unsigned slot) {
    ++leaf_attempts;
    return 70 + static_cast<int>(slot);
}

int root(unsigned slot) {
    ++root_attempts;
    phase = Phase::nested;
    nested_result = cached(peer ? 1 - slot : slot, leaf);
    phase = Phase::owner;
    return 100 + static_cast<int>(slot);
}
}

extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto target = real_acquire ? real_acquire
                               : reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!target) std::abort();
    if (phase == Phase::owner) outer_guard = guard;
    if (phase == Phase::nested) {
        // A fixture failure must not invoke the runtime on a recursively owned guard.
        if (!outer_guard || guard == outer_guard) std::abort();
        ++distinct_nested_entries;
    }
    return target(guard);
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    peer = std::strcmp(argv[1], "peer") == 0;
    if (!peer && std::strcmp(argv[1], "same") != 0) return 2;
    const unsigned slot = std::strcmp(argv[2], "1") == 0;
    if (!slot && std::strcmp(argv[2], "0") != 0) return 2;
    real_acquire = reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!real_acquire) return 3;
    phase = Phase::owner;
    const int first = cached(slot, root);
    phase = Phase::idle;
    if (!outer_guard) return 4;
    const int leaf_during = leaf_attempts;
    const int same_after = cached(slot, root);
    const int peer_after = cached(1 - slot, leaf);
    std::printf("%u %d %d %d %d %d %d %d %d %d\n", slot, peer, first, nested_result,
                same_after, peer_after, root_attempts, leaf_during, leaf_attempts,
                distinct_nested_entries);
}
"""

_GUARD_ACQUIRE = "__cxa_guard_acquire"
_GUARD_IMPORTS = {_GUARD_ACQUIRE, "__cxa_guard_abort", "__cxa_guard_release"}


def _provider(
    directory: Path, compiler: str, *, global_barrier: bool, release: bool = False
) -> dict[str, Any]:
    source = _PROVIDER.replace("SHARED", "true" if global_barrier else "false").replace(
        "RETURN_VALUE",
        "return value;" if release else "int volatile copy = value; return copy;",
    )
    artifact = _build(
        directory, Source(_HEADER, source, is_cxx=True), compiler=compiler
    )
    binary = directory / "libpilot.so"
    imports = dynamic_symbols(binary, "--undefined-only")
    exports = dynamic_symbols(binary, "--defined-only")
    if set(exports) != {"cached"} or not _GUARD_IMPORTS <= {
        name.split("@")[0] for name in imports
    }:
        raise ValueError(f"{directory}: unexpected guard symbols {exports}, {imports}")
    _compile_database(
        directory,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "exports": exports, "imports": imports}


def _observe(client: Path, provider: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, provider, profile.route, str(profile.slot))
    if trace != profile.trace:
        raise ValueError(
            f"{provider}/{profile.name}: observed {trace}, expected {profile.trace}"
        )
    return trace


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _provider(old, compiler, global_barrier=False, release=True)
    client = compile_frozen_client(
        old,
        "frozen",
        _CLIENT,
        extra_flags=("-ldl", f"-Wl,--export-dynamic-symbol={_GUARD_ACQUIRE}"),
    )
    client.with_suffix(".cpp").rename(root / "frozen.cpp")
    if _GUARD_ACQUIRE not in dynamic_symbols(client, "--defined-only"):
        raise ValueError(f"{client}: the executable does not export its guard observer")
    digest = sha256(client.read_bytes()).hexdigest()
    baselines = {
        p.name: _observe(client, old, p) for p in PROFILES if not p.global_barrier
    }
    providers = {}
    for policy, global_barrier in (("per-slot", False), ("global", True)):
        directory = root / policy
        elf = _provider(directory, compiler, global_barrier=global_barrier)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(f"{directory}: expected revised code and stable imports")
        providers[policy] = {
            "elf": elf,
            **compare_unchanged_guard_evidence(old, directory),
        }
    for level in ("L0", "L2", "L4+L5"):
        if providers["per-slot"][level] != providers["global"][level]:
            raise ValueError(f"{level}: checker distinguished the reentry policies")
    rows = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        trace = _observe(client, root / profile.policy, profile)
        baseline = baselines[Profile(False, profile.peer, profile.start_one).name]
        rows[profile.name] = {
            "trace": trace,
            "compatible": trace == baseline,
        }
    for profile in PROFILES:
        if (
            profile.name in rows
            and rows[profile.name] != rows[profile.representative.name]
        ):
            raise ValueError(f"{profile.name}: representative lost the measured result")
    if digest != sha256(client.read_bytes()).hexdigest():
        raise ValueError("frozen reentry client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "frozen_sha256": digest,
        "glibc": native_glibc_version(),
        "release": released,
        "release_traces": baselines,
        "trace_columns": [
            "initial_slot",
            "requested_peer",
            "owner_result",
            "nested_result",
            "owner_repeat",
            "peer_after",
            "owner_attempts",
            "peer_attempts_during",
            "peer_attempts_total",
            "distinct_nested_guard_entries",
        ],
        "providers": providers,
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
