# SPDX-License-Identifier: Apache-2.0
"""Check frozen C++ clients of fixed-size records that can reuse tail padding."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tail_padding import PROFILES, RELEASED, SHAPE, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstdint>
#include <cstdio>

template<class Record>
void observe(const Record& r, void (*geometry)(const Record&, unsigned*)) {
    unsigned facts[3];
    geometry(r, facts);
    const auto offset = reinterpret_cast<std::uintptr_t>(&r.payload)
                      - reinterpret_cast<std::uintptr_t>(&r);
    std::printf("%zu %zu %zu %u %u %u\n",
                sizeof(Record), alignof(Record), offset,
                facts[0], facts[1], facts[2]);
}

int main() {
    observe(base_record(), base_geometry);
    observe(member_record(), member_geometry);
}
"""

_PROVIDER = r"""
#include "api.h"
#include <cstdint>

namespace {
template<class Record>
void geometry(const Record& r, unsigned* facts) {
    facts[0] = sizeof(Record);
    facts[1] = alignof(Record);
    facts[2] = reinterpret_cast<std::uintptr_t>(&r.payload)
             - reinterpret_cast<std::uintptr_t>(&r);
}
}

const ViaBase& base_record() {
    static ViaBase record{};
    CONTROL
    return record;
}

const ViaMember& member_record() {
    static ViaMember record{};
    return record;
}

void base_geometry(const ViaBase& record, unsigned* facts) {
    geometry(record, facts);
}

void member_geometry(const ViaMember& record, unsigned* facts) {
    geometry(record, facts);
}
"""


def _provider(
    directory: Path, compiler: str, profile: Profile, *, released: bool = False
) -> dict[str, Any]:
    constructor = " BasePrefix() : tag{} {}" if profile.base_reuses else ""
    member_attr = "[[no_unique_address]] " if profile.member_reuses else ""
    header = (
        f"struct alignas(8) BasePrefix {{ unsigned char tag;{constructor} }};\n"
        "struct alignas(8) MemberPrefix { unsigned char tag; MemberPrefix() : tag{} {} };\n"
        "struct alignas(16) ViaBase : BasePrefix { unsigned char payload; };\n"
        f"struct alignas(16) ViaMember {{ {member_attr}MemberPrefix prefix; unsigned char payload; }};\n"
        "const ViaBase& base_record();\n"
        "const ViaMember& member_record();\n"
        "void base_geometry(const ViaBase&, unsigned*);\n"
        "void member_geometry(const ViaMember&, unsigned*);\n"
    )
    control = (
        "record.payload = 71;"
        if released
        else "volatile unsigned char value = 71; record.payload = value;"
    )
    return _build(
        directory,
        Source(header, _PROVIDER.replace("CONTROL", control), is_cxx=True),
        compiler=compiler,
        extra_flags=("-std=c++20",),
    )


def _observe(client: Path, directory: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, directory)
    expected = (
        *SHAPE,
        1,
        *SHAPE,
        profile.base_offset,
        *SHAPE,
        1,
        *SHAPE,
        profile.member_offset,
    )
    if trace != expected:
        raise ValueError(f"{directory}: got {trace}, expected {expected}")
    return trace


def _compares(
    old: Path, candidate: Path, profile: Profile, frontend: str
) -> dict[str, Any]:
    l0 = compare_stripped_cxx(old, candidate, candidate, headers=False, expected=1)
    l2 = compare_stripped_cxx(
        old,
        candidate,
        candidate,
        headers=True,
        expected=0 if profile == RELEASED else 4,
        header_frontend=frontend,
        standard="c++20",
    )
    actual_frontends = {
        side: l2["input_provenance"][side]["frontend"] for side in ("old", "new")
    }
    if set(actual_frontends.values()) != {frontend}:
        raise ValueError(
            f"{candidate}: requested {frontend}, observed {actual_frontends}"
        )
    expected = {
        (record, "8", "64")
        for record, after in (
            ("ViaBase", profile.base_offset),
            ("ViaMember", profile.member_offset),
        )
        if after != 1
    }
    measured = {
        (change["symbol"], change["old_value"], change["new_value"])
        for change in l2["changes"]
        if change["kind"] == "type_field_offset_changed"
    }
    if (
        measured != expected
        or l0["changes"]
        or l2["verdict"] != ("NO_CHANGE" if profile == RELEASED else "BREAKING")
        or (profile == RELEASED and l2["changes"])
    ):
        raise ValueError(f"{candidate}: unexpected layout findings {l2['changes']}")
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {
            "verdict": l2["verdict"],
            "diagnostics": l2["changes"],
            "frontends": actual_frontends,
        },
    }


def replay(root: Path, *, compiler: str, frontend: str = "clang") -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _provider(old, compiler, RELEASED, released=True)
    client = compile_frozen_client(old, "frozen", _CLIENT, extra_flags=("-std=c++20",))
    digest = sha256(client.read_bytes()).hexdigest()
    initial = _observe(client, old, RELEASED)
    rows: dict[str, dict[str, Any]] = {}
    for profile in PROFILES:
        candidate = root / profile.name
        artifact = _provider(candidate, compiler, profile)
        if artifact["elf_sha256"] == release["elf_sha256"]:
            raise ValueError(f"{candidate}: expected revised code")
        trace = _observe(client, candidate, profile)
        rows[profile.name] = {
            "elf": artifact,
            "trace": trace,
            "compatible": trace == initial,
            **_compares(old, candidate, profile, frontend),
        }
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen tail-padding client changed during replay")
    return {
        "release": release,
        "frozen_sha256": digest,
        "frontend": frontend,
        "baseline": initial,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--frontend", choices=("clang", "castxml"), default="clang")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler, frontend=args.frontend)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
