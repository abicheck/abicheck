# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen client across hidden C++ TLS reentrant cleanup changes."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_reentrant import (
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
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
using Notify = void (*)(void*, unsigned);
extern "C" void prepare(Notify, void*);
"""

_PROVIDER = """\
#include "api.h"

namespace {
volatile bool warm_child = WARM_CHILD;
volatile bool spawn_child = SPAWN_CHILD;

struct Child {
    Notify notify;
    void* context;

    Child(Notify record, void* data) : notify(record), context(data) {
        notify(context, 5);
    }
    ~Child() { notify(context, 3); }
};

void child(Notify notify, void* context) {
    static thread_local Child object(notify, context);
}

struct Base {
    Notify notify;
    void* context;
    ~Base() { notify(context, 1); }
};

void base(Notify notify, void* context) {
    static thread_local Base object{notify, context};
}

struct Parent {
    Notify notify;
    void* context;

    ~Parent() {
        notify(context, 2);
        if (spawn_child) child(notify, context);
        notify(context, 4);
    }
};

void parent(Notify notify, void* context) {
    static thread_local Parent object{notify, context};
}
}

extern "C" void prepare(Notify notify, void* context) {
    CONTROL
    if (warm_child) child(notify, context);
    base(notify, context);
    parent(notify, context);
}
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <functional>
#include <initializer_list>
#include <thread>

thread_local unsigned tag = 0;
struct Trace {
    unsigned owner;
    unsigned before_exit = 0;
    unsigned count = 0;
    unsigned code = 0;
    unsigned wrong_thread = 0;
};

void notify(void* opaque, unsigned digit) {
    auto& record = *static_cast<Trace*>(opaque);
    ++record.count;
    record.code = 10 * record.code + digit;
    record.wrong_thread += tag != record.owner;
}

void work(Trace& record) {
    tag = record.owner;
    prepare(notify, &record);
    prepare(notify, &record);
    record.before_exit = record.count;
}

int main() {
    Trace first{31}, second{47};
    std::thread a(work, std::ref(first));
    std::thread b(work, std::ref(second));
    a.join();
    b.join();
    for (const auto& trace : {first, second})
        std::printf("%u %u %u %u\n", trace.before_exit, trace.count,
                    trace.code, trace.wrong_thread);
}
"""


def _provider(
    directory: Path, compiler: str, profile: Profile, *, release: bool = False
) -> dict[str, Any]:
    control = "" if release else "Notify volatile copy = notify; notify = copy;"
    source = (
        _PROVIDER.replace("SPAWN_CHILD", "true" if profile.spawn else "false")
        .replace("WARM_CHILD", "true" if profile.warm else "false")
        .replace("CONTROL", control)
    )
    artifact = _build(
        directory, Source(_HEADER, source, is_cxx=True), compiler=compiler
    )
    binary = directory / "libpilot.so"
    exports = dynamic_symbols(binary, "--defined-only")
    imports = dynamic_symbols(binary, "--undefined-only")
    tls = [
        line.strip()
        for line in _readelf(binary, "--program-headers").splitlines()
        if line.lstrip().startswith("TLS ")
    ]
    if (
        set(exports) != {"prepare"}
        or len(tls) != 1
        or not any(name.split("@")[0] == "__cxa_thread_atexit" for name in imports)
    ):
        raise ValueError(
            f"{directory}: unexpected TLS evidence {exports}, {imports}, {tls}"
        )
    _compile_database(
        directory,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "exports": exports, "imports": imports, "tls": tls[0]}


def _observe(client: Path, directory: Path, profile: Profile) -> tuple[int, ...]:
    code = int("".join(map(str, profile.events)))
    expected = (int(profile.warm), len(profile.events), code, 0) * 2
    result = observe_frozen_client(client, directory)
    if result != expected:
        raise ValueError(f"{directory}: TLS exit trace {result}, expected {expected}")
    return result


def _levels(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    l0 = compare_stripped_cxx(old, new, new, headers=False, expected=1)
    l2 = compare_stripped_cxx(old, new, new, headers=True, expected=0)
    source = _compare(
        new, "clang", "libpilot.so", source=True, language="c++", operands=(old, new)
    )
    compatible = profile.events == RELEASED.events
    levels = {}
    for name, report, verdict in (
        ("L0", l0, "UNCONFIRMED"),
        ("L2", l2, "NO_CHANGE"),
        ("L4+L5", source, "NO_CHANGE" if compatible else "COMPATIBLE_WITH_RISK"),
    ):
        findings = report["changes"]
        expected = []
        if name == "L4+L5" and not compatible:
            initial = [profile.events[0]] if profile.warm else []
            exit_ = list(profile.events[len(initial) :])
            expected = [
                (
                    "source_parameter_effect_changed",
                    "prepare",
                    "thread callback schedule",
                    f"initialize=[]; thread exit={list(RELEASED.events)}",
                    f"initialize={initial}; thread exit={exit_}",
                )
            ]
        if (
            report["verdict"] != verdict
            or [
                (
                    d["kind"],
                    d["symbol"],
                    d["field_name"],
                    d["old_value"],
                    d["new_value"],
                )
                for d in findings
            ]
            != expected
        ):
            raise ValueError(
                f"{new}/{name}: unexpected {report['verdict']}, {report['changes']}"
            )
        levels[name] = {
            "verdict": verdict,
            "diagnostics": [
                {
                    key: finding[key]
                    for key in (
                        "kind",
                        "symbol",
                        "field_name",
                        "description",
                        "old_value",
                        "new_value",
                    )
                }
                for finding in findings
            ],
        }
    return levels


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _provider(old, compiler, RELEASED, release=True)
    client = compile_frozen_client(old, "frozen", _CLIENT, extra_flags=("-pthread",))
    client.with_suffix(".cpp").rename(root / "frozen.cpp")
    digest = sha256(client.read_bytes()).hexdigest()
    reference = _observe(client, old, RELEASED)
    rows: dict[str, dict[str, Any]] = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        new = root / profile.name
        elf = _provider(new, compiler, profile)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(f"{new}: expected revised code and stable imports")
        trace = _observe(client, new, profile)
        rows[profile.name] = {
            "elf": elf,
            "events": profile.events,
            "trace": trace,
            "compatible": trace == reference,
            **_levels(old, new, profile),
        }
    for profile in PROFILES:
        if profile.name in rows and any(
            rows[profile.name][key] != rows[profile.representative.name][key]
            for key in ("trace", "L0", "L2", "L4+L5")
        ):
            raise ValueError(
                f"{profile.name}: representative lost measured observations"
            )
    if digest != sha256(client.read_bytes()).hexdigest():
        raise ValueError("frozen TLS client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "frozen_sha256": digest,
        "release": released,
        "glibc": native_glibc_version(),
        "event_legend": {
            1: "base cleanup",
            2: "parent entry",
            3: "child cleanup",
            4: "parent exit",
            5: "child construction",
        },
        "release_trace": reference,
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
