# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen client with controlled contention on a local-static guard."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from abiforge.model import (
    sysv_cxx_guard_abort_waiter as abort_waiter,
    sysv_cxx_guard_contention as contention,
    sysv_cxx_guard_multiple_waiters as multiple_waiters,
)
from abiforge.model.calibration import Source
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
using Initializer = int (*)();
extern "C" int cached(Initializer);
"""

_PROVIDER = """\
#include "api.h"
#include <atomic>

namespace {
volatile bool bypass_guard = ALTERED_POLICY;
std::atomic<bool> initializing{false};
}

extern "C" int cached(Initializer init) {
    if (bypass_guard && initializing.load(std::memory_order_acquire)) return -1;
    static const int value = [&] {
        initializing.store(true, std::memory_order_release);
        return init();
    }();
    initializing.store(false, std::memory_order_release);
    RETURN_VALUE
}
"""

_ABORT_PROVIDER = """\
#include "api.h"

namespace {
volatile bool seal_failure = ALTERED_POLICY;
}

extern "C" int cached(Initializer init) {
    try {
        static const int value = [&] {
            try {
                return init();
            } catch (...) {
                if (seal_failure) return -1;
                throw;
            }
        }();
        RETURN_VALUE
    } catch (...) {
        return -1;
    }
}
"""

_CLIENT = r"""
#include "api.h"
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cxxabi.h>
#include <dlfcn.h>
#include <mutex>
#include <thread>
#include <utility>

namespace {
using Guard = __cxxabiv1::__guard;
using Acquire = int (*)(Guard*);
using Abort = void (*)(Guard*) noexcept;
Acquire real_acquire;
Abort real_abort;
thread_local unsigned caller;
std::mutex mutex;
std::condition_variable changed;
Guard* first_guard;
bool overlap, init_started, release_init;
int failure_budget, attempts, first_guard_aborts, guard_aborts;
struct InitializationFailure {};
struct Reader {
    bool entered_guard = false;
    bool finished = false;
    bool before_release = false;
    int guard_result = -1;
    int result = 0;
};
Reader readers[2];

int initialize() {
    std::unique_lock lock(mutex);
    const int attempt = ++attempts;
    init_started = true;
    changed.notify_all();
    if (overlap) changed.wait(lock, [] { return release_init; });
    if (attempt <= failure_budget) throw InitializationFailure{};
    return 73;
}
}

// Forward to libstdc++ after recording entry to the provider's actual guard.
extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto target = real_acquire ? real_acquire
                               : reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!target) std::abort();
    if (caller == 1) {
        std::lock_guard lock(mutex);
        if (!first_guard) first_guard = guard;
    }
    if (caller >= 2) {
        auto& reader = readers[caller - 2];
        bool same_guard;
        {
            std::lock_guard lock(mutex);
            same_guard = guard == first_guard;
            if (same_guard) {
                reader.entered_guard = true;
                changed.notify_all();
            }
        }
        int acquired = target(guard);
        if (same_guard) reader.guard_result = acquired;
        return acquired;
    }
    return target(guard);
}

