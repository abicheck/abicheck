# SPDX-License-Identifier: Apache-2.0
"""Cross-cast through an old client against public and hidden hierarchies."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_casts import (
    EXPORTED,
    HIDDEN,
    MASKS,
    MODES,
    TARGETS,
    cases,
    lost_targets,
    observes,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <cstring>
int main(int argc, char** argv) {
    Root* object = entry();
    // An old client's positive cross-cast promise includes the target call.
    if (argc == 1 || std::strcmp(argv[1], "right") != 0) {
        Left* left = dynamic_cast<Left*>(object);
        std::printf("%d ", left ? left->left() : 0);
    }
    if (argc == 1 || std::strcmp(argv[1], "left") != 0) {
        Right* right = dynamic_cast<Right*>(object);
        std::printf("%d ", right ? right->right() : 0);
    }
    if (argc > 1 && std::strcmp(argv[1], "all") == 0) {
        std::printf("%d ", dynamic_cast<void*>(object) == static_cast<void*>(object));
    }
}
"""


def _derived(name: str, mask: int, *, exported: bool = False) -> str:
    bases = [
        f"{'public' if observes(mask, i) else 'private'} {b}"
        for i, b in enumerate(TARGETS)
    ]
    visibility = "" if exported else '__attribute__((visibility("hidden"))) '
    return f"struct {visibility}{name} : Root, {', '.join(bases)} {{}};\n"


def _provider(mask: int, mode: str, *, control: bool = False) -> Source:
    header = (
        "struct Root { virtual int root() const; };\n"
        "struct Left { virtual int left() const; };\n"
        "struct Right { virtual int right() const; };\n"
        'extern "C" Root* entry();\n'
    )
    code = (
        '#include "api.h"\n'
        "int Left::left() const { return 11; }\n"
        "int Right::right() const { return 22; }\n"
        "int Root::root() const { return 33; }\n"
    )
    if mode == HIDDEN:
        # Keep every private declaration identical. Only the factory selects
        # another implementation behind the same public Root* contract.
        code += "".join(_derived(f"Channel{i}", i) for i in MASKS)
        code += f"static Channel{mask} object;\n"
        body = "&object"
    else:
        header += _derived("Channel", mask, exported=mode == EXPORTED)
        header += (
            'extern "C" __attribute__((visibility("default"))) Channel* channel();\n'
        )
        code += (
            'extern "C" Channel* channel() { static Channel object; return &object; }\n'
        )
        body = "channel()"
    if control:
        code += f'extern "C" Root* entry() {{ Root* volatile result = {body}; return result; }}\n'
    else:
        code += f'extern "C" Root* entry() {{ return {body}; }}\n'
    return Source(header, code, is_cxx=True)


