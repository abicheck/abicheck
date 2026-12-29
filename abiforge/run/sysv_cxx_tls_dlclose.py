# SPDX-License-Identifier: Apache-2.0
"""Replay a real C++ thread destructor across glibc loader close and unload."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_dlclose import PROFILES, RELEASED, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx, observe_frozen_client

_HEADER = """\
using Notify = void (*)(unsigned);
extern "C" void arm_tls(Notify);
"""

_PROVIDER = """\
#include "api.h"

namespace {
Notify library_notify = nullptr;
REGISTRATION_STATE

struct Cleanup {
    Notify notify = nullptr;
    ~Cleanup() {
        if (notify) notify(1);
    }
};
thread_local Cleanup worker;

__attribute__((destructor)) void finish_dso() {
    if (library_notify) library_notify(2);
}
}

extern "C" void arm_tls(Notify notify) {
    SET_FINALIZER
    REGISTER_WORKER
}
"""

_CLIENT = r"""
#include "api.h"
#include <condition_variable>
#include <cstdio>
#include <dlfcn.h>
#include <mutex>
#include <thread>

constexpr char library[] = "./libpilot.so";
unsigned events;

void notify(unsigned event) {
    unsigned current = __atomic_load_n(&events, __ATOMIC_RELAXED);
    __atomic_store_n(&events, 10 * current + event, __ATOMIC_RELAXED);
}

unsigned trace() { return __atomic_load_n(&events, __ATOMIC_RELAXED); }

int still_loaded() {
    void* probe = dlopen(library, RTLD_NOW | RTLD_NOLOAD);
    if (!probe) return 0;
    return dlclose(probe) == 0 ? 1 : -1;
}

