# SPDX-License-Identifier: Apache-2.0
"""Audit empty member address identity on Linux x86-64 with frozen clients."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_empty_members import GEOMETRY, PROFILES, Profile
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

int main() {
    const Layout& object = current();
    unsigned shape[3];
    geometry(object, shape);
    const auto base = reinterpret_cast<std::uintptr_t>(&object);
    const auto payload = reinterpret_cast<std::uintptr_t>(&object.payload) - base;
    const auto left = reinterpret_cast<std::uintptr_t>(&object.left) - base;
    std::printf("%zu %zu %zu %u %u %u %zu %u",
                sizeof(Layout), alignof(Layout), payload, shape[0], shape[1], shape[2],
                left, member_offset(object, 0));
    RIGHT_QUERY
    std::printf("\n");
}
"""

_PROVIDER = r"""
#include "api.h"
#include <cstdint>

const Layout& current() {
    static Layout object{};
    REVISION
    return object;
}

void geometry(const Layout& object, unsigned* output) {
    output[0] = sizeof(Layout);
    output[1] = alignof(Layout);
    output[2] = reinterpret_cast<std::uintptr_t>(&object.payload)
              - reinterpret_cast<std::uintptr_t>(&object);
}

unsigned member_offset(const Layout& object, unsigned index) {
    const auto base = reinterpret_cast<std::uintptr_t>(&object);
    if (index == 0)
        return reinterpret_cast<std::uintptr_t>(&object.left) - base;
    return reinterpret_cast<std::uintptr_t>(&object.right) - base;
}
"""

_DESIGNATED = (
    '#include "api.h"\nLayout init() { return {.left={}, .right={}, .payload=37}; }\n'
)


def _build_provider(
    folder: Path, compiler: str, profile: Profile, *, release: bool = False
) -> dict[str, Any]:
    members = [
        "    [[no_unique_address]] Tag left;\n",
        f"    [[no_unique_address]] {'Tag' if profile.repeated else 'Other'} right;\n",
    ]
    if profile.swapped:
        members.reverse()
    header = (
        "struct Tag {};\nstruct Other {};\nstruct Layout {\n"
        + "".join(members)
        + "    int payload;\n};\n"
        "const Layout& current();\n"
        "void geometry(const Layout&, unsigned*);\n"
        "unsigned member_offset(const Layout&, unsigned);\n"
    )
    revision = (
        "object.payload = 73;"
        if release
        else "volatile int value = 73; object.payload = value;"
    )
    return _build(
        folder,
        Source(header, _PROVIDER.replace("REVISION", revision), is_cxx=True),
        compiler=compiler,
        extra_flags=("-std=c++20",),
    )


def _observe(
    client: Path, directory: Path, profile: Profile, *, audit: bool
) -> tuple[int, ...]:
    old = Profile(profile.repeated, False)
    expected: tuple[int, ...] = (
        *GEOMETRY,
        *GEOMETRY,
        old.offsets[0],
        profile.offsets[0],
    )
    if audit:
        expected += (old.offsets[1], profile.offsets[1])
    seen = observe_frozen_client(client, directory)
    if seen != expected:
        raise ValueError(
            f"{directory}: empty member trace is {seen}, expected {expected}"
        )
    return seen


def _compare(old: Path, new: Path, profile: Profile, frontend: str) -> dict[str, Any]:
    l0 = compare_stripped_cxx(old, new, new, headers=False, expected=1)
    expected_exit = 4 if profile.broken else (2 if profile.swapped else 0)
    l2 = compare_stripped_cxx(
        old,
        new,
        new,
        headers=True,
        expected=expected_exit,
        standard="c++20",
        header_frontend=frontend,
    )
    actual_frontends = {
        side: l2["input_provenance"][side]["frontend"] for side in ("old", "new")
    }
    if set(actual_frontends.values()) != {frontend}:
        raise ValueError(f"{new}: requested {frontend}, observed {actual_frontends}")
    changes = l2["changes"]
    expected: set[tuple[str, str, str, str]] = set()
    verdict = "NO_CHANGE"
    if profile.broken:
        verdict = "BREAKING"
        expected = {
            ("type_field_offset_changed", "Layout", "0", "8"),
            ("type_field_offset_changed", "Layout", "8", "0"),
        }
    elif profile.swapped:
        verdict = "API_BREAK"
        expected = {
            (
                "aggregate_designator_order_changed",
                "Layout",
                "left, right, payload",
                "right, left, payload",
            )
        }
    actual = {
        (item["kind"], item["symbol"], item["old_value"], item["new_value"])
        for item in changes
    }
    if profile.broken and {item["description"] for item in changes} != {
        "Field offset changed: Layout::left (0 → 8 bits)",
        "Field offset changed: Layout::right (8 → 0 bits)",
    }:
        raise ValueError(
            f"{new}: field identity was lost in offset diagnostics {changes}"
        )
    if (
        l0["changes"]
        or l2["verdict"] != verdict
        or actual != expected
        or len(actual) != len(changes)
    ):
        raise ValueError(f"{new}: unexpected comparison evidence {changes}")
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {
            "verdict": l2["verdict"],
            "diagnostics": changes,
            "frontends": actual_frontends,
        },
    }