extern "C" void __cxa_guard_abort(Guard* guard) noexcept {
    auto target = real_abort ? real_abort
                             : reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!target) std::abort();
    if (caller != 0) {
        std::lock_guard lock(mutex);
        if (guard == first_guard) {
            ++guard_aborts;
            if (caller == 1) ++first_guard_aborts;
        }
    }
    target(guard);
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const bool throws = std::strcmp(argv[1], "throws") == 0;
    const bool observe_abort = throws || std::strcmp(argv[1], "succeeds") == 0;
    const char* const budgets[] = {"0-failures", "1-failures", "2-failures"};
    int reader_count = 1;
    failure_budget = int(throws);
    for (int budget = 0; budget < 3; ++budget) {
        if (std::strcmp(argv[1], budgets[budget]) == 0) {
            reader_count = 2;
            failure_budget = budget;
        }
    }
    overlap = reader_count == 2 || observe_abort || std::strcmp(argv[1], "overlap") == 0;
    if (!overlap && std::strcmp(argv[1], "serial") != 0) return 2;
    real_acquire = reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    real_abort = reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!real_acquire || !real_abort) return 3;
    release_init = !overlap;

    int first;
    std::thread owner([&] {
        caller = 1;
        first = cached(initialize);
        caller = 0;
    });
    if (overlap) {
        std::unique_lock lock(mutex);
        changed.wait(lock, [] { return init_started; });
    } else {
        owner.join();
    }
    std::thread waiters[2];
    for (int i = 0; i < reader_count; ++i) {
        waiters[i] = std::thread([i] {
            auto& reader = readers[i];
            caller = 2 + i;
            reader.result = cached(initialize);
            caller = 0;
            std::lock_guard lock(mutex);
            reader.before_release = !release_init;
            reader.finished = true;
            changed.notify_all();
        });
    }
    int requests_before_release = 0;
    if (overlap) {
        {
            std::unique_lock lock(mutex);
            changed.wait(lock, [reader_count] {
                for (int i = 0; i < reader_count; ++i)
                    if (!readers[i].entered_guard && !readers[i].finished) return false;
                return true;
            });
            for (int i = 0; i < reader_count; ++i)
                requests_before_release += int(readers[i].entered_guard);
            release_init = true;
        }
        changed.notify_all();
        owner.join();
    }
    for (int i = 0; i < reader_count; ++i) waiters[i].join();
    const int later = cached(initialize);
    if (reader_count == 2) {
        auto a = std::pair{readers[0].result, readers[0].guard_result};
        auto b = std::pair{readers[1].result, readers[1].guard_result};
        if (b < a) std::swap(a, b);
        std::printf("%d %d %d %d %d %d %d %d %d\n",
                    first, a.first, a.second, b.first, b.second,
                    later, attempts, guard_aborts, requests_before_release);
        return 0;
    }
    const auto& reader = readers[0];
    std::printf("%d %d %d %d %d %d", first, reader.result, later, attempts,
                reader.guard_result, reader.before_release);
    if (observe_abort) std::printf(" %d", first_guard_aborts);
    std::putchar('\n');
}
"""

_GUARD_OBSERVERS = ("__cxa_guard_acquire", "__cxa_guard_abort")
_GUARD_IMPORTS = {*_GUARD_OBSERVERS, "__cxa_guard_release"}

Scenario = Literal["contention", "abort-with-waiter", "multiple-waiters"]
Profile = contention.Profile | abort_waiter.Profile | multiple_waiters.Profile

_SCENARIOS: dict[Scenario, tuple[tuple[Profile, ...], tuple[Profile, ...]]] = {
    "contention": (contention.PROFILES, contention.REPRESENTATIVES),
    "abort-with-waiter": (abort_waiter.PROFILES, abort_waiter.REPRESENTATIVES),
    "multiple-waiters": (multiple_waiters.PROFILES, multiple_waiters.REPRESENTATIVES),
}

_DEFAULT_TRACE_COLUMNS = [
    "first",
    "second",
    "later",
    "initializer_attempts",
    "second_guard_result",
    "second_returned_before_release",
]
_TRACE_COLUMNS = {
    "contention": _DEFAULT_TRACE_COLUMNS,
    "abort-with-waiter": [*_DEFAULT_TRACE_COLUMNS, "first_guard_aborts"],
    "multiple-waiters": [
        "first",
        "reader_low_result",
        "reader_low_guard_result",
        "reader_high_result",
        "reader_high_guard_result",
        "later",
        "initializer_attempts",
        "guard_aborts",
        "requests_before_release",
    ],
}


def _provider(
    directory: Path,
    compiler: str,
    provider: str,
    *,
    altered: bool,
    release: bool = False,
) -> dict[str, Any]:
    source = provider.replace("ALTERED_POLICY", "true" if altered else "false").replace(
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
    trace = observe_frozen_client(client, provider, profile.schedule)
    if trace != profile.trace:
        raise ValueError(
            f"{provider}/{profile.name}: observed {trace}, expected {profile.trace}"
        )
    return trace


def replay(
    root: Path,
    *,
    compiler: str,
    compact: bool = False,
    scenario: Scenario = "contention",
) -> dict[str, Any]:
    profiles, representatives = _SCENARIOS[scenario]
    provider = _PROVIDER if scenario == "contention" else _ABORT_PROVIDER
    primary, alternate = profiles[0].policy, profiles[-1].policy
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _provider(old, compiler, provider, altered=False, release=True)
    client = compile_frozen_client(
        old,
        "frozen",
        _CLIENT,
        extra_flags=(
            "-pthread",
            "-ldl",
            *(f"-Wl,--export-dynamic-symbol={name}" for name in _GUARD_OBSERVERS),
        ),
    )
    client.with_suffix(".cpp").rename(root / "frozen.cpp")
    if not set(_GUARD_OBSERVERS) <= dynamic_symbols(client, "--defined-only").keys():
        raise ValueError(
            f"{client}: the executable does not export its guard observers"
        )
    digest = sha256(client.read_bytes()).hexdigest()
    baselines = {
        p.schedule: _observe(client, old, p) for p in profiles if p.policy == primary
    }
    providers = {}
    for name in (primary, alternate):
        new = root / name
        elf = _provider(new, compiler, provider, altered=name == alternate)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(f"{new}: expected revised code and stable imports")
        providers[name] = {"elf": elf, **compare_unchanged_guard_evidence(old, new)}
    for level in ("L0", "L2", "L4+L5"):
        if providers[primary][level] != providers[alternate][level]:
            raise ValueError(f"{level}: checker distinguished the contention policies")

    rows = {}
    for p in representatives if compact else profiles:
        trace = _observe(client, root / p.policy, p)
        rows[p.name] = {"trace": trace, "compatible": trace == baselines[p.schedule]}
    for p in profiles:
        if p.name in rows and rows[p.name] != rows[p.representative.name]:
            raise ValueError(f"{p.name}: representative lost the measured result")
    if digest != sha256(client.read_bytes()).hexdigest():
        raise ValueError("frozen contention client changed during replay")
    return {
        "scenario": scenario,
        "mode": "compact" if compact else "audit",
        "frozen_sha256": digest,
        "glibc": native_glibc_version(),
        "release": released,
        "release_traces": baselines,
        "trace_columns": _TRACE_COLUMNS[scenario],
        "providers": providers,
        "representatives": {p.name: p.representative.name for p in profiles},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--scenario", choices=tuple(_SCENARIOS), default="contention")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build, compiler=args.compiler, compact=args.compact, scenario=args.scenario
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
