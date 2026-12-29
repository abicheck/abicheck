# SPDX-License-Identifier: Apache-2.0
"""Replay a versioned PLT initializer with a waiting caller and optional retry."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.sysv_cxx_guard_concurrent_plt import PROFILES, Profile
from abiforge.model.sysv_cxx_guard_versioned_plt import EXPORTS
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_relocations import RELOCATION_OBSERVER
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_lazy_plt import (
    GUARD,
    STORAGE,
    _build_fallback,
    _consumer,
    _stage,
    _versioned_late,
)
from abiforge.run.sysv_cxx_reports import compare_undeclared_additions

_CLIENT = r"""
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cxxabi.h>
#include <dlfcn.h>
#include <link.h>
#include <mutex>
#include <thread>

namespace {
RELOCATION_OBSERVER_SOURCE

using Guard = __cxxabiv1::__guard;
using Acquire = int (*)(Guard*);
using Abort = void (*)(Guard*) noexcept;
using Call = int (*)();

Acquire real_acquire;
Abort real_abort;
void* consumer;
Guard* first_guard;
thread_local unsigned caller;
std::mutex mutex;
std::condition_variable changed;
bool throws, reader_entered, release_seed;
int attempts, aborts, reader_acquired = -1;
int first_seed = -1, retry_seed = -1;
int first_seed_plt = -1, retry_seed_plt = -1;
struct SeedFailure {};

int owner(const void* value) {
    Dl_info info{};
    if (!value || !dladdr(value, &info) || !info.dli_fname) return -1;
    const char* slash = std::strrchr(info.dli_fname, '/');
    const char* name = slash ? slash + 1 : info.dli_fname;
    if (!std::strcmp(name, "libconsumer.so")) return 0;
    if (!std::strcmp(name, "libfallback.so")) return 1;
    return !std::strcmp(name, "liblate.so") ? 2 : -1;
}

const void* plt() {
    return relocation_target(consumer, "guard_seed", R_X86_64_JUMP_SLOT);
}
}

extern "C" int fixture_seed_enter(int value) {
    if (!caller) return value;
    std::unique_lock lock(mutex);
    ++attempts;
    if (attempts == 1) {
        first_seed = value;
        first_seed_plt = owner(plt());
        changed.notify_all();
        changed.wait(lock, [] { return release_seed; });
        if (throws) throw SeedFailure{};
    } else {
        retry_seed = value;
        retry_seed_plt = owner(plt());
    }
    return value;
}

// The wrappers record the consumer's actual guard and forward to libstdc++.
extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto target = real_acquire ? real_acquire
        : reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!target) std::abort();
    bool pending_reader = false;
    if (caller) {
        std::lock_guard lock(mutex);
        if (caller == 1 && !first_guard) first_guard = guard;
        pending_reader = caller == 2 && guard == first_guard;
        if (pending_reader) {
            reader_entered = true;
            changed.notify_all();
        }
    }
    const int acquired = target(guard);
    if (pending_reader) reader_acquired = acquired;
    return acquired;
}

