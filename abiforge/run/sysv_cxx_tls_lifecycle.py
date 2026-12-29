# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen client of private C++ TLS across stripped DSO replacements."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_lifecycle import PROFILES, RELEASED, Profile
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
using Notify = void (*)(void*);
extern "C" int tls_step(Notify, void*);
extern "C" unsigned tls_cleanup_count();
"""

_PROVIDER = """\
#include "api.h"

namespace {
unsigned completed = 0;
volatile int initializer = INITIAL_VALUE;
volatile bool deliver = DELIVERS_CALLBACK;

int initial() {
    SEED
}

struct State {
    int value = initial();
    Notify notify = nullptr;
    void* context = nullptr;

    ~State() {
        __atomic_fetch_add(&completed, 1u, __ATOMIC_RELAXED);
        if (deliver && notify) notify(context);
    }
};

thread_local State state;
}

extern "C" int tls_step(Notify notify, void* context) {
    state.notify = notify;
    state.context = context;
    return state.value++;
}

extern "C" unsigned tls_cleanup_count() {
    return __atomic_load_n(&completed, __ATOMIC_RELAXED);
}
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <functional>
#include <initializer_list>
#include <thread>

thread_local unsigned worker_tag = 0;
struct Trace {
    int initial = 0;
    int next = 0;
    unsigned before_exit = 0;
    unsigned callbacks = 0;
    unsigned callback_tag = 0;
};

void notify(void* context) {
    auto& trace = *static_cast<Trace*>(context);
    ++trace.callbacks;
    trace.callback_tag = worker_tag;
}

void work(Trace& trace, unsigned tag) {
    worker_tag = tag;
    trace.initial = tls_step(notify, &trace);
    trace.next = tls_step(notify, &trace);
    trace.before_exit = trace.callbacks;
}

int main() {
    Trace first, second;
    std::thread a(work, std::ref(first), 31);
    std::thread b(work, std::ref(second), 47);
    a.join();
    b.join();
    for (const auto& trace : {first, second}) {
        std::printf("%d %d %u %u %u\n", trace.initial, trace.next,
                    trace.before_exit, trace.callbacks, trace.callback_tag);
    }
    std::printf("%u\n", tls_cleanup_count());
}
"""


def _build_provider(
    folder: Path, compiler: str, profile: Profile, *, control: bool = False
) -> dict[str, Any]:
    if control:
        seed = "volatile int n = initializer; return n;"
    else:
        seed = "return initializer;"
    implementation = (
        _PROVIDER.replace("INITIAL_VALUE", str(profile.initial_value))
        .replace("SEED", seed)
        .replace("DELIVERS_CALLBACK", "true" if profile.delivers_callback else "false")
    )
    artifact = _build(
        folder, Source(_HEADER, implementation, is_cxx=True), compiler=compiler
    )

    symbols = subprocess.check_output(
        ["readelf", "--dyn-syms", "--wide", folder / "libpilot.so"],
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        timeout=30,
    )
    rows = [line.split() for line in symbols.splitlines()]
    public = [
        (row[3], row[-1])
        for row in rows
        if len(row) >= 8
        and row[0].rstrip(":").isdigit()
        and row[6] not in {"UND", "ABS"}
    ]
    imports = sorted(
        row[7]
        for row in rows
        if len(row) >= 8 and row[0].rstrip(":").isdigit() and row[6] == "UND"
    )
    if sorted(public) != [
        ("FUNC", "tls_cleanup_count"),
        ("FUNC", "tls_step"),
    ] or not any(name.split("@")[0] == "__cxa_thread_atexit" for name in imports):
        raise ValueError(
            f"{folder}: unexpected TLS symbol boundary {public}, {imports}"
        )
    _compile_database(
        folder,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "exports": public, "imports": imports}


def _observe(client: Path, folder: Path, profile: Profile) -> tuple[int, ...]:
    observed = observe_frozen_client(client, folder)
    seed, delivered = profile.observations
    per_thread = tuple(
        event
        for tag in (31, 47)
        for event in (seed, seed + 1, 0, delivered, tag if delivered else 0)
    )
    expected = (*per_thread, 2)
    if observed != expected:
        raise ValueError(
            f"{folder}: old client observed {observed}, expected {expected}"
        )
    return observed


def replay(root: Path, *, compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    release = _build_provider(old, compiler, RELEASED)
    client = compile_frozen_client(old, "frozen", _CLIENT, extra_flags=("-pthread",))
    client.with_suffix(".cpp").rename(root / "frozen.cpp")
    released_trace = _observe(client, old, RELEASED)

    rows = {}
    for profile in PROFILES:
        candidate = root / profile.name
        artifact = _build_provider(
            candidate, compiler, profile, control=profile == RELEASED
        )
        if (
            artifact["imports"] != release["imports"]
            or artifact["elf_sha256"] == release["elf_sha256"]
        ):
            raise ValueError(f"{candidate}: expected stable imports and revised code")
        trace = _observe(client, candidate, profile)
        levels = {}
        for headers, label, exit_code, verdict in (
            (False, "L0", 1, "UNCONFIRMED"),
            (True, "L2", 0, "NO_CHANGE"),
        ):
            report = compare_stripped_cxx(
                old, candidate, candidate, headers=headers, expected=exit_code
            )
            if report["verdict"] != verdict or report["changes"]:
                raise ValueError(
                    f"{candidate}/{label}: unexpected report {report['changes']}"
                )
            levels[label] = {"verdict": verdict, "diagnostics": report["changes"]}
        source = _compare(
            candidate,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            operands=(old, candidate),
        )
        changed_value = profile.initial_value != RELEASED.initial_value
        findings = [
            (item["kind"], item["symbol"], item.get("old_value"), item.get("new_value"))
            for item in source["changes"]
        ]
        expected = (
            [
                (
                    "source_scalar_history_return_changed",
                    "tls_step",
                    str(RELEASED.initial_value),
                    str(profile.initial_value),
                )
            ]
            if changed_value
            else []
        )
        if (
            source["verdict"]
            != ("COMPATIBLE_WITH_RISK" if changed_value else "NO_CHANGE")
            or findings != expected
        ):
            raise ValueError(f"{candidate}/L4+L5: unexpected {source['changes']}")
        levels["L4+L5"] = {
            "verdict": source["verdict"],
            "diagnostics": source["changes"],
        }
        rows[profile.name] = {
            "elf": artifact,
            "trace": trace,
            "observations": (trace[0], trace[3]),
            "compatible": trace == released_trace,
            **levels,
        }
    return {
        "frozen_client_sha256": sha256(client.read_bytes()).hexdigest(),
        "released": release,
        "released_trace": released_trace,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", default="g++", choices=("g++", "clang++"))
    args = parser.parse_args()
    report = replay(args.build, compiler=args.compiler)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
