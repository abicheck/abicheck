# SPDX-License-Identifier: Apache-2.0
"""Freeze TLS clients and vary the GNU version requirement independently of binding."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abicheck.elf_metadata import parse_elf_metadata
from abiforge.model.sysv_cxx_tls_hook import HOOK
from abiforge.model.sysv_cxx_tls_hook_versions import RELEASED, Provider
from abiforge.model.sysv_cxx_tls_weak_need import (
    CLIENTS,
    VARIANTS,
    WITHOUT_REGISTRATION,
    client_name,
    trace,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.sysv_cxx_elf_versions import weaken_version_need
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)
from abiforge.run.sysv_cxx_tls_hook_versions import (
    _LOOKUP,
    _build_provider,
    _compare,
    _diagnostic_projection,
    _without_sections,
)

_DEPENDENCY = "./libpilot.so"
_VERSION = "TLS_INIT_1"
_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <thread>

extern "C" int tls_destroyed();
HOOK_DECLARATION

int main() {
    int first = -1;
    int second = -1;
    std::thread worker([&] {
        ACCESS
        ACCESS_AGAIN
    });
    worker.join();
    std::printf("%d %d %d\n", first, second, tls_destroyed());
}
"""
# A real GCC external TLS wrapper provides the optional weak hook. The
# mandatory client explicitly calls the same versioned hook before reading.
_WEAK_ACCESS = ("first = cpp_tls;", "second = cpp_tls;")
_STRONG_ACCESS = (
    "require_init(); first = own_tls();",
    "require_init(); second = own_tls();",
)


def _freeze(old: Path, weak_import: bool) -> Path:
    declaration = (
        "" if weak_import else f'extern "C" void require_init() asm("{HOOK}");'
    )
    first, second = _WEAK_ACCESS if weak_import else _STRONG_ACCESS
    return compile_frozen_client(
        old,
        client_name(False, weak_import),
        _CLIENT.replace("HOOK_DECLARATION", declaration)
        .replace("ACCESS_AGAIN", second)
        .replace("ACCESS", first),
        extra_flags=("-pthread", "-fextern-tls-init"),
    )


def _audit_client(
    client: Path, *, weak_need: bool, weak_import: bool
) -> dict[str, Any]:
    imports = dynamic_symbols(client, "--undefined-only")
    binding = "w" if weak_import else "U"
    metadata = parse_elf_metadata(client)
    if (
        imports.get(f"{HOOK}@{_VERSION}") != [binding]
        or _VERSION not in metadata.versions_required.get(_DEPENDENCY, [])
        or ((_DEPENDENCY, _VERSION) in metadata.strong_version_needs) != (not weak_need)
    ):
        raise ValueError(f"{client}: wrong GNU version requirement or symbol binding")
    return {
        "sha256": sha256(client.read_bytes()).hexdigest(),
        "strong_requirement": not weak_need,
        "binding": binding,
    }


