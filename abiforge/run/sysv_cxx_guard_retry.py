# SPDX-License-Identifier: Apache-2.0
"""Replay exceptions from a frozen client's function-local static initializer."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_retry import PROFILES, REPRESENTATIVES, Profile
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

namespace {
volatile bool seal_failure = SEAL_FAILURE;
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
#include <cstdio>
#include <cstring>

namespace {
bool throw_first;
int attempts;
struct FirstFailure {};

int initialize() {
    ++attempts;
    if (throw_first && attempts == 1) throw FirstFailure{};
    return 73;
}
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    throw_first = std::strcmp(argv[1], "throws") == 0;
    if (!throw_first && std::strcmp(argv[1], "succeeds") != 0) return 2;
    int first = cached(initialize);
    int second = cached(initialize);
    int third = cached(initialize);
    std::printf("%d %d %d %d\n", first, second, third, attempts);
}
"""

_GUARD_IMPORTS = {"__cxa_guard_acquire", "__cxa_guard_abort", "__cxa_guard_release"}


def _provider(
    directory: Path, compiler: str, *, seals: bool, release: bool = False
) -> dict[str, Any]:
    source = _PROVIDER.replace("SEAL_FAILURE", "true" if seals else "false").replace(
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
    trace = observe_frozen_client(
        client, provider, "throws" if profile.throws else "succeeds"
    )
    if trace != profile.trace:
        raise ValueError(
            f"{provider}/{profile.name}: observed {trace}, expected {profile.trace}"
        )
    return trace


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _provider(old, compiler, seals=False, release=True)
    client = compile_frozen_client(old, "frozen", _CLIENT)
    client.with_suffix(".cpp").rename(root / "frozen.cpp")
    digest = sha256(client.read_bytes()).hexdigest()
    reference = {
        throws: _observe(client, old, Profile(False, throws))
        for throws in (False, True)
    }
    providers = {}
    for seals, name in ((False, "retry"), (True, "seal")):
        new = root / name
        elf = _provider(new, compiler, seals=seals)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(f"{new}: expected revised code and stable guard imports")
        providers[name] = {"elf": elf, **compare_unchanged_guard_evidence(old, new)}

    for level in ("L0", "L2", "L4+L5"):
        if providers["retry"][level] != providers["seal"][level]:
            raise ValueError(f"{level}: checker distinguished the two guard policies")

    rows = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        name = "seal" if profile.seals else "retry"
        trace = _observe(client, root / name, profile)
        rows[profile.name] = {
            "provider": name,
            "trace": trace,
            "compatible": trace == reference[profile.throws],
        }
    for profile in PROFILES:
        if profile.name not in rows:
            continue
        row = rows[profile.name]
        representative = rows[profile.representative.name]
        if row["trace"] != representative["trace"]:
            raise ValueError(f"{profile.name}: representative lost the measured trace")
    if digest != sha256(client.read_bytes()).hexdigest():
        raise ValueError("frozen guard client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "frozen_sha256": digest,
        "glibc": native_glibc_version(),
        "release": released,
        "release_traces": {"succeeds": reference[False], "throws": reference[True]},
        "trace_columns": ["first", "second", "third", "initializer_attempts"],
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
