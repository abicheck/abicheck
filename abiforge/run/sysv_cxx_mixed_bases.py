# SPDX-License-Identifier: Apache-2.0
"""Replay a mixed empty and data-bearing base swap with an old client."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_mixed_bases import PROFILES, SHAPE, Profile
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
void capture(const Layout& x, unsigned* result) {
    const auto address = reinterpret_cast<std::uintptr_t>(&x);
    result[0] = sizeof(Layout);
    result[1] = alignof(Layout);
    result[2] = reinterpret_cast<std::uintptr_t>(static_cast<const Carrier*>(&x)) - address;
    result[3] = reinterpret_cast<std::uintptr_t>(static_cast<const Empty*>(&x)) - address;
    result[4] = reinterpret_cast<std::uintptr_t>(&x.tail) - address;
}
}
"""
_PROVIDER = """
const Layout& current() {
    static Layout object;
    REVISION
    return object;
}

void geometry(const Layout& object, unsigned* output) {
    capture(object, output);
}
"""
_CLIENT = r"""
#include <cstdio>

int main() {
    const Layout& object = current();
    unsigned old[5], provider[5];
    capture(object, old);
    geometry(object, provider);
    for (unsigned value : old) std::printf("%u ", value);
    for (unsigned value : provider) std::printf("%u ", value);
    std::puts("");
}
"""


def _provider(
    directory: Path, compiler: str, profile: Profile, *, release: bool = False
) -> dict[str, Any]:
    empty_parent = "Tag" if profile.shared else "Other"
    inheritance = "Empty, Carrier" if profile.swapped else "Carrier, Empty"
    header = (
        "struct Tag {};\nstruct Other {};\n"
        "struct Carrier : Tag { int value; };\n"
        f"struct Empty : {empty_parent} {{}};\n"
        f"struct alignas(16) Layout : {inheritance} {{\n"
        "    int tail;\n    Layout() : tail(0) {}\n};\n"
        "const Layout& current();\n"
        "void geometry(const Layout&, unsigned*);\n"
    )
    body = (
        "object.tail = 73;"
        if release
        else "volatile int value = 73; object.tail = value;"
    )
    return _build(
        directory,
        Source(header, _GEOMETRY + _PROVIDER.replace("REVISION", body), is_cxx=True),
        compiler=compiler,
    )


def _observe(client: Path, directory: Path, profile: Profile) -> tuple[int, ...]:
    baseline = Profile(profile.shared, False)
    expected = (*SHAPE, *baseline.offsets, *SHAPE, *profile.offsets)
    trace = observe_frozen_client(client, directory)
    if trace != expected:
        raise ValueError(f"{directory}: expected {expected}, observed {trace}")
    return trace


def _comparisons(
    old: Path, new: Path, profile: Profile, frontend: str
) -> dict[str, Any]:
    broken = profile.shared and profile.swapped
    l0 = compare_stripped_cxx(old, new, new, headers=False, expected=1)
    l2 = compare_stripped_cxx(
        old,
        new,
        new,
        headers=True,
        expected=4 if broken else 0,
        header_frontend=frontend,
    )
    actual = {side: l2["input_provenance"][side]["frontend"] for side in ("old", "new")}
    if set(actual.values()) != {frontend}:
        raise ValueError(f"{new}: requested {frontend}, observed {actual}")
    changes = l2["changes"]
    measured = {
        (item["kind"], item["old_value"], item["new_value"])
        for item in changes
        if item["kind"] in {"base_class_offset_changed", "type_field_offset_changed"}
    }
    expected = (
        {
            ("base_class_offset_changed", "0", "32"),
            ("base_class_offset_changed", "32", "0"),
            ("type_field_offset_changed", "32", "64"),
        }
        if broken
        else set()
    )
    if measured != expected or l0["changes"] or (not profile.swapped and changes):
        raise ValueError(f"{new}: unexpected layout reports {changes}")
    order = [item for item in changes if item["kind"] == "base_class_position_changed"]
    verdict = (
        "BREAKING" if broken else ("COMPATIBLE" if profile.swapped else "NO_CHANGE")
    )
    description = "Base class order changed: Layout."
    if profile.swapped and not broken:
        description += (
            " Every member and every base a client can use keeps its offset,"
            " so existing binaries are unaffected."
        )
    if (
        l2["verdict"] != verdict
        or len(order) != int(profile.swapped)
        or any(
            item["symbol"] != "Layout"
            or item["description"] != description
            or item["old_value"] != "['Carrier', 'Empty']"
            or item["new_value"] != "['Empty', 'Carrier']"
            or item["compatibility_decision"] != verdict
            for item in order
        )
    ):
        raise ValueError(f"{new}: unexpected order evidence {l2['verdict']}, {order}")
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {"verdict": l2["verdict"], "diagnostics": changes, "frontends": actual},
    }


def replay(root: Path, *, compiler: str, frontend: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    rows = {}
    frozen = {}
    for shared in (True, False):
        reference = Profile(shared, False)
        old = root / f"{reference.family}-release"
        release = _provider(old, compiler, reference, release=True)
        client = compile_frozen_client(old, "frozen", _GEOMETRY + _CLIENT)
        digest = sha256(client.read_bytes()).hexdigest()
        frozen[reference.family] = digest
        released = _observe(client, old, reference)
        for profile in (p for p in PROFILES if p.shared == shared):
            candidate = root / profile.name
            built = _provider(candidate, compiler, profile)
            if built["elf_sha256"] == release["elf_sha256"]:
                raise ValueError(f"{candidate}: expected revised code")
            trace = _observe(client, candidate, profile)
            rows[profile.name] = {
                "provider": built,
                "released": released,
                "trace": trace,
                "compatible": released == trace,
                **_comparisons(old, candidate, profile, frontend),
            }
        if sha256(client.read_bytes()).hexdigest() != digest:
            raise ValueError("frozen mixed-base client changed")
    return {"compiler": compiler, "frontend": frontend, "frozen": frozen, "rows": rows}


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