def replay(root: Path, mode: str, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    original_casts = {}
    references = []
    controls = []
    for mask in MASKS:
        old_dir = root / f"layout-{mask}"
        control = root / f"control-{mask}"
        provider = _build(old_dir, _provider(mask, mode))
        updated = _build(control, _provider(mask, mode, control=True))
        if provider["elf_sha256"] == updated["elf_sha256"]:
            raise ValueError(f"{control}: control must change generated code")
        if mode == HIDDEN:
            for path, build in ((old_dir, provider), (control, updated)):
                _compile_database(
                    path,
                    "pilot.cpp",
                    [
                        build["compiler"],
                        *build["flags"],
                        "pilot.cpp",
                        "-o",
                        "libpilot.so",
                    ],
                )
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[mask] = (client, sha256(client.read_bytes()).hexdigest())
        original_casts[mask] = observe_frozen_client(client, old_dir)
        if original_casts[mask] != tuple(
            observes(mask, i) for i in range(len(TARGETS))
        ):
            raise ValueError(
                f"{old_dir}: unexpected baseline casts {original_casts[mask]}"
            )
        references.append(old_dir)
        controls.append(control)

    rows = {}
    for old, new in cases():
        name = f"{old}-to-{new}"
        client, digest = clients[old]
        candidate = controls[new] if old == new else references[new]
        actual = observe_frozen_client(client, candidate)
        expected = tuple(observes(new, i) for i in range(len(TARGETS)))
        if actual != expected:
            raise ValueError(
                f"{name}: old client returned {actual}, expected {expected}"
            )
        reference = observe_frozen_client(client, candidate, "all") if audit else None
        if reference is not None and reference != (*actual, 1):
            raise ValueError(f"{name}: unexpected complete-object cast {reference}")

        output = root / f"compare-{name}"
        output.mkdir()
        losses = lost_targets(old, new)
        rtti_descriptions = (
            {
                f"RTTI for Channel marks its direct base {target} nonpublic. Existing cross-casts and base exception handlers can stop matching."
                for target in losses
            }
            if mode == EXPORTED
            else set()
        )
        binary = compare_stripped_cxx(
            references[old],
            candidate,
            output,
            headers=False,
            expected=4 if rtti_descriptions else 1,
        )
        for finding in binary["changes"]:
            if (
                finding["kind"],
                finding["symbol"],
                finding["old_value"],
                finding["new_value"],
            ) != (
                "rtti_inheritance_changed",
                "_ZTI7Channel",
                "public",
                "nonpublic",
            ):
                raise ValueError(f"{name}: unexpected ELF result {finding}")
        if (
            len(binary["changes"]) != len(rtti_descriptions)
            or {item["description"] for item in binary["changes"]} != rtti_descriptions
        ):
            raise ValueError(f"{name}: incomplete ELF RTTI findings")
        l2 = compare_stripped_cxx(
            references[old],
            candidate,
            output,
            headers=True,
            expected=4 if rtti_descriptions else 2 if losses and mode != HIDDEN else 0,
        )
        findings = [
            item for item in l2["changes"] if item["kind"] != "rtti_inheritance_changed"
        ]
        retained_rtti = [
            item["description"]
            for item in l2["changes"]
            if item["kind"] == "rtti_inheritance_changed"
        ]
        if (
            len(retained_rtti) != len(rtti_descriptions)
            or set(retained_rtti) != rtti_descriptions
        ):
            raise ValueError(f"{name}: header scan changed the RTTI findings")
        expected_descriptions = (
            set()
            if mode == HIDDEN
            else {
                f"Base class access narrowed: Channel: base {target} public → private"
                for target in losses
            }
        )
        if (
            {row["description"] for row in findings} != expected_descriptions
            or len(findings) != len(expected_descriptions)
            or any(
                (row["kind"], row["symbol"], row["old_value"], row["new_value"])
                != ("base_class_access_narrowed", "Channel", "public", "private")
                for row in findings
            )
        ):
            raise ValueError(f"{name}: unexpected header result {findings}")
        rows[name] = {
            "client_sha256": digest,
            "old_casts": original_casts[old],
            "replacement_casts": actual,
            "complete_object_cast": reference[-1] if reference is not None else None,
            "lost_targets": losses,
            "l0": binary["verdict"],
            "l0_findings": sorted(rtti_descriptions),
            "l2": l2["verdict"],
            "l2_findings": sorted(expected_descriptions),
        }
        if mode == HIDDEN:
            source = _compare(
                output,
                "clang",
                "libpilot.so",
                source=True,
                language="c++",
                operands=(references[old], candidate),
            )
            verdict = "NO_CHANGE" if old == new else "COMPATIBLE_WITH_RISK"
            expected_kinds = (
                [] if old == new else ["public_api_internal_dependency_added"]
            )
            if (
                source["verdict"] != verdict
                or [f["kind"] for f in source["changes"]] != expected_kinds
            ):
                raise ValueError(
                    f"{name}: unexpected hidden source findings {source['changes']}"
                )
            rows[name]["l4_l5"] = source["verdict"]
            rows[name]["source_findings"] = [
                f["description"] for f in source["changes"]
            ]
    for client, digest in clients.values():
        if sha256(client.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{client}: frozen executable changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="omit the complete-object cast"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    args.output.mkdir()
    rows = {
        mode: replay(args.output / mode, mode, audit=not args.compact) for mode in MODES
    }
    (args.output / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
