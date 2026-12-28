# SPDX-License-Identifier: Apache-2.0
"""Replay independent C++ TLS destructors from two loaded ELF providers."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_teardown_order import (
    PROFILES,
    RELEASED,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx, observe_frozen_client
from abiforge.run.sysv_elf_tls_interposition import _stage

_TYPES = """\
using Notify = void (*)(void*, unsigned);
using ArmRight = void (*)(Notify, void*);
"""
_LEFT_HEADER = _TYPES + 'extern "C" void left_arm(ArmRight, Notify, void*);\n'
_RIGHT_HEADER = _TYPES + 'extern "C" void right_arm(Notify, void*);\n'
_CLEANUP = """\
namespace {
struct Cleanup {
    Notify notify = nullptr;
    void* context = nullptr;

    ~Cleanup() {
        if (notify) notify(context, EVENT);
    }
};
thread_local Cleanup object;

void arm(Notify notify, void* context) {
    object.notify = notify;
    object.context = context;
}
}
"""
_RIGHT = """
extern "C" void right_arm(Notify notify, void* context) {
    arm(notify, context);
}
"""
_LEFT = """
namespace {
volatile bool register_left = REGISTER_LEFT;
volatile bool left_first = LEFT_FIRST;
}

extern "C" void left_arm(ArmRight right, Notify notify, void* context) {
    VARIANT_NOTIFY
    const bool before = left_first;
    if (register_left && before) arm(notify, context);
    right(notify, context);
    if (register_left && !before) arm(notify, context);
}
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <dlfcn.h>
#include <functional>
#include <initializer_list>
#include <thread>

thread_local unsigned tag = 0;

struct Trace {
    unsigned expected_tag;
    unsigned while_alive = 0;
    unsigned count = 0;
    unsigned code = 0;
    unsigned wrong_thread = 0;
};

void notify(void* opaque, unsigned event) {
    auto& log = *static_cast<Trace*>(opaque);
    ++log.count;
    log.code = 10 * log.code + event;
    log.wrong_thread += tag != log.expected_tag;
}

void work(decltype(&left_arm) left, ArmRight right, Trace& log) {
    tag = log.expected_tag;
    left(right, notify, &log);
    left(right, notify, &log);
    log.while_alive = log.count;
}

