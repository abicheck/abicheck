# SPDX-License-Identifier: Apache-2.0
"""Replay frozen C++ virtual and base-layout selectors on Linux SysV AMD64."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_permutations import (
    EMPTY_BASE_FAMILY,
    EMPTY_BASE_GEOMETRY,
    FAMILIES,
    ORDERS,
    POSITIONS,
    SELECTORS,
    VALUES,
    reconstruct,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx

_REQUIRED_FINDINGS = {
    "virtual-slots": ("type_vtable_changed", "Channel"),
    "base-offsets": ("base_class_offset_changed", "Channel"),
    "virtual-base-offsets": ("virtual_base_offset_changed", "Channel"),
    "virtual-diamond-offsets": ("virtual_base_offset_changed", "Left"),
    EMPTY_BASE_FAMILY: ("base_class_offset_changed", "Channel"),
}


def _empty_base_provider(order: tuple[int, ...], *, control: bool) -> Source:
    bases = "".join(f"struct Base{i} : Tag {{}};\n" for i in POSITIONS)
    inheritance = ", ".join(f"Base{i}" for i in order)
    header = (
        "#include <cstdint>\n"
        "struct Tag {};\n"
        + bases
        + f"struct Channel : {inheritance} {{ int payload; }};\n"
        "Channel& channel();\n"
        "int tag_at(std::uintptr_t address);\n"
        "void channel_geometry(int* result);\n"
    )
    initial = (
        "volatile int value = 73; object.payload = value;"
        if control
        else "object.payload = 73;"
    )
    branches = "".join(
        f"    if (address == reinterpret_cast<std::uintptr_t>(\n"
        f"        static_cast<Tag*>(static_cast<Base{i}*>(&object)))) return {VALUES[i]};\n"
        for i in POSITIONS
    )
    implementation = (
        '#include "api.h"\n'
        f"Channel& channel() {{ static Channel object{{}}; {initial} return object; }}\n"
        "int tag_at(std::uintptr_t address) {\n"
        "    Channel& object = channel();\n" + branches + "    return -1;\n}\n"
        "void channel_geometry(int* result) {\n"
        "    Channel& object = channel();\n"
        "    result[0] = sizeof(Channel);\n"
        "    result[1] = alignof(Channel);\n"
        "    result[2] = reinterpret_cast<std::uintptr_t>(&object.payload)\n"
        "              - reinterpret_cast<std::uintptr_t>(&object);\n"
        "}\n"
    )
    return Source(header, implementation, is_cxx=True)


def _provider(family: str, order: tuple[int, ...], *, control: bool = False) -> Source:
    if family == EMPTY_BASE_FAMILY:
        return _empty_base_provider(order, control=control)
    ordinary = ("y", "x") if control else ("x", "y")
    if family == "virtual-slots":
        header = "struct Channel {\n" + "".join(
            f"    virtual int slot{i}() = 0;\n" for i in order
        )
        body = (
            "namespace {\nstruct Object final : Channel {\n"
            + "".join(
                f"    int slot{i}() override {{ return {value}; }}\n"
                for i, value in enumerate(VALUES)
            )
            + "};\n}\nChannel& channel() { static Object obj; return obj; }\n"
        )
    else:
        bases = "".join(
            f"struct Base{i} {{ int value = {value}; }};\n"
            for i, value in enumerate(VALUES)
        )
        diamond = family == "virtual-diamond-offsets"
        virtual = diamond or family == "virtual-base-offsets"
        qualifier = "virtual " if virtual else ""
        base_list = ", ".join(f"{qualifier}Base{i}" for i in order)
        if diamond:
            right_bases = ", ".join(f"virtual Base{i}" for i in POSITIONS)
            bases += (
                f"struct Left : {base_list} {{}};\nstruct Right : {right_bases} {{}};\n"
            )
            base_list = "Left, Right"
        header = bases + f"struct Channel : {base_list} {{\n"
        body = "Channel& channel() { static Channel obj; return obj; }\n"
        if virtual:
            header += "    virtual ~Channel();\n"
            body += "Channel::~Channel() = default;\n"
    header += "".join(f"    int {method}();\n" for method in ordinary)
    body += (
        "int Channel::x() { volatile int result = 1; return result; }\n"
        if control
        else "int Channel::x() { return 1; }\n"
    )
    body += "int Channel::y() { return 2; }\n"
    return Source(
        header + "};\nChannel& channel();\n", '#include "api.h"\n' + body, is_cxx=True
    )


def _compile_client(
    root: Path, family: str, selectors: tuple[int, ...], *, right: bool = False
) -> Path:
    """Link each client to the old provider exactly once at a relative path."""
    output = root / ("client-right" if right else f"client-{len(selectors)}")
    source = output.with_suffix(".cpp")
    obj = "p"
    if family == "virtual-diamond-offsets":
        branch = "Right" if right else "Left"
        obj = f"static_cast<{branch}&>(p)"
    if family == EMPTY_BASE_FAMILY:
        queries = [
            f"tag_at(reinterpret_cast<std::uintptr_t>(static_cast<Tag*>(static_cast<Base{i}*>(&p))))"
            for i in selectors
        ]
    elif family == "virtual-slots":
        queries = [f"p.slot{i}()" for i in selectors]
    else:
        queries = [f"static_cast<Base{i}&>({obj}).value" for i in selectors]
    geometry = (
        '  int facts[3]; channel_geometry(facts); std::printf("%d %d %d\\n", facts[0], facts[1], facts[2]);\n'
        if family == EMPTY_BASE_FAMILY
        else ""
    )
    source.write_text(
        '#include "api.h"\n#include <cstdio>\nint main() { Channel& p = channel();\n'
        + "".join(f'  std::printf("%d\\n", {query});\n' for query in queries)
        + geometry
        + "}\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "g++",
            "-O2",
            "-std=c++17",
            "-I.",
            str(source),
            "./libpilot.so",
            "-Wl,-z,now",
            "-o",
            str(output),
        ],
        cwd=root / "old",
        timeout=30,
        check=True,
    )
    return output


def _run(binary: Path, provider: Path, family: str) -> tuple[int, ...]:
    out = subprocess.check_output([binary], cwd=provider, timeout=10, text=True)
    values = tuple(int(value) for value in out.split())
    if family == EMPTY_BASE_FAMILY:
        if values[-len(EMPTY_BASE_GEOMETRY) :] != EMPTY_BASE_GEOMETRY:
            raise ValueError(f"{provider}: empty-base geometry changed: {values}")
        return values[: -len(EMPTY_BASE_GEOMETRY)]
    return values


def _check_empty_base_findings(
    order: tuple[int, ...], changes: list[dict[str, Any]]
) -> tuple[int, ...]:
    offsets = tuple(order.index(base) * 8 for base in POSITIONS)
    descriptions = {
        f"Base class 'Base{base}' moved within 'Channel' ({base * 8} → {offset} bits). "
        "Existing binaries can use the old `this`-pointer adjustment and address the wrong base subobject."
        for base, offset in enumerate(offsets)
        if offset != base * 8
    }
    moved = [
        change for change in changes if change["kind"] == "base_class_offset_changed"
    ]
    reordered = [
        change for change in changes if change["kind"] == "base_class_position_changed"
    ]
    order_text = (
        str([f"Base{i}" for i in POSITIONS]),
        str([f"Base{i}" for i in order]),
    )
    if (
        {change["description"] for change in moved} != descriptions
        or len(moved) != len(descriptions)
        or len(reordered) != int(order != POSITIONS)
        or any(
            (change["old_value"], change["new_value"]) != order_text
            for change in reordered
        )
        or len(changes) != len(moved) + len(reordered)
        or any(change["symbol"] != "Channel" for change in changes)
    ):
        raise ValueError(
            f"empty-base permutation {order}: unexpected L2 diagnostics {changes}"
        )
    return offsets


def replay(
    root: Path, family: str, *, full_reference: bool = True, compiler: str = "g++"
) -> dict[str, Any]:
    if family not in FAMILIES:
        raise ValueError(f"unknown C++ permutation family: {family}")
    root = root.resolve()
    root.mkdir()
    old = _build(root / "old", _provider(family, POSITIONS), compiler=compiler)
    full = _compile_client(root, family, POSITIONS) if full_reference else None
    right = (
        _compile_client(root, family, POSITIONS, right=True)
        if full_reference and family == "virtual-diamond-offsets"
        else None
    )
    compact = _compile_client(root, family, SELECTORS)
    clients = tuple(p for p in (compact, full, right) if p is not None)
    digests = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in clients}
    if (full is not None and _run(full, root / "old", family) != VALUES) or _run(
        compact, root / "old", family
    ) != VALUES[:2]:
        raise ValueError("old provider does not implement its baseline slots")
    if right is not None and _run(right, root / "old", family) != VALUES:
        raise ValueError("the two diamond branches disagree in the baseline")
    required_kind, required_subject = _REQUIRED_FINDINGS[family]
    rows = {}
    for order in ORDERS:
        unchanged = order == POSITIONS
        label = "".join(map(str, order))
        folder = root / label
        built = _build(
            folder, _provider(family, order, control=unchanged), compiler=compiler
        )
        if built["elf_sha256"] == old["elf_sha256"]:
            raise ValueError(
                f"{family}/{label}: candidate ELF bytes equal the old provider"
            )
        expected = tuple(VALUES[i] for i in order)
        sample = _run(compact, folder, family)
        decoded = reconstruct(sample)
        reference = _run(full, folder, family) if full is not None else None
        other_branch = _run(right, folder, family) if right is not None else None
        if decoded != expected or (reference is not None and reference != decoded):
            raise ValueError(
                f"{family}/{label}: expected {expected}, got {reference} and {sample}"
            )
        if other_branch is not None and other_branch != VALUES:
            raise ValueError(
                f"{family}/{label}: the unchanged Right path returned {other_branch}"
            )
        binary_break = family == "virtual-base-offsets" and not unchanged
        binary = compare_stripped_cxx(
            root / "old",
            folder,
            folder,
            headers=False,
            expected=4 if binary_break else 1,
        )
        if binary_break and not any(
            c["kind"] == required_kind and c["symbol"] == required_subject
            for c in binary["changes"]
        ):
            raise ValueError(
                f"{family}/{label}: missing L0 {required_kind} on {required_subject}"
            )
        report = compare_stripped_cxx(
            root / "old", folder, folder, headers=True, expected=0 if unchanged else 4
        )
        changes = report["changes"]
        if unchanged:
            if report["verdict"] != "NO_CHANGE" or changes:
                raise ValueError(f"{family}/{label}: control reported {changes}")
        elif report["verdict"] != "BREAKING" or not any(
            c["kind"] == required_kind and c["symbol"] == required_subject
            for c in changes
        ):
            raise ValueError(
                f"{family}/{label}: missing {required_kind} on {required_subject}"
            )
        row: dict[str, Any] = {
            "control": unchanged,
            "reference": reference,
            "other_branch": other_branch,
            "decoded": decoded,
            "selected": sample,
            "l0": binary["verdict"],
            "l0_kinds": sorted({c["kind"] for c in binary["changes"]}),
            "l2": report["verdict"],
            "kinds": sorted({c["kind"] for c in changes}),
        }
        if family == EMPTY_BASE_FAMILY:
            row["base_offsets_bits"] = _check_empty_base_findings(order, changes)
            row["diagnostics"] = changes
        rows[label] = row
    if any(
        hashlib.sha256(p.read_bytes()).hexdigest() != digests[p.name] for p in clients
    ):
        raise ValueError("frozen clients changed during replay")
    return {
        "client_sha256": digests,
        "selectors": SELECTORS,
        **({"geometry": EMPTY_BASE_GEOMETRY} if family == EMPTY_BASE_FAMILY else {}),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--family", choices=FAMILIES)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument(
        "--compact", action="store_true", help="build only the two-selector client"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    root = args.output.resolve()
    root.mkdir(parents=True)
    results = {
        family: replay(
            root / family,
            family,
            full_reference=not args.compact,
            compiler=args.compiler,
        )
        for family in ((args.family,) if args.family else FAMILIES)
    }
    (root / "summary.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