int main() {
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!handle) return 2;
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) return 3;

    std::mutex mutex;
    std::condition_variable condition;
    bool armed = false;
    bool finish = false;
    std::thread worker([&] {
        arm(notify);
        std::unique_lock lock(mutex);
        armed = true;
        condition.notify_one();
        condition.wait(lock, [&] { return finish; });
    });

    {
        std::unique_lock lock(mutex);
        condition.wait(lock, [&] { return armed; });
    }
    const int close_result = dlclose(handle);
    const unsigned closed = trace();
    const int live = still_loaded();
    {
        std::lock_guard lock(mutex);
        finish = true;
    }
    condition.notify_one();
    worker.join();

    const unsigned joined = trace();
    const int retained = still_loaded();
    const unsigned probed = trace();
    const int final = still_loaded();
    if (close_result != 0 || live < 0 || retained < 0 || final < 0) return 4;
    std::printf("%d %u %u %d %u %d\n", live, closed, joined, retained, probed, final);
}
"""

_FLAG_KIND = "dynamic_loading_flags_changed"


def _build_provider(
    directory: Path,
    profile: Profile,
    compiler: str,
    *,
    release: bool = False,
    reload_probe: bool = False,
    worker_mask: int | None = None,
) -> dict[str, Any]:
    finalizer = (
        "library_notify = notify;"
        if release
        else "Notify volatile copy = notify; library_notify = copy;"
    )
    if worker_mask is None:
        enabled = "true" if profile.registered else "false"
        registration_state = f"volatile bool register_cleanup = {enabled};"
        register_worker = "if (register_cleanup) worker.notify = notify;"
    else:
        registration_state = (
            f"volatile unsigned cleanup_mask = {worker_mask};\nbool saw_first = false;"
        )
        register_worker = (
            "const unsigned slot = saw_first ? 2 : 1;\n"
            "    saw_first = true;\n"
            "    if (cleanup_mask & slot) worker.notify = notify;"
        )
    source = (
        _PROVIDER.replace("REGISTRATION_STATE", registration_state)
        .replace("SET_FINALIZER", finalizer)
        .replace("REGISTER_WORKER", register_worker)
    )
    header = _HEADER
    expected_exports = {"arm_tls"}
    if reload_probe:
        header += 'extern "C" unsigned armed_cookie();\n'
        source += (
            'extern "C" unsigned armed_cookie() { return library_notify != nullptr; }\n'
        )
        expected_exports.add("armed_cookie")
    artifact = _build(
        directory,
        Source(header, source, is_cxx=True),
        compiler=compiler,
        extra_flags=("-Wl,-z,nodelete",) if profile.nodelete else (),
    )
    binary = directory / "libpilot.so"
    flags = _readelf(binary, "--dynamic")
    nodelete = any(
        "(FLAGS_1)" in line and "NODELETE" in line.split()
        for line in flags.splitlines()
    )
    exports = dynamic_symbols(binary, "--defined-only")
    imports = dynamic_symbols(binary, "--undefined-only")
    if (
        nodelete != profile.nodelete
        or set(exports) != expected_exports
        or not any(name.split("@")[0] == "__cxa_thread_atexit" for name in imports)
    ):
        raise ValueError(
            f"{directory}: unexpected ELF boundary: {nodelete}, {exports}, {imports}"
        )
    _compile_database(
        directory,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "nodelete": nodelete, "exports": exports, "imports": imports}


def _freeze(root: Path) -> Path:
    (root / "api.h").write_text(_HEADER, encoding="utf-8")
    unit = root / "frozen.cpp"
    unit.write_text(_CLIENT, encoding="utf-8")
    client = root / "frozen"
    subprocess.run(
        ["g++", "-O2", "-std=c++17", unit.name, "-pthread", "-ldl", "-o", client.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    if "libpilot.so" in _readelf(client, "--dynamic"):
        raise ValueError(
            f"{client}: the provider unexpectedly became a startup dependency"
        )
    return client


def _observe(client: Path, directory: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, directory)
    if trace != profile.trace:
        raise ValueError(
            f"{directory}: observed loader trace {trace}, expected {profile.trace}"
        )
    return trace


def _levels(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    l0 = compare_stripped_cxx(
        old,
        new,
        new,
        headers=False,
        expected=1,
        unconfirmed_kinds=(_FLAG_KIND,) if profile.nodelete else (),
    )
    l2 = compare_stripped_cxx(old, new, new, headers=True, expected=0)
    source = _compare(
        new,
        "clang",
        "libpilot.so",
        source=True,
        language="c++",
        operands=(old, new),
    )
    results = {}
    flags = {(_FLAG_KIND, "DT_FLAGS_1")} if profile.nodelete else set()
    for level, report in (("L0", l0), ("L2", l2), ("L4+L5", source)):
        findings = report["changes"]
        expected = flags
        if profile.nodelete and level == "L4+L5":
            expected = flags | {("build_context_changed", "link-option:-z nodelete")}
        if (
            len(findings) != len(expected)
            or {(f["kind"], f["symbol"]) for f in findings} != expected
        ):
            raise ValueError(f"{new}/{level}: unexpected findings {findings}")
        if any(
            f.get("new_value") != "NODELETE"
            for f in findings
            if f["kind"] == _FLAG_KIND
        ):
            raise ValueError(f"{new}/{level}: missing NODELETE evidence")
        results[level] = {"verdict": report["verdict"], "diagnostics": findings}
    return results


def replay(root: Path, *, compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _build_provider(old, RELEASED, compiler, release=True)
    frozen = _freeze(root)
    digest = sha256(frozen.read_bytes()).hexdigest()
    release_trace = _observe(frozen, old, RELEASED)
    rows: dict[str, dict[str, Any]] = {}
    for profile in PROFILES:
        candidate = root / profile.name
        artifact = _build_provider(candidate, profile, compiler)
        if (
            artifact["imports"] != released["imports"]
            or artifact["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected consistent imports and revised code"
            )
        trace = _observe(frozen, candidate, profile)
        rows[profile.name] = {
            "elf": artifact,
            "trace": trace,
            "compatible": trace == release_trace,
            **_levels(old, candidate, profile),
        }
    for nodelete in (False, True):
        armed = rows[Profile(True, nodelete).name]
        skipped = rows[Profile(False, nodelete).name]
        if any(armed[level] != skipped[level] for level in ("L0", "L2", "L4+L5")):
            raise ValueError(
                "static diagnostic text distinguishes hidden TLS registration"
            )
    if digest != sha256(frozen.read_bytes()).hexdigest():
        raise ValueError("frozen client changed during replay")
    return {
        "frozen_sha256": digest,
        "glibc": native_glibc_version(),
        "trace_columns": (
            "resident_with_live_worker",
            "events_after_initial_close",
            "events_after_join",
            "resident_at_post_join_probe",
            "events_after_closing_post_join_probe",
            "resident_at_final_probe",
        ),
        "released": released,
        "release_trace": release_trace,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
