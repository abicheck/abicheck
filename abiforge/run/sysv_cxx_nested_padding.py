# SPDX-License-Identifier: Apache-2.0
"""Audit propagation of C++ tail padding through two levels of containment."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER, snapshot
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

_CHAINS = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/sysv_cxx_nested_padding_chains.csv"
)
MIXED_CHAINS = _CHAINS.with_name("sysv_cxx_mixed_alignment.csv")


def _chain_types(
    prefix: str, extent: int, alignment: int, steps: list[tuple[str, int, int]]
) -> list[str]:
    seed = f"{prefix}0"
    declarations = [
        f"struct alignas({alignment}) {seed} {{ unsigned char tag[{extent}]{{}}; constexpr {seed}() {{}} }};"
    ]
    for i, (mode, field_alignment, field_size) in enumerate(steps, 1):
        name, inner = f"{prefix}{i}", f"{prefix}{i - 1}"
        base = f" : {inner}" if mode == "base" else ""
        member = ""
        if mode == "overlap":
            member = f"[[no_unique_address]] {inner} inner;"
        elif mode == "ordinary":
            member = f"{inner} inner;"
        elif mode != "base":
            raise ValueError(f"unknown containment mode {mode!r}")
        field = "marker" if field_size == 1 else f"marker[{field_size}]"
        declarations.append(
            f"struct {name}{base} {{ {member} alignas({field_alignment}) unsigned char {field}{{}};"
            f" constexpr {name}() {{}} }};"
        )
    return declarations


def _observe_chains(
    root: Path, compiler: str, cases: list[tuple[int, int, list[tuple[str, int, int]]]]
) -> list[list[str]]:
    root.mkdir()
    source = root / "chains.cpp"
    executable = root / "chains"
    program = [
        "#include <cstdio>",
        "#include <cstdint>",
        "template<class T> void measure() {",
        "  T object{};",
        "  auto offset = reinterpret_cast<std::uintptr_t>(&object.marker)"
        " - reinterpret_cast<std::uintptr_t>(&object);",
        '  std::printf("%zu:%zu:%zu ", static_cast<std::size_t>(offset), sizeof(T), alignof(T));',
        "}",
    ]
    calls = []
    for i, (extent, alignment, steps) in enumerate(cases):
        prefix = f"Chain{i}Layer"
        program.extend(_chain_types(prefix, extent, alignment, steps))
        calls.extend(f"measure<{prefix}{j}>();" for j in range(1, len(steps) + 1))
        calls.append('std::puts("");')
    source.write_text(
        "\n".join((*program, "int main() {", *calls, "}")), encoding="utf-8"
    )
    subprocess.run(
        [compiler, "-std=c++20", "-O1", source, "-o", executable],
        check=True,
        timeout=180,
    )
    output = subprocess.check_output([executable.resolve()], text=True, timeout=20)
    return [line.split() for line in output.splitlines()]


def replay_chains(root: Path, compiler: str) -> dict[str, int]:
    """Observe the uniform-alignment table and its compositions in native types."""
    with _CHAINS.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    actual = _observe_chains(
        root,
        compiler,
        [
            (int(extent), 8, [(mode, 1, 1) for mode in modes.split("+")])
            for extent, modes, _ in rows
        ],
    )
    observations = 0
    relative = {}
    for (extent, modes, expected), placements in zip(rows, actual, strict=True):
        if placements != [f"{item}:8" for item in expected.split("+")]:
            raise ValueError(
                f"{compiler}, extent {extent}, {modes}: {placements!r}, expected {expected}"
            )
        observations += len(placements)
        if len(placements) == 1:
            offset, size, _ = map(int, placements[0].split(":"))
            relative[extent, modes] = offset - int(extent), size - int(extent)
    basis_path = _CHAINS.with_name("sysv_cxx_nested_padding_basis.csv")
    with basis_path.open(encoding="utf-8", newline="") as stream:
        basis = {
            (extent, mode): (int(offset), int(size))
            for extent, mode, offset, size in csv.reader(stream)
        }
    keys = set(basis.values())
    if (
        any(relative.get(row) != trace for row, trace in basis.items())
        or len(basis) != len(keys)
        or keys != set(relative.values())
    ):
        raise ValueError(
            f"{compiler}: observations disagree with the Lean relative basis"
        )
    return {
        "chains": len(rows),
        "placement_checks": observations,
        "relative_basis": len(basis),
    }


def _aligned_steps(schedule: str) -> list[tuple[str, int, int]]:
    return [
        (mode, int(alignment), int(size))
        for mode, alignment, size in (step.split(":") for step in schedule.split("+"))
    ]


def replay_mixed_chains(root: Path, compiler: str) -> dict[str, int]:
    """Verify each alignment pair's full local period and the deeper chains."""
    with MIXED_CHAINS.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    cases = [
        (int(extent), int(alignment), _aligned_steps(steps))
        for extent, alignment, steps, _ in rows
    ]
    output = _observe_chains(root, compiler, cases)
    for case, (_, _, _, expected), placements in zip(cases, rows, output, strict=True):
        if placements != expected.split("+"):
            raise ValueError(f"{compiler}, {case}: {placements!r}, expected {expected}")
    return {"chains": len(rows), "placement_checks": sum(map(len, output))}


