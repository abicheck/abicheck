# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen size contract across virtual base insertion and removal."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_virtual_membership import (
    ORDERS,
    VALUES,
    cases,
    first_retained_value,
    width,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)


def _provider(order: tuple[str, ...], *, control: bool = False) -> Source:
    # Keep RTTI and vtable symbols local in both builds. This isolates the
    # layout change from the independent issue of a dynamic export disappearing.
    hidden = '__attribute__((visibility("hidden")))'
    header = "".join(
        f"struct {hidden} {name} {{ int value = {value}; }};\n"
        for name, value in VALUES.items()
    )
    header += (
        f"struct {hidden} Channel : "
        + ", ".join(f"virtual {name}" for name in order)
        + " {};\n"
        'extern "C" __attribute__((visibility("default"))) Channel& channel();\n'
        'extern "C" unsigned width();\n'
    )
    implementation = (
        '#include "api.h"\nextern "C" Channel& channel() { static Channel object; return object; }\n'
        'extern "C" unsigned width() { '
        + (
            "volatile unsigned size = sizeof(Channel); return size;"
            if control
            else "return sizeof(Channel);"
        )
        + "}\n"
    )
    return Source(header, implementation, is_cxx=True)


def _compile_client(old: Path, *, audit: bool) -> Path:
    audit_query = (
        'std::printf("%d\\n", static_cast<A&>(channel()).value);' if audit else ""
    )
    return compile_frozen_client(
        old,
        "client-audit" if audit else "client",
        '#include "api.h"\n#include <cstdio>\nint main() {\n'
        'std::printf("%zu %u\\n", sizeof(Channel), width());\n' + audit_query + "\n}\n",
    )


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    layouts = [root / f"layout-{i}" for i in range(len(ORDERS))]
    controls = [root / f"control-{i}" for i in range(len(ORDERS))]
    clients = []
    for order, old, control in zip(ORDERS, layouts, controls, strict=True):
        baseline = _build(old, _provider(order))
        edited = _build(control, _provider(order, control=True))
        if baseline["elf_sha256"] == edited["elf_sha256"]:
            raise ValueError(
                f"{control}: control must retain the layout with different code"
            )
        client = _compile_client(old, audit=False)
        extra = _compile_client(old, audit=True) if audit else None
        expected = (width(order),) * 2
        if observe_frozen_client(client, old) != expected or (
            extra is not None
            and observe_frozen_client(extra, old) != (*expected, VALUES["A"])
        ):
            raise ValueError(f"{old}: baseline does not satisfy the compiled contract")
        clients.append((client, extra))

    digests = {
        p: hashlib.sha256(p.read_bytes()).hexdigest()
        for pair in clients
        for p in pair
        if p is not None
    }
    rows = {}
    schedule = (*cases(), *((f"control-{i}", i, i) for i in range(len(ORDERS))))
    for name, before, after in schedule:
        changed = before != after
        candidate = layouts[after] if changed else controls[before]
        old = layouts[before]
        client, extra = clients[before]
        widths = observe_frozen_client(client, candidate)
        observed = observe_frozen_client(extra, candidate) if extra else None
        expected_widths = (width(ORDERS[before]), width(ORDERS[after]))
        if widths != expected_widths or (
            observed is not None
            and observed
            != (*expected_widths, first_retained_value(ORDERS[before], ORDERS[after]))
        ):
            raise ValueError(
                f"{name}: unexpected frozen-client results {widths}, {observed}"
            )

        output = root / f"compare-{name}"
        output.mkdir()
        elf = compare_stripped_cxx(old, candidate, output, headers=False, expected=1)
        l2 = compare_stripped_cxx(
            old, candidate, output, headers=True, expected=4 if changed else 0
        )
        findings = {
            (item["kind"], item["symbol"], item.get("old_value"), item.get("new_value"))
            for item in l2["changes"]
        }
        required = {
            (
                "type_base_changed",
                "Channel",
                repr(list(ORDERS[before])),
                repr(list(ORDERS[after])),
            ),
            ("type_size_changed", "Channel", str(8 * widths[0]), str(8 * widths[1])),
        }
        if (changed and not required <= findings) or (not changed and findings):
            raise ValueError(f"{name}: unexpected L2 result {findings}")
        rows[name] = {
            "old_bases": ORDERS[before],
            "new_bases": ORDERS[after],
            "frozen_widths": widths,
            "retained_a": observed[2] if observed is not None else None,
            "client_sha256": digests[client],
            "l0": elf["verdict"],
            "l2": l2["verdict"],
            "findings": sorted(findings),
        }
    if any(
        hashlib.sha256(p.read_bytes()).hexdigest() != value
        for p, value in digests.items()
    ):
        raise ValueError("frozen clients changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="query only the compiled size contract"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
