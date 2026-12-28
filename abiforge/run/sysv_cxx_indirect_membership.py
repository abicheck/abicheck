# SPDX-License-Identifier: Apache-2.0
"""Replay both branches of the indirect virtual-base membership matrix."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_indirect_membership import (
    BRANCHES,
    CHANNEL_WIDTH,
    LAYOUTS,
    Layout,
    cases,
    witness,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstdio>
int main(int argc, char**) {
    std::printf("%zu %u %zu %u\n", sizeof(Left), left_width(),
                sizeof(Right), right_width());
    if (argc > 1) {
        std::printf("%zu %u\n", sizeof(Channel), channel_width());
    }
}
"""


def _provider(layout: Layout, *, control: bool = False) -> Source:
    hidden = '__attribute__((visibility("hidden")))'
    header = "".join(
        f"struct {hidden} {name} {{ int value; }};\n" for name in ("A", "B", "Extra")
    )
    for name in BRANCHES:
        bases = ", ".join(f"virtual {base}" for base in layout.bases(name))
        header += f"struct {hidden} {name} : {bases} {{ int field; }};\n"
    header += (
        f"struct {hidden} Channel : Left, Right {{}};\n"
        'extern "C" __attribute__((visibility("default"))) Channel& channel();\n'
    )
    code = (
        '#include "api.h"\n'
        'extern "C" Channel& channel() { static Channel object; return object; }\n'
    )
    for name in (*BRANCHES, "Channel"):
        symbol = f"{name.lower()}_width"
        header += f'extern "C" unsigned {symbol}();\n'
        body = f"return sizeof({name});"
        if control:
            body = f"volatile unsigned size = sizeof({name}); return size;"
        code += f'extern "C" unsigned {symbol}() {{ {body} }}\n'
    return Source(header, code, is_cxx=True)


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    for layout in LAYOUTS:
        old_dir = root / layout.name
        reference = _build(old_dir, _provider(layout))
        control = _build(
            root / f"control-{layout.name}", _provider(layout, control=True)
        )
        if reference["elf_sha256"] == control["elf_sha256"]:
            raise ValueError(f"{layout.name}: control must change provider code")
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())

    rows = {}
    for name, old, new in cases():
        kind = witness(old, new)
        candidate = root / (new.name if kind else f"control-{new.name}")
        client, digest = clients[old]
        widths = observe_frozen_client(client, candidate)
        expected = tuple(
            width for b in BRANCHES for width in (old.width(b), new.width(b))
        )
        if widths != expected:
            raise ValueError(
                f"{name}: frozen branch widths {widths}, expected {expected}"
            )
        complete = (
            observe_frozen_client(client, candidate, "channel") if audit else None
        )
        if complete is not None and complete != (*widths, CHANNEL_WIDTH, CHANNEL_WIDTH):
            raise ValueError(f"{name}: unexpected complete observation {complete}")

        output = root / f"compare-{name}"
        output.mkdir()
        elf = compare_stripped_cxx(
            root / old.name, candidate, output, headers=False, expected=1
        )
        l2 = compare_stripped_cxx(
            root / old.name, candidate, output, headers=True, expected=4 if kind else 0
        )
        findings = {
            (item["kind"], item["symbol"], item.get("old_value"), item.get("new_value"))
            for item in l2["changes"]
        }
        changed = {
            branch for branch in BRANCHES if old.width(branch) != new.width(branch)
        }
        for branch in changed:
            required = {
                (
                    "type_base_changed",
                    branch,
                    repr(old.bases(branch)),
                    repr(new.bases(branch)),
                ),
                (
                    "type_size_changed",
                    branch,
                    str(8 * old.width(branch)),
                    str(8 * new.width(branch)),
                ),
            }
            if not required <= findings:
                raise ValueError(f"{name}: missing {branch} changes in {findings}")
        sizes_and_bases = {
            symbol
            for k, symbol, _, _ in findings
            if k in {"type_size_changed", "type_base_changed"}
        }
        if sizes_and_bases != changed or (not kind and findings):
            raise ValueError(f"{name}: unexpected L2 result {findings}")
        rows[name] = {
            "witness": kind,
            "frozen_branch_widths": widths,
            "frozen_channel_widths": complete[-2:] if complete is not None else None,
            "client_sha256": digest,
            "l0": elf["verdict"],
            "l2": l2["verdict"],
            "findings": sorted(findings),
        }
    for client, digest in clients.values():
        if sha256(client.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{client}: frozen executable changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="query only the two branch widths"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    rows = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
