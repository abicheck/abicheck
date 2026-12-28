# SPDX-License-Identifier: Apache-2.0
"""Audit propagation of C++ tail padding through two levels of containment."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_nested_padding import PROFILES, RECORDS, RELEASED, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_GEOMETRY = r"""
#include "api.h"
#include <cstdint>

namespace {
template<class T>
void measure(const T& object, unsigned char T::* field, unsigned* output) {
    output[0] = sizeof(T);
    output[1] = alignof(T);
    output[2] = reinterpret_cast<std::uintptr_t>(&(object.*field))
              - reinterpret_cast<std::uintptr_t>(&object);
}

void capture(unsigned* out) {
    measure(middle(), &Middle::payload, out);
    measure(outer_base(), &OuterBase::tail, out + 3);
    measure(outer_member(), &OuterMember::tail, out + 6);
}
}
"""

_PROVIDER = """
const Middle& middle() {
    static constinit Middle object{};
    REVISION
    return object;
}

const OuterBase& outer_base() {
    static constinit OuterBase object{};
    return object;
}

const OuterMember& outer_member() {
    static constinit OuterMember object{};
    return object;
}

void provider_geometry(unsigned* out) { capture(out); }
"""

_CLIENT = r"""
#include <cstdio>

int main() {
    unsigned old[9], replacement[9];
    capture(old);
    provider_geometry(replacement);
    for (unsigned value : old) std::printf("%u ", value);
    for (unsigned value : replacement) std::printf("%u ", value);
    std::puts("");
}
"""


def _provider(
    folder: Path, compiler: str, profile: Profile, *, release: bool = False
) -> dict[str, Any]:
    ctor = " constexpr Prefix() : tag{} {}" if profile.prefix_reuses else ""
    attribute = "[[no_unique_address]] " if profile.member_overlaps else ""
    header = (
        f"struct alignas(8) Prefix {{ unsigned char tag;{ctor} }};\n"
        "struct alignas(16) Middle : Prefix { unsigned char payload; };\n"
        "struct alignas(32) OuterBase : Middle { unsigned char tail; };\n"
        f"struct alignas(32) OuterMember {{ {attribute}Middle prefix; unsigned char tail; }};\n"
        "const Middle& middle();\n"
        "const OuterBase& outer_base();\n"
        "const OuterMember& outer_member();\n"
        "void provider_geometry(unsigned*);\n"
    )
    body = (
        "object.payload = 73;"
        if release
        else "volatile unsigned char value = 73; object.payload = value;"
    )
    return _build(
        folder,
        Source(header, _GEOMETRY + _PROVIDER.replace("REVISION", body), is_cxx=True),
        compiler=compiler,
        extra_flags=("-std=c++20",),
    )


def _observe(client: Path, folder: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, folder)
    expected = (*RELEASED.geometry, *profile.geometry)
    if trace != expected:
        raise ValueError(f"{folder}: observed layout {trace}, expected {expected}")
    return trace


def _compare(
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
    frontends = {
        side: l2["input_provenance"][side]["frontend"] for side in ("old", "new")
    }
    if set(frontends.values()) != {frontend}:
        raise ValueError(f"{candidate}: requested {frontend}, observed {frontends}")
    expected = {
        (record, str(before * 8), str(after * 8))
        for record, before, after in zip(
            RECORDS, RELEASED.offsets, profile.offsets, strict=True
        )
        if before != after
    }
    changes = l2["changes"]
    moves = [item for item in changes if item["kind"] == "type_field_offset_changed"]
    actual = {(item["symbol"], item["old_value"], item["new_value"]) for item in moves}
    if (
        l0["changes"]
        or actual != expected
        or len(moves) != len(expected)
        or l2["verdict"] != ("NO_CHANGE" if profile == RELEASED else "BREAKING")
        or (profile == RELEASED and changes)
    ):
        raise ValueError(f"{candidate}: unexpected diagnostic report {changes}")
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {
            "verdict": l2["verdict"],
            "diagnostics": changes,
            "frontends": frontends,
        },
    }


def replay(root: Path, *, compiler: str, frontend: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _provider(old, compiler, RELEASED, release=True)
    client = compile_frozen_client(
        old, "frozen", _GEOMETRY + _CLIENT, extra_flags=("-std=c++20",)
    )
    digest = sha256(client.read_bytes()).hexdigest()
    baseline = _observe(client, old, RELEASED)
    rows = {}
    for profile in PROFILES:
        candidate = root / profile.name
        provider = _provider(candidate, compiler, profile)
        if provider["elf_sha256"] == release["elf_sha256"]:
            raise ValueError(f"{candidate}: expected revised code")
        trace = _observe(client, candidate, profile)
        rows[profile.name] = {
            "provider": provider,
            "trace": trace,
            "compatible": trace == baseline,
            **_compare(old, candidate, profile, frontend),
        }
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen nested-padding client changed")
    return {
        "compiler": compiler,
        "frontend": frontend,
        "frozen_sha256": digest,
        "records": RECORDS,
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