def _observe(
    client: Path, candidate: Path, provider: Provider, flags: tuple[bool, bool]
) -> dict[str, Any]:
    result = subprocess.run(
        [client],
        cwd=candidate,
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    expected = trace(provider, *flags)
    warnings = [
        line
        for line in result.stderr.splitlines()
        if f"weak version `{_VERSION}' not found" in line
    ]
    errors = [line for line in result.stderr.splitlines() if line not in warnings]
    if expected[0] == 0:
        stdout = " ".join(map(str, expected[1:4])) + "\n"
        valid = not errors and result.stdout == stdout
    else:
        message = (
            f"version `{_VERSION}' not found"
            if expected[0] == 1
            else f"undefined symbol: {HOOK}, version {_VERSION}"
        )
        valid = not result.stdout and len(errors) == 1 and message in errors[0]
    valid = valid and len(warnings) == expected[4]
    if result.returncode != expected[0] or not valid:
        raise ValueError(
            f"{client.name}/{candidate}: expected {expected}, observed {result}"
        )
    return {"trace": expected, "diagnostic": result.stderr}


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _build_provider(old, compiler, RELEASED, lifecycle=True)
    clients = {}
    baseline = {}
    frozen = {}
    for weak_import in (False, True):
        hard = _freeze(old, weak_import)
        soft = old / client_name(True, weak_import)
        edit = weaken_version_need(hard, soft, _DEPENDENCY, _VERSION)
        soft.chmod(hard.stat().st_mode)
        for weak_need, client in ((False, hard), (True, soft)):
            flags = weak_need, weak_import
            frozen[flags] = client
            audit = _audit_client(client, weak_need=weak_need, weak_import=weak_import)
            if weak_need:
                audit["version_flag_edit"] = edit
            clients[client.name] = audit
            baseline[client.name] = _observe(client, old, RELEASED, flags)
    lookup = compile_frozen_client(old, "lookup", _LOOKUP, extra_flags=("-ldl",))
    lookup_hash = sha256(lookup.read_bytes()).digest()
    if observe_frozen_client(lookup, old) != (RELEASED.default_first,):
        raise ValueError("unexpected released default TLS initializer")
    sectionless = root / "sectionless"
    sectionless.mkdir()
    old_without_sections = _without_sections(old, sectionless)
    rows: dict[str, dict[str, Any]] = {}
    schedule_client = (False, True)
    audit_clients = (schedule_client,) if compact else CLIENTS
    for provider in VARIANTS:
        candidate = root / provider.name
        elf = _build_provider(
            candidate,
            compiler,
            provider,
            control=provider == RELEASED,
            lifecycle=True,
            register_legacy=provider != WITHOUT_REGISTRATION,
        )
        if elf["elf_sha256"] == release["elf_sha256"]:
            raise ValueError(f"{candidate}: expected distinct replacement ELF")
        stripped = _without_sections(candidate, sectionless)
        topology = RELEASED if provider == WITHOUT_REGISTRATION else provider
        l0 = _compare(old, candidate, topology)
        sectionless_l0 = _compare(old_without_sections, stripped, topology)
        if _diagnostic_projection(l0) != _diagnostic_projection(sectionless_l0):
            raise ValueError(f"{candidate}: sectionless ELF changed L0 diagnostics")
        default = observe_frozen_client(lookup, candidate)
        if default != (provider.default_first,) or default != observe_frozen_client(
            lookup, stripped
        ):
            raise ValueError(f"{candidate}: unexpected default initializer")
        observations = {}
        for flags in audit_clients:
            client = frozen[flags]
            result = _observe(client, candidate, provider, flags)
            if result != _observe(client, stripped, provider, flags):
                raise ValueError(
                    f"{candidate}/{client.name}: sectionless ELF changed loader outcome"
                )
            observations[client.name] = {
                **result,
                "compatible": result["trace"] == baseline[client.name]["trace"],
            }
        rows[provider.name] = {
            "elf": elf,
            "L0": l0,
            "sectionless_L0": sectionless_l0,
            "default_lookup": default[0],
            "clients": observations,
        }
        if provider in (RELEASED, WITHOUT_REGISTRATION):
            l2 = compare_stripped_cxx(
                old, candidate, candidate, headers=True, expected=0
            )
            if l2["verdict"] != "NO_CHANGE":
                raise ValueError(f"{candidate}: unexpected L2 verdict {l2['verdict']}")
            rows[provider.name]["L2"] = {
                "verdict": l2["verdict"],
                "diagnostics": l2["changes"],
            }

    if _diagnostic_projection(rows[RELEASED.name]["L2"]) != _diagnostic_projection(
        rows[WITHOUT_REGISTRATION.name]["L2"]
    ):
        raise ValueError(
            "L2 diagnostics differ between the lifecycle control and change"
        )
    if lookup_hash != sha256(lookup.read_bytes()).digest() or any(
        sha256(p.read_bytes()).hexdigest() != clients[p.name]["sha256"]
        for p in frozen.values()
    ):
        raise ValueError("frozen TLS client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "minimal_probes": [client_name(*schedule_client), "default_lookup"],
        "glibc": native_glibc_version(),
        "provider_compiler": compiler,
        "release": release,
        "release_clients": baseline,
        "clients": clients,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