int main() {
    void* left = dlopen("./libleft.so", RTLD_NOW | RTLD_LOCAL);
    void* right = dlopen("./libright.so", RTLD_NOW | RTLD_LOCAL);
    if (!left || !right) return 2;
    auto arm_left = reinterpret_cast<decltype(&left_arm)>(dlsym(left, "left_arm"));
    auto arm_right = reinterpret_cast<ArmRight>(dlsym(right, "right_arm"));
    if (!arm_left || !arm_right) return 3;

    Trace first{31}, second{47};
    std::thread a(work, arm_left, arm_right, std::ref(first));
    std::thread b(work, arm_left, arm_right, std::ref(second));
    a.join();
    b.join();

    if (dlclose(right) || dlclose(left)) return 4;
    for (const Trace* log : {&first, &second})
        std::printf("%u %u %u %u\n",
                    log->while_alive, log->count, log->code, log->wrong_thread);
}
"""


def _provider(
    directory: Path, compiler: str, profile: Profile | None, *, release: bool = False
) -> dict[str, Any]:
    if profile is None:
        header = _RIGHT_HEADER
        implementation = _CLEANUP.replace("EVENT", "2") + _RIGHT
        expected = "right_arm"
    else:
        header = _LEFT_HEADER
        notify = "" if release else "Notify volatile copy = notify; notify = copy;"
        implementation = _CLEANUP.replace("EVENT", "1") + (
            _LEFT.replace(
                "REGISTER_LEFT", "true" if profile.left_registered else "false"
            )
            .replace("LEFT_FIRST", "true" if profile.left_first else "false")
            .replace("VARIANT_NOTIFY", notify)
        )
        expected = "left_arm"
    source = Source(header, '#include "api.h"\n' + implementation, is_cxx=True)
    artifact = _build(directory, source, compiler=compiler)
    binary = directory / "libpilot.so"
    exports = dynamic_symbols(binary, "--defined-only")
    imports = dynamic_symbols(binary, "--undefined-only")
    tls_segments = [
        line.strip()
        for line in _readelf(binary, "--program-headers").splitlines()
        if line.lstrip().startswith("TLS ")
    ]
    if (
        set(exports) != {expected}
        or len(tls_segments) != 1
        or not any(name.split("@")[0] == "__cxa_thread_atexit" for name in imports)
    ):
        raise ValueError(
            f"{directory}: unexpected TLS binary interface {exports}, {imports}"
        )
    _compile_database(
        directory,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "exports": exports, "imports": imports, "tls": tls_segments[0]}


def _freeze(root: Path) -> Path:
    (root / "api.h").write_text(
        _LEFT_HEADER + 'extern "C" void right_arm(Notify, void*);\n',
        encoding="utf-8",
    )
    unit = root / "frozen.cpp"
    unit.write_text(_CLIENT, encoding="utf-8")
    client = root / "frozen"
    subprocess.run(
        ["g++", "-O2", "-std=c++17", unit.name, "-pthread", "-ldl", "-o", client.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(client, "--dynamic")
    if "libleft.so" in dynamic or "libright.so" in dynamic:
        raise ValueError(f"{client}: an audited provider became a startup dependency")
    return client


def _observe(client: Path, work: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, work)
    code = int("".join(map(str, profile.events)))
    expected = (0, len(profile.events), code, 0) * 2
    if trace != expected:
        raise ValueError(f"{work}: old client observed {trace}, expected {expected}")
    return trace


def _levels(old: Path, candidate: Path) -> dict[str, Any]:
    l0 = compare_stripped_cxx(old, candidate, candidate, headers=False, expected=1)
    l2 = compare_stripped_cxx(old, candidate, candidate, headers=True, expected=0)
    source = _compare(
        candidate,
        "clang",
        "libpilot.so",
        source=True,
        language="c++",
        operands=(old, candidate),
    )
    results = {}
    for label, report, verdict in (
        ("L0", l0, "UNCONFIRMED"),
        ("L2", l2, "NO_CHANGE"),
        ("L4+L5", source, "NO_CHANGE"),
    ):
        if report["verdict"] != verdict or report["changes"]:
            raise ValueError(
                f"{candidate}/{label}: unexpected report {report['changes']}"
            )
        results[label] = {"verdict": verdict, "diagnostics": report["changes"]}
    return results


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    left = root / "left-release"
    right = root / "right-release"
    old = root / "release"
    released = _provider(left, compiler, RELEASED, release=True)
    stable_right = _provider(right, compiler, None)
    _stage(old, left, right)
    frozen = _freeze(root)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baseline = _observe(frozen, old, RELEASED)
    rows: dict[str, dict[str, Any]] = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        candidate = root / profile.name
        candidate_left = root / f"provider-{profile.name}"
        evidence = _provider(candidate_left, compiler, profile)
        if (
            evidence["imports"] != released["imports"]
            or evidence["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(
                f"{candidate_left}: expected stable imports and revised code"
            )
        _stage(candidate, candidate_left, right)
        trace = _observe(frozen, candidate, profile)
        rows[profile.name] = {
            "elf": evidence,
            "trace": trace,
            "events": profile.events,
            "compatible": trace == baseline,
            **_levels(left, candidate_left),
        }

    levels = ("L0", "L2", "L4+L5")
    for profile in PROFILES:
        if profile.name in rows:
            row = rows[profile.name]
            representative = rows[profile.representative.name]
            if any(row[key] != representative[key] for key in ("trace", *levels)):
                raise ValueError(f"{profile.name}: representative lost observations")
    if digest != sha256(frozen.read_bytes()).hexdigest():
        raise ValueError("frozen TLS client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "frozen_sha256": digest,
        "release": released,
        "right": stable_right,
        "release_trace": baseline,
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
