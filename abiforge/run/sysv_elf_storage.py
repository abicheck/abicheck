# SPDX-License-Identifier: Apache-2.0
"""Compare ELF object contracts and replay one old client against each storage profile."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_elf_storage import PROFILES, RELEASED, Storage
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_FENCE = """
extern "C" {
alignas(64) [[gnu::visibility("hidden")]] thread_local unsigned char tls_fence[16] = {11};
alignas(64) [[gnu::visibility("hidden")]] unsigned char data_fence[16] = {13};
}
"""

_CLIENT = r"""
#include <cstdint>
#include <cstdio>
#include <dlfcn.h>
#include <thread>

int main() {
    void* library = dlopen("./libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return 98;
    auto extent = reinterpret_cast<unsigned long (*)()>(dlsym(library, "payload_extent"));
    auto* local = static_cast<unsigned char*>(dlsym(library, "payload"));
    if (!extent || !local || *local != 17) return 99;
    *local = 31;
    const auto local_address = reinterpret_cast<std::uintptr_t>(local);
    std::uintptr_t remote_address = 0;
    unsigned initial = 0;
    unsigned remote_remainder = 0;
    std::thread worker([&] {
        auto* remote = static_cast<unsigned char*>(dlsym(library, "payload"));
        if (remote) {
            initial = *remote;
            remote_address = reinterpret_cast<std::uintptr_t>(remote);
            remote_remainder = remote_address % 64;
            *remote = 29;
        }
    });
    worker.join();
    if (!remote_address) return 97;
    std::printf("%u %lu %lu %u %u %u\n",
        unsigned(local_address != remote_address), extent(),
        local_address % 64, initial,
        unsigned(*local), remote_remainder);
    dlclose(library);
}
"""

_LINKED = r"""
#include "api.h"
#include <cstdio>
#include <dlfcn.h>

int main() {
    void* library = dlopen("./libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return 98;
    void* dynamic = dlsym(library, "payload");
    if (!dynamic) return 99;
    std::printf("%d\n", int(static_cast<void*>(&payload[0]) == dynamic));
    dlclose(library);
}
"""


def _readelf(path: Path, option: str) -> list[list[str]]:
    output = subprocess.check_output(
        ["readelf", option, "--wide", path], text=True, timeout=30
    )
    return [line.split() for line in output.splitlines() if line.strip()]


def _provider(
    folder: Path,
    profile: Storage,
    compiler: str,
    *,
    control: bool = False,
    placement_control: bool = False,
) -> dict[str, Any]:
    fence = folder.with_suffix(".cpp")
    fence_source = (
        _FENCE.replace("tls_fence[16]", "tls_fence[64]")
        if placement_control
        else _FENCE
    )
    fence.write_text(fence_source, encoding="utf-8")
    storage = "thread_local " if profile.tls else ""
    align = f"alignas({profile.alignment})"
    array = f"unsigned char payload[{profile.extent}]"
    header = f'extern "C" {{\n{align} extern {storage}{array};\nunsigned long payload_extent();\n}}\n'
    extent = (
        "volatile unsigned long size = sizeof(payload); return size;"
        if control
        else ("return sizeof(payload);")
    )
    implementation = (
        f'#include "api.h"\nextern "C" {{\n{align} {storage}{array} = {{17}};\n'
        f"unsigned long payload_extent() {{ {extent} }}\n}}\n"
    )
    build = _build(
        folder,
        Source(header, implementation, is_cxx=True),
        compiler=compiler,
        extra_flags=(str(fence),),
    )
    library = folder / "libpilot.so"
    [segment] = [
        row for row in _readelf(library, "--program-headers") if row[0] == "TLS"
    ]
    [symbol] = [
        row
        for row in _readelf(library, "--dyn-syms")
        if len(row) == 8 and row[-1] == "payload"
    ]
    segment_alignment = int(segment[-1], 16)
    address = int(symbol[1], 16)
    native = (symbol[3], int(symbol[2]), address % 64, segment_alignment)
    expected = (
        "TLS" if profile.tls else "OBJECT",
        profile.extent,
        0 if placement_control else profile.observations[2],
        64,
    )
    if native != expected or symbol[4:6] != ["GLOBAL", "DEFAULT"]:
        raise ValueError(
            f"{folder}: ELF storage evidence {native}, expected {expected}"
        )
    return {
        **build,
        "symbol_type": symbol[3],
        "symbol_size": int(symbol[2]),
        "symbol_value": address,
        "tls_segment_alignment": segment_alignment,
    }


def _compare(
    old: Path,
    candidate: Path,
    output: Path,
    profile: Storage,
    *,
    placement_only: bool = False,
) -> dict[str, Any]:
    levels = {}
    for headers, label in ((False, "L0"), (True, "L2")):
        expected = (
            set() if headers and placement_only else profile.findings(headers=headers)
        )
        confirmed = bool(expected - {"exported_object_alignment_reduced"})
        report = compare_stripped_cxx(
            old,
            candidate,
            output,
            headers=headers,
            expected=4 if confirmed else (0 if headers else 1),
            unconfirmed_kinds=tuple(expected),
        )
        findings = report["changes"]
        verdict = (
            "BREAKING" if confirmed else ("NO_CHANGE" if headers else "UNCONFIRMED")
        )
        if (
            report["verdict"] != verdict
            or {finding["kind"] for finding in findings} != expected
            or any(finding["symbol"] != "payload" for finding in findings)
        ):
            raise ValueError(
                f"{candidate}/{label}: unexpected {report['verdict']}, {findings}"
            )
        levels[label] = {"verdict": verdict, "diagnostics": findings}
    return levels


def replay(root: Path, *, compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    released = _provider(old, RELEASED, compiler)
    # Compile once against the released declaration and audit the actual
    # initial-exec relocation emitted for the directly linked client.
    client = compile_frozen_client(
        old, "old-client", _CLIENT, extra_flags=("-pthread", "-ldl")
    )
    linked = compile_frozen_client(
        old,
        "old-tls-reference",
        _LINKED,
        extra_flags=("-ftls-model=initial-exec", "-ldl"),
    )
    if not any(
        "R_X86_64_TPOFF64" in row and "payload" in row
        for row in _readelf(linked, "--relocs")
    ):
        raise ValueError(f"{linked}: no initial-exec relocation for payload")
    if observe_frozen_client(client, old) != (1, 64, 0, 17, 31, 0):
        raise ValueError(f"{client}: released reference trace differs")
    if observe_frozen_client(linked, old) != (1,):
        raise ValueError(f"{linked}: released relocation differs from lookup")

    rows = {}
    for profile in PROFILES:
        candidate = root / profile.name
        elf = _provider(candidate, profile, compiler, control=profile == RELEASED)
        if profile == RELEASED and elf["elf_sha256"] == released["elf_sha256"]:
            raise ValueError("compatible control must have distinct code")
        trace = observe_frozen_client(client, candidate)
        kind, size, remainder = profile.observations
        expected = (
            kind,
            size,
            remainder,
            17 if profile.tls else 31,
            31 if profile.tls else 29,
            remainder,
        )
        if trace != expected:
            raise ValueError(
                f"{candidate}: old-client trace {trace}, expected {expected}"
            )
        # Directly linked TLS clients run only where the symbol retains its
        # TLS type. The dynamic-lookup client safely exercises the other type.
        relocation = observe_frozen_client(linked, candidate) if profile.tls else None
        if profile.tls and relocation != (1,):
            raise ValueError(f"{candidate}: direct TLS relocation differs from lookup")
        rows[profile.name] = {
            "elf": elf,
            "old_client": trace,
            "old_tls_relocation": relocation,
            **_compare(old, candidate, candidate, profile),
        }
    placement = Storage(True, 64, 16)
    placement_old = root / "placement-released"
    placement_elf = _provider(
        placement_old, placement, compiler, placement_control=True
    )
    placement_trace = observe_frozen_client(client, placement_old)
    if placement_trace != (1, 64, 0, 17, 31, 0):
        raise ValueError(
            f"{placement_old}: unexpected old-client trace {placement_trace}"
        )
    observed = _compare(
        placement_old,
        root / placement.name,
        placement_old,
        placement,
        placement_only=True,
    )
    if observed["L0"] != rows[placement.name]["L0"]:
        raise ValueError(
            "L0 distinguishes the placement-only and declared alignment changes"
        )
    return {
        "placement_control": {
            "elf": placement_elf,
            "old_client_before": placement_trace,
            "old_client_after": rows[placement.name]["old_client"],
            **observed,
        },
        "frozen_client_sha256": sha256(client.read_bytes()).hexdigest(),
        "linked_client_sha256": sha256(linked.read_bytes()).hexdigest(),
        "released": released,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = json.dumps(replay(args.build, compiler=args.compiler), indent=2)
    if args.report:
        args.report.write_text(report + "\n", encoding="utf-8")
    else:
        print(report)


if __name__ == "__main__":
    main()