def compare_deep_chain(
    root: Path, compiler: str, *, mixed: bool = False
) -> dict[str, Any]:
    """Compare two builds with unchanged outer size and a shifted live field."""
    root.mkdir()
    if mixed:
        with MIXED_CHAINS.open(encoding="utf-8", newline="") as stream:
            old, new = list(csv.reader(stream))[-2:]
        extent, inner = int(old[0]), int(old[1])
        modes, replacement = _aligned_steps(old[2]), _aligned_steps(new[2])
        _, size, alignment = old[3].split("+")[-1].split(":")
    else:
        extent, inner, size, alignment = 1, 8, "24", "8"
        modes = [("overlap", 1, 1)] * 17
        replacement = modes.copy()
        replacement[10] = ("ordinary", 1, 1)
    for name, chain in (("old", modes), ("new", replacement), ("control", modes)):
        unit = root / f"{name}.cpp"
        unit.write_text(
            "\n".join(
                (
                    *_chain_types("Deep", extent, inner, chain),
                    f"static_assert(sizeof(Deep17) == {size} && alignof(Deep17) == {alignment});",
                    "const Deep17& layout_shape() {",
                    "  static constexpr Deep17 value{};",
                    '  asm volatile("nop");' if name == "control" else "",
                    "  return value;",
                    "}",
                )
            ),
            encoding="utf-8",
        )
        debug = root / f"{name}.debug.so"
        subprocess.run(
            [
                compiler,
                "-std=c++20",
                "-g",
                "-O1",
                "-shared",
                "-fPIC",
                unit,
                "-o",
                debug,
            ],
            check=True,
            timeout=30,
        )
        subprocess.run(
            ["strip", "--strip-all", "-o", root / f"{name}.so", debug],
            check=True,
            timeout=30,
        )

    if (root / "old.so").read_bytes() == (root / "control.so").read_bytes():
        raise ValueError("deep layout control did not change provider bytes")
    snapshots = {
        (name, debug): snapshot(
            root / (f"{name}.debug.so" if debug else f"{name}.so"),
            (),
            version=name,
            is_cxx=True,
            backend="clang",
            gcc_options=None,
            public_dump=True,
        )
        for name in ("old", "new", "control")
        for debug in (False, True)
    }
    verdicts: dict[str, Any] = {}
    for level, old_debug, new_debug in (
        ("L0", False, False),
        ("old.DWARF", True, False),
        ("new.DWARF", False, True),
        ("L1", True, True),
    ):
        old = snapshots["old", old_debug]
        changed = CHECKER.judge(old, snapshots["new", new_debug])
        unchanged = CHECKER.judge(old, snapshots["control", new_debug])
        verdicts[level] = {
            "change": changed.verdict,
            "control": unchanged.verdict,
            "offsets": sorted(
                (f.symbol, f.old_value, f.new_value)
                for f in changed.findings
                if f.kind == "TYPE_FIELD_OFFSET_CHANGED"
            ),
        }
    return verdicts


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