def _compile_designated(
    directory: Path, compiler: str, *, accepted: bool
) -> dict[str, Any]:
    run = subprocess.run(
        [
            compiler,
            "-I.",
            "-x",
            "c++",
            "-std=c++20",
            "-pedantic-errors",
            "-Werror",
            "-fsyntax-only",
            "-",
        ],
        cwd=directory,
        input=_DESIGNATED,
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        capture_output=True,
        timeout=30,
    )
    if (run.returncode == 0) != accepted or (
        not accepted
        and not all(token in run.stderr.lower() for token in ("designator", "order"))
    ):
        raise ValueError(f"{directory}: unexpected C++20 initializer result {run}")
    return {"accepted": accepted, "diagnostic": run.stderr}


def replay(
    root: Path, *, compiler: str, frontend: str, audit: bool = True
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    rows = {}
    frozen = {}
    for repeated in (True, False):
        baseline = Profile(repeated, False)
        old = root / f"{baseline.family}-release"
        released = _build_provider(old, compiler, baseline, release=True)
        reduced = compile_frozen_client(
            old,
            "client-left",
            _CLIENT.replace("RIGHT_QUERY", ""),
            extra_flags=("-std=c++20",),
        )
        full = (
            compile_frozen_client(
                old,
                "client-both",
                _CLIENT.replace(
                    "RIGHT_QUERY",
                    'std::printf(" %zu %u", reinterpret_cast<std::uintptr_t>(&object.right)'
                    " - base, member_offset(object, 1));",
                ),
                extra_flags=("-std=c++20",),
            )
            if audit
            else None
        )
        digests = {
            p: sha256(p.read_bytes()).hexdigest()
            for p in (reduced, full)
            if p is not None
        }
        frozen[baseline.family] = {p.name: digest for p, digest in digests.items()}
        old_trace = _observe(reduced, old, baseline, audit=False)
        full_old = (
            _observe(full, old, baseline, audit=True) if full is not None else None
        )
        _compile_designated(old, compiler, accepted=True)
        for profile in (p for p in PROFILES if p.repeated == repeated):
            new = root / profile.name
            artifact = _build_provider(new, compiler, profile)
            if artifact["elf_sha256"] == released["elf_sha256"]:
                raise ValueError(f"{new}: expected revised code")
            trace = _observe(reduced, new, profile, audit=False)
            full_trace = (
                _observe(full, new, profile, audit=True) if full is not None else None
            )
            if (trace != old_trace) != profile.broken or (
                full is not None and (full_trace != full_old) != profile.broken
            ):
                raise ValueError(
                    f"{new}: old-client compatibility classification diverged"
                )
            rows[profile.name] = {
                "provider": artifact,
                "old": old_trace,
                "trace": trace,
                "full": full_trace,
                "compatible": not profile.broken,
                "designated_initializer": _compile_designated(
                    new, compiler, accepted=not profile.swapped
                ),
                **_compare(old, new, profile, frontend),
            }
        if any(
            sha256(p.read_bytes()).hexdigest() != digest
            for p, digest in digests.items()
        ):
            raise ValueError("a frozen empty-member client changed during replay")
    return {
        "frontend": frontend,
        "compiler": compiler,
        "audit": audit,
        "frozen": frozen,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--frontend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build,
        compiler=args.compiler,
        frontend=args.frontend,
        audit=not args.compact,
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
