# SPDX-License-Identifier: Apache-2.0
"""Replay old mandatory and compiler-generated weak TLS version dependencies."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_hook import HOOK
from abiforge.model.sysv_cxx_tls_hook_versions import PROVIDERS, RELEASED, Provider
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_abi_l2_elf_versions import remove_elf_section_table
from abiforge.run.c_contract_evidence import _compile_database
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)
from abiforge.run.sysv_cxx_tls_hook import _HEADER, _REQUIRED, _WEAK

_NODE = "TLS_INIT_"
_LOOKUP = r"""
#include <cstdio>
#include <dlfcn.h>

int main() {
    void* library = dlopen("./libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return 98;
    auto hook = reinterpret_cast<void (*)()>(dlsym(library, "_ZTH7cpp_tls"));
    auto own = reinterpret_cast<int (*)()>(dlsym(library, "own_tls"));
    if (!hook || !own) return 99;
    hook();
    std::printf("%d\n", own());
    dlclose(library);
}
"""


def _build_provider(
    folder: Path,
    compiler: str,
    provider: Provider,
    *,
    control: bool = False,
    lifecycle: bool = False,
    register_legacy: bool = True,
) -> dict[str, Any]:
    script = folder.with_suffix(".map")
    lifecycle_exports = " tls_destroyed;" if lifecycle else ""
    nodes = [f"TLS_DATA {{ global: cpp_tls; own_tls;{lifecycle_exports} }};\n"]
    for version in provider.nodes:
        binding = f"global: {HOOK}; " if version in provider.bindings else ""
        hidden = "local: *; " if version == provider.nodes[-1] else ""
        nodes.append(f"{_NODE}{version} {{ {binding}{hidden}}};\n")
    script.write_text("".join(nodes), encoding="utf-8")
    implementation = (
        '#include "api.h"\nthread_local int cpp_tls;\n'
        'extern "C" int own_tls() { return cpp_tls; }\n'
    )
    if lifecycle:
        implementation += """
#include <atomic>
namespace {
std::atomic<int> destroyed{0};
struct Registration {
    ~Registration() { ++destroyed; }
};
thread_local Registration registration;
}
extern "C" int tls_destroyed() { return destroyed.load(); }
"""
    for version in provider.bindings:
        value = 83 if version == 1 else 97
        alias = "@@" if version == provider.default else "@"
        seed = f"volatile int value = {value};" if control else f"int value = {value};"
        register = ""
        if lifecycle and (version != 1 or register_legacy):
            register = "(void)registration; "
        implementation += (
            f'extern "C" void hook_{version}() {{ {seed} {register}if (!cpp_tls) cpp_tls = value; }}\n'
            f'__asm__(".symver hook_{version},{HOOK}{alias}{_NODE}{version}");\n'
        )
    artifact = _build(
        folder,
        Source(_HEADER, implementation, is_cxx=True),
        compiler=compiler,
        extra_flags=(f"-Wl,--version-script={script}",),
    )
    _compile_database(
        folder,
        "pilot.cpp",
        [artifact["compiler"], *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    library = folder / "libpilot.so"
    symbols = _readelf(library, "--dyn-syms")
    bindings = set(re.findall(rf"\b{HOOK}@{{1,2}}{_NODE}[12]\b", symbols))
    expected = {
        f"{HOOK}{'@@' if version == provider.default else '@'}{_NODE}{version}"
        for version in provider.bindings
    }
    tls = [
        line.split()
        for line in symbols.splitlines()
        if line.endswith(" cpp_tls@@TLS_DATA")
    ]
    versions = {
        int(version)
        for version in re.findall(
            rf"Name: {_NODE}([12])\b", _readelf(library, "--version-info")
        )
    }
    if (
        bindings != expected
        or versions != set(provider.nodes)
        or (len(tls) != 1 or tls[0][2:6] != ["4", "TLS", "GLOBAL", "DEFAULT"])
    ):
        raise ValueError(
            f"{folder}: unexpected TLS symbol, aliases {bindings} or nodes {versions}"
        )
    return {
        **artifact,
        "hook_bindings": sorted(bindings),
        "hook_nodes": sorted(versions),
    }


def _assert_frozen_import(client: Path, *, weak: bool) -> None:
    underspecified = dynamic_symbols(client, "--undefined-only")
    if underspecified.get(f"{HOOK}@{_NODE}1") != (["w"] if weak else ["U"]):
        raise ValueError(f"{client}: unexpected imports {underspecified}")
    matches = [
        line
        for line in _readelf(client, "--version-info").splitlines()
        if f"Name: {_NODE}1 " in line
    ]
    if len(matches) != 1 or "Flags: none" not in matches[0]:
        raise ValueError(
            f"{client}: version dependency must be required even for a weak import"
        )


def _observe(
    client: Path, candidate: Path, provider: Provider, *, weak: bool
) -> dict[str, Any]:
    run = subprocess.run(
        [client],
        cwd=candidate,
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "LC_ALL": "C"},
    )
    values: tuple[int, ...]
    if weak:
        first = provider.weak_first
        status = 1 if first is None else 0
        values = () if first is None else (first, first)
    else:
        status = provider.required_exit
        values = () if status else (83,)
    if status == 0:
        stdout = " ".join(map(str, values)) + "\n"
        valid = run.stdout == stdout and not run.stderr
    else:
        message = (
            f"version `{_NODE}1' not found"
            if status == 1
            else f"undefined symbol: {HOOK}, version {_NODE}1"
        )
        valid = not run.stdout and message in run.stderr
    if run.returncode != status or not valid:
        raise ValueError(
            f"{client.name}/{provider.name}: unexpected loader result {run}"
        )
    return {"exit": status, "values": values, "diagnostic": run.stderr.strip()}


def _compare(old: Path, candidate: Path, provider: Provider) -> dict[str, Any]:
    expected: set[tuple[str, str]] = set()
    if provider != RELEASED:
        expected.add(
            (
                "symbol_version_alias_changed"
                if provider.required_exit == 0
                else "symbol_moved_version_node",
                HOOK,
            )
        )
        if provider.required_exit == 1:
            expected.add(("symbol_version_node_removed", f"{_NODE}1"))
    report = compare_stripped_cxx(
        old,
        candidate,
        candidate,
        headers=False,
        expected=4 if provider.required_exit else 1,
        unconfirmed_kinds=tuple(kind for kind, _ in expected),
    )
    diagnostics = report["changes"]
    actual = {(f["kind"], f["symbol"]) for f in diagnostics}
    if actual != expected or len(actual) != len(diagnostics):
        raise ValueError(f"{candidate}: unexpected L0 findings {diagnostics}")
    return {"verdict": report["verdict"], "diagnostics": diagnostics}


def _without_sections(folder: Path, root: Path) -> Path:
    candidate = root / folder.name
    candidate.mkdir()
    binary = candidate / "libpilot.so"
    shutil.copyfile(folder / "libpilot.so", binary)
    remove_elf_section_table(binary)
    return candidate


def _observe_clients(
    required: Path, weak: Path, lookup: Path, candidate: Path, provider: Provider
) -> dict[str, Any]:
    default = observe_frozen_client(lookup, candidate)
    if default != (provider.default_first,):
        raise ValueError(
            f"{candidate}: unexpected default initializer outcome {default}"
        )
    return {
        "required": _observe(required, candidate, provider, weak=False),
        "weak": _observe(weak, candidate, provider, weak=True),
        "default": default[0],
    }


def _diagnostic_projection(
    report: dict[str, Any],
) -> tuple[str, tuple[tuple[Any, ...], ...]]:
    keys = (
        "kind",
        "symbol",
        "description",
        "old_value",
        "new_value",
        "compatibility_decision",
    )
    return report["verdict"], tuple(
        tuple(f.get(key) for key in keys) for f in report["diagnostics"]
    )


def replay(root: Path, *, compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _build_provider(old, compiler, RELEASED)
    required = compile_frozen_client(old, "required", _REQUIRED)
    weak = compile_frozen_client(old, "weak", _WEAK, extra_flags=("-fextern-tls-init",))
    lookup = compile_frozen_client(old, "lookup", _LOOKUP, extra_flags=("-ldl",))
    _assert_frozen_import(required, weak=False)
    _assert_frozen_import(weak, weak=True)
    _observe_clients(required, weak, lookup, old, RELEASED)
    frozen = {p: sha256(p.read_bytes()).hexdigest() for p in (required, weak, lookup)}
    sectionless = root / "sectionless"
    sectionless.mkdir()
    old_sectionless = _without_sections(old, sectionless)
    rows = {}
    for provider in PROVIDERS:
        candidate = root / provider.name
        elf = _build_provider(
            candidate, compiler, provider, control=provider == RELEASED
        )
        if elf["elf_sha256"] == release["elf_sha256"]:
            raise ValueError(f"{candidate}: expected distinct replacement code")
        native = _observe_clients(required, weak, lookup, candidate, provider)
        l0 = _compare(old, candidate, provider)
        sectionless_candidate = _without_sections(candidate, sectionless)
        without_sections = _observe_clients(
            required, weak, lookup, sectionless_candidate, provider
        )
        sectionless_l0 = _compare(old_sectionless, sectionless_candidate, provider)
        if native != without_sections or (
            _diagnostic_projection(l0) != _diagnostic_projection(sectionless_l0)
        ):
            raise ValueError(
                f"{candidate}: sectionless ELF changed loader outcomes or L0 finding text"
            )
        rows[provider.name] = {
            "elf": elf,
            **native,
            "L0": l0,
            "sectionless": sectionless_l0,
        }
    if any(
        sha256(path.read_bytes()).hexdigest() != digest
        for path, digest in frozen.items()
    ):
        raise ValueError("a frozen client changed during replay")
    return {
        "release": release,
        "frozen": {p.name: digest for p, digest in frozen.items()},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