extern "C" void __cxa_guard_abort(Guard* guard) noexcept {
    auto target = real_abort ? real_abort
        : reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!target) std::abort();
    if (caller == 1) {
        std::lock_guard lock(mutex);
        if (guard == first_guard) ++aborts;
    }
    target(guard);
}

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    const bool eager = !std::strcmp(argv[1], "now");
    const bool visible = !std::strcmp(argv[2], "global");
    throws = !std::strcmp(argv[3], "throws");
    if (!eager && std::strcmp(argv[1], "lazy-cold")) return 2;
    if (!visible && std::strcmp(argv[2], "local")) return 2;
    if (!throws && std::strcmp(argv[3], "succeeds")) return 2;

    real_acquire = reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    real_abort = reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!real_acquire || !real_abort) return 3;
    consumer = dlopen("./libconsumer.so", (eager ? RTLD_NOW : RTLD_LAZY) | RTLD_LOCAL);
    if (!consumer) return 4;
    auto cached = reinterpret_cast<Call>(dlsym(consumer, "cached"));
    if (!cached || dlsym(RTLD_DEFAULT, "guard_seed")) return 4;
    const void* guard = bound_object(consumer, "GUARD_SYMBOL");
    const void* storage = bound_object(consumer, "STORAGE_SYMBOL");
    const void* before = plt();
    if (owner(guard) != 0 || owner(storage) != 0) return 5;

    void* late = dlopen("./liblate.so", RTLD_NOW | (visible ? RTLD_GLOBAL : RTLD_LOCAL));
    if (!late) return 6;
    Lmid_t consumer_id, late_id;
    if (dlinfo(consumer, RTLD_DI_LMID, &consumer_id) || dlinfo(late, RTLD_DI_LMID, &late_id)
        || consumer_id != LM_ID_BASE || late_id != LM_ID_BASE) return 6;
    auto marker = reinterpret_cast<Call>(dlsym(late, "late_marker"));
    if (!marker || marker() != 11 || bool(dlsym(RTLD_DEFAULT, "late_marker")) != visible)
        return 7;
    const void* after = plt();
    if (before != after || guard != bound_object(consumer, "GUARD_SYMBOL")
        || storage != bound_object(consumer, "STORAGE_SYMBOL")) return 8;

    int first = -2, second = -2;
    std::thread writer([&] {
        caller = 1;
        try { first = cached(); } catch (const SeedFailure&) { first = -1; }
        caller = 0;
    });
    {
        std::unique_lock lock(mutex);
        changed.wait(lock, [] { return attempts != 0; });
    }
    std::thread reader([&] {
        caller = 2;
        second = cached();
        caller = 0;
    });
    {
        std::unique_lock lock(mutex);
        changed.wait(lock, [] { return reader_entered; });
        release_seed = true;
    }
    changed.notify_all();
    writer.join();
    reader.join();
    if (first_guard != guard || guard != bound_object(consumer, "GUARD_SYMBOL")
        || storage != bound_object(consumer, "STORAGE_SYMBOL")) return 8;

    auto late_default = reinterpret_cast<Call>(dlsym(late, "guard_seed"));
    auto late_v1 = reinterpret_cast<Call>(dlvsym(late, "guard_seed", "SEED_1"));
    auto late_v2 = reinterpret_cast<Call>(dlvsym(late, "guard_seed", "SEED_2"));
    std::printf("%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n",
                visible, owner(before), owner(after), first_seed_plt, owner(plt()),
                owner(guard), owner(storage), 2, first, second, attempts, aborts, reader_acquired,
                first_seed, retry_seed, retry_seed_plt, late_default ? late_default() : -1,
                late_v1 ? late_v1() : -1, late_v2 ? late_v2() : -1);
}
"""

_CALL_TRACE = (
    "late_visible",
    "plt_before_load",
    "plt_after_load",
    "plt_in_first_initializer",
    "plt_after_calls",
    "guard_owner",
    "storage_owner",
    "preserved_data_relocations",
    "first_result",
    "reader_result",
    "initializer_attempts",
    "guard_aborts",
    "reader_acquired",
    "first_seed",
    "retry_seed",
    "plt_in_retry",
)
_LOOKUP_TRACE = ("late_default", "late_seed_1", "late_seed_2")
_OBSERVERS = ("fixture_seed_enter", "__cxa_guard_acquire", "__cxa_guard_abort")


def _freeze(root: Path, compiler: str) -> Path:
    unit, binary = root / "frozen.cpp", root / "frozen"
    unit.write_text(
        _CLIENT.replace("RELOCATION_OBSERVER_SOURCE", RELOCATION_OBSERVER)
        .replace("GUARD_SYMBOL", GUARD)
        .replace("STORAGE_SYMBOL", STORAGE),
        encoding="utf-8",
    )
    subprocess.run(
        [
            compiler,
            "-O2",
            "-std=c++17",
            unit.name,
            "-ldl",
            "-pthread",
            *(f"-Wl,--export-dynamic-symbol={name}" for name in _OBSERVERS),
            "-o",
            binary.name,
        ],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(binary, "--dynamic")
    if any(
        name in dynamic for name in ("libconsumer.so", "libfallback.so", "liblate.so")
    ):
        raise ValueError(f"{binary}: fixture DSOs must enter through dlopen")
    return binary


def _observe(client: Path, stage: Path, p: Profile) -> tuple[int, ...]:
    env = os.environ.copy()
    env.pop("LD_BIND_NOW", None)
    output = subprocess.check_output(
        [client, *p.arguments],
        cwd=stage,
        env=env,
        text=True,
        timeout=10,
    )
    observed = tuple(map(int, output.split()))
    if observed != p.trace:
        raise ValueError(f"{stage}/{p.name}: measured {observed}, expected {p.trace}")
    return observed


def replay(root: Path, *, client_compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    fallback, consumer, old = (
        root / name for name in ("fallback", "consumer", "released-late")
    )
    fallback_elf = _build_fallback(fallback, versioned=True, instrumented=True)
    consumer_elf = _consumer(consumer, fallback, versioned=True)
    released = _versioned_late(old, "hidden", release=True, instrumented=True)
    _stage(root / "release", consumer, fallback, old)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        p.arguments: _observe(frozen, root / "release", p)
        for p in PROFILES
        if p.exports == "hidden"
    }
    providers = {}
    for exports in EXPORTS:
        directory = root / f"provider-{exports}"
        elf = _versioned_late(directory, exports, instrumented=True)
        if (
            elf["elf_sha256"] == released["elf_sha256"]
            or elf["header_sha256"] != released["header_sha256"]
        ):
            raise ValueError(
                f"{directory}: expected revised ELF and stable public header"
            )
        _stage(root / exports, consumer, fallback, directory)
        providers[exports] = {
            "elf": elf,
            **compare_undeclared_additions(
                old,
                directory,
                {"guard_seed"} if exports != "hidden" else set(),
                declaration="func",
            ),
        }
    rows = {}
    for p in PROFILES:
        trace = _observe(frozen, root / p.exports, p)
        baseline = baselines[p.arguments]
        rows[p.name] = {
            "exports": p.exports,
            "baseline": baseline,
            "trace": trace,
            "compatible": trace[: len(_CALL_TRACE)] == baseline[: len(_CALL_TRACE)],
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen concurrent PLT client changed during replay")
    return {
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "consumer": consumer_elf,
        "fallback": fallback_elf,
        "release": released,
        "providers": providers,
        "trace_columns": [*_CALL_TRACE, *_LOOKUP_TRACE],
        "owner_values": {"consumer": 0, "fallback": 1, "late": 2},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, client_compiler=args.client_compiler)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
