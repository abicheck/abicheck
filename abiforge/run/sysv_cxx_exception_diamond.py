# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen base handler against four public diamond topologies."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_readers import elf_export_names, snapshot_direct_bases
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_exceptions import CATCH_DIAMONDS, CatchDiamond
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_BRANCHES = ("Left", "Right")
_EXPORTS = {
    "factory",
    "raise_error",
    "same_base",
    "_ZNK7Failure4codeEv",
    "_ZN7FailureD0Ev",
    "_ZN7FailureD1Ev",
    "_ZN7FailureD2Ev",
    "_ZTI7Failure",
    "_ZTS7Failure",
    "_ZTV7Failure",
}

_CLIENT = r"""
#include "api.h"
#include <cstdio>
int main() {
    try { raise_error(); }
    catch (const Failure& base) {
        std::printf("%d %d\n", base.code(), same_base());
        return 0;
    }
    catch (...) {
        std::printf("0 %d\n", same_base());
        return 0;
    }
    return 1;
}
"""


def _provider(layout: CatchDiamond, *, control: bool) -> Source:
    hidden = '__attribute__((visibility("hidden")))'
    header = "struct Failure { virtual int code() const; virtual ~Failure(); };\n"
    for name, virtual in zip(_BRANCHES, layout.topology, strict=True):
        parent = "virtual Failure" if virtual else "Failure"
        header += f"struct {hidden} {name} : public {parent} {{ int data; }};\n"
    header += (
        f"struct {hidden} Raised : public Left, public Right {{}};\n"
        'extern "C" __attribute__((visibility("default"))) Raised* factory();\n'
        'extern "C" void raise_error();\n'
        'extern "C" int same_base();\n'
    )
    rewrite = "volatile int payload = 17; return payload;" if control else "return 17;"
    code = f"""\
#include "api.h"
#include <typeinfo>
int Failure::code() const {{ {rewrite} }}
Failure::~Failure() = default;
namespace {{
struct SingleBase : Failure {{}};
// Keep the dependency on single-inheritance RTTI in every provider.
[[gnu::used]] const std::type_info* const si_anchor = &typeid(SingleBase);
}}
extern "C" Raised* factory() {{ static Raised value; return &value; }}
extern "C" void raise_error() {{ throw Raised{{}}; }}
extern "C" int same_base() {{
    Raised* value = factory();
    const Failure* left = static_cast<Left*>(value);
    const Failure* right = static_cast<Right*>(value);
    return left == right;
}}
"""
    return Source(header, code, is_cxx=True)


def _topology(directory: Path, frontend: str) -> tuple[bool, bool]:
    snapshot = directory / "headers.json"
    _cli(
        "dump",
        directory / "libpilot.so",
        "--depth",
        "headers",
        "-H",
        directory / "api.h",
        "--set",
        "compile.lang=c++",
        "--set",
        f"compile.frontend={frontend}",
        "-o",
        snapshot,
        expected_report=snapshot,
    )
    graph = snapshot_direct_bases(snapshot, ("Raised", *_BRANCHES))
    if graph["Raised"] != (("Left", False, "public"), ("Right", False, "public")):
        raise ValueError(f"{snapshot}: unexpected diamond branches {graph['Raised']}")
    for name in _BRANCHES:
        edges = graph[name]
        if len(edges) != 1 or edges[0][0] != "Failure" or edges[0][2] != "public":
            raise ValueError(f"{snapshot}: {name} has unexpected bases {edges}")
    return graph["Left"][0][1], graph["Right"][0][1]


def replay_exception_diamond(
    root: Path, compiler: str, frontend: str
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    script = root / "exports.map"
    script.write_text("{ global: " + "; ".join(sorted(_EXPORTS)) + "; local: *; };\n")
    flags = (f"-Wl,--version-script={script}",)
    providers: dict[str, str] = {}
    topologies = {}
    for layout, control in product(CATCH_DIAMONDS, (False, True)):
        name = f"control-{layout.label}" if control else layout.label
        directory = root / name
        artifact = _build(
            directory,
            _provider(layout, control=control),
            compiler=compiler,
            extra_flags=flags,
        )
        if elf_export_names(directory / "libpilot.so")[1] != _EXPORTS:
            raise ValueError(f"{directory}: unexpected ELF export set")
        if control and artifact["elf_sha256"] == providers[layout.label]:
            raise ValueError(f"{directory}: control must change generated code")
        providers[name] = artifact["elf_sha256"]
        shape = _topology(directory, frontend)
        if shape != layout.topology:
            raise ValueError(
                f"{directory}: unexpected topology in L2 snapshot: {shape}"
            )
        topologies[name] = shape

    old = root / CATCH_DIAMONDS[-1].label
    client = compile_frozen_client(old, "client", _CLIENT, compiler=compiler)
    digest = sha256(client.read_bytes()).hexdigest()
    native = {}
    for name, shape in topologies.items():
        trace = observe_frozen_client(client, root / name)
        catches = all(shape)
        if trace != (17 if catches else 0, int(catches)):
            raise ValueError(
                f"{name}: L2 topology {shape} disagrees with the frozen client {trace}"
            )
        native[name] = trace

    binary = {}
    for candidate in (f"control-{old.name}", CATCH_DIAMONDS[0].label):
        out = root / f"binary-{candidate}"
        out.mkdir()
        report = compare_stripped_cxx(
            old, root / candidate, out, headers=False, expected=1
        )
        binary[candidate] = report["verdict"]

    rows = {}
    for before, after in product(CATCH_DIAMONDS, repeat=2):
        candidate = f"control-{after.label}" if before == after else after.label
        name = f"{before.label}:{after.label}"
        output = root / f"compare-{before.label}-{after.label}"
        output.mkdir()
        old_shape, new_shape = topologies[before.label], topologies[candidate]
        # The global ABI gate also diagnoses layout changes which leave this handler compatible.
        report = compare_stripped_cxx(
            root / before.label,
            root / candidate,
            output,
            headers=True,
            expected=4 if before != after else 0,
            header_frontend=frontend,
        )
        required = {
            (
                branch,
                "['Failure']" if old_bit else "[]",
                "['Failure']" if new_bit else "[]",
            )
            for branch, old_bit, new_bit in zip(
                _BRANCHES, old_shape, new_shape, strict=True
            )
            if old_bit != new_bit
        }
        findings = {
            (item["symbol"], item.get("old_value"), item.get("new_value"))
            for item in report["changes"]
            if item["kind"] == "base_class_virtual_changed"
            and item["symbol"] in _BRANCHES
        }
        if findings != required or (before == after and report["changes"]):
            raise ValueError(f"{name}: unexpected L2 findings {report['changes']}")
        rows[name] = {
            "virtuality": [*old_shape, *new_shape],
            "native": [*native[before.label], *native[candidate]],
            "handler_lost": all(old_shape) and not all(new_shape),
            "verdict": report["verdict"],
            "virtuality_findings": sorted(findings),
        }
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen catch client changed during replay")
    return {
        "compiler": compiler,
        "frontend": frontend,
        "client_sha256": digest,
        "binary_controls": binary,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--frontend", choices=("clang", "castxml"), default="clang")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    receipt = replay_exception_diamond(args.output, args.compiler, args.frontend)
    (args.output / "exception-diamond-summary.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
