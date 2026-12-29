# SPDX-License-Identifier: Apache-2.0
"""Replay version requirements at both edges of an ELF dependency chain."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_transitive_need import (
    AUXES,
    FALLBACKS,
    PROFILES,
    REPRESENTATIVES,
    Aux,
    Fallback,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_lazy_plt import _consumer
from abiforge.run.sysv_cxx_guard_needed_version import _freeze, require_strong_seed_need
from abiforge.run.sysv_cxx_guard_unversioned_need import _freeze_startup
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx


def _aux(folder: Path, shape: Aux, *, release: bool = False) -> dict[str, Any]:
    flags: tuple[str, ...] = ("-Wl,-soname,libaux.so",)
    if shape != "plain":
        script = folder.parent / f"aux-{shape}.map"
        nodes = {
            "retained": "AUX_1 { global: aux_seed; };",
            "hole": "AUX_1 {}; AUX_2 { global: aux_seed; };",
            "wrong-node": "AUX_2 { global: aux_seed; };",
        }
        script.write_text(nodes[shape] + "\n", encoding="utf-8")
        flags += (f"-Wl,--version-script={script}",)
    body = "return 17;" if release else "int volatile value = 17; return value;"
    # Keep a libc version need in every auxiliary provider. The plain provider
    # has an unversioned aux_seed and no VERDEF, but still has a VERSYM table.
    return _build(
        folder,
        Source(
            'extern "C" int aux_seed();\n',
            f'#include "api.h"\n#include <unistd.h>\n'
            f'int aux_seed() {{ (void)getpid(); {body} }}\n',
            is_cxx=True,
        ),
        extra_flags=flags,
    )


def _fallback(
    folder: Path, shape: Fallback, aux: Path, *, release: bool = False
) -> dict[str, Any]:
    flags: tuple[str, ...] = (
        "-Wl,-soname,libfallback.so",
        "-Wl,-rpath,$ORIGIN",
        "-Wl,-z,lazy",
        "-Wl,--push-state,--no-as-needed",
        str(aux / "libpilot.so"),
        "-Wl,--pop-state",
    )
    if shape != "needs-only":
        script = folder.parent / f"fallback-{shape}.map"
        nodes = (
            "SEED_1 { global: guard_seed; };" if shape == "retained" else "SEED_2 {};"
        )
        script.write_text(nodes + "\n", encoding="utf-8")
        flags += (f"-Wl,--version-script={script}",)
    body = (
        "return aux_seed();"
        if release
        else "int volatile value = aux_seed(); return value;"
    )
    return _build(
        folder,
        Source(
            'extern "C" int guard_seed();\n',
            f'#include "api.h"\nextern "C" int aux_seed();\nint guard_seed() {{ {body} }}\n',
            is_cxx=True,
        ),
        extra_flags=flags,
    )


def _audit(
    folder: Path, seed: str, required: str, export: str, wanted: set[str]
) -> dict[str, Any]:
    binary = folder / "libpilot.so"
    dynamic = _readelf(binary, "--dynamic")
    if ("(VERDEF)" in dynamic) != bool(wanted) or (
        bool(wanted) and "(VERSYM)" not in dynamic
    ):
        raise ValueError(f"{binary}: unexpected version-definition table")
    versions = _readelf(binary, "--version-info")
    definitions = versions.partition("Version definition section")[2].partition(
        "Version needs section"
    )[0]
    found = {
        word
        for word in (f"{required}_1", f"{required}_2")
        if f"Name: {word}" in definitions
    }
    exports = [
        line.split()[-1]
        for line in _readelf(binary, "--dyn-syms").splitlines()
        if (line.split() and line.split()[-1].partition("@")[0] == seed)
    ]
    if found != wanted or exports != [export]:
        raise ValueError(
            f"{binary}: expected nodes {wanted} and export {export}, found {found}, {exports}"
        )
    result = {
        "version_info": versions,
        "seed_export": export,
        "has_verdef": bool(wanted),
        "has_versym": "(VERSYM)" in dynamic,
    }
    if seed == "guard_seed":
        needs = versions.partition("File: libaux.so")[2].partition("File: ")[0]
        relocations = _readelf(binary, "--relocs").splitlines()
        if (
            not any(
                "Name: AUX_1 Flags: none " in " ".join(line.split())
                for line in needs.splitlines()
            )
            or "(VERNEED)" not in dynamic
            or "(VERSYM)" not in dynamic
        ):
            raise ValueError(f"{binary}: expected a strong AUX_1 requirement")
        if not any(
            "R_X86_64_JUMP_SLOT" in line and " aux_seed@AUX_1 " in line
            for line in relocations
        ):
            raise ValueError(f"{binary}: expected the versioned auxiliary PLT slot")
        result["has_verneed"] = True
    return result


def _stage(folder: Path, consumer: Path, fallback: Path, aux: Path) -> None:
    folder.mkdir()
    for target, source in (
        ("consumer", consumer),
        ("fallback", fallback),
        ("aux", aux),
    ):
        (folder / f"lib{target}.so").hardlink_to(source / "libpilot.so")


def _observe(
    client: Path, stage: Path, lazy: bool, *, startup: bool = False
) -> dict[str, Any]:
    env = {**os.environ, "LC_ALL": "C"}
    env.pop("LD_BIND_NOW", None)
    if startup:
        env["LD_LIBRARY_PATH"] = str(stage)
    args: list[str | Path] = (
        [client] if startup else [client, "lazy" if lazy else "now", "none"]
    )
    run = subprocess.run(
        args,
        cwd=stage,
        text=True,
        capture_output=True,
        env=env,
        check=False,
        timeout=10,
    )
    output, diagnostic = run.stdout.splitlines(), run.stderr.strip()
    result: tuple[int, ...]
    entered = bool(output) and (
        output[0] == "main" if startup else output[0].startswith("loaded ")
    )
    if run.returncode == 0 and len(output) == 2 and entered:
        if startup:
            marker, value = output[1].split()
            if marker != "cached":
                raise ValueError(f"{stage}: unexpected startup marker {output}")
            result = (1, 0, int(value))
        else:
            marker, value, owner = output[1].split()
            if marker != "called":
                raise ValueError(f"{stage}: unexpected dlopen marker {output}")
            result = (1, 0, int(value), int(owner), int(output[0].split()[1]))
    elif run.returncode == (1 if startup else 5) and not output:
        if "SEED_1' not found" in diagnostic and "libfallback.so:" in diagnostic:
            failure = 1
        elif "AUX_1' not found" in diagnostic and "libaux.so:" in diagnostic:
            failure = 2
        elif not startup and "undefined symbol: aux_seed, version AUX_1" in diagnostic:
            failure = 3
        else:
            raise ValueError(f"{stage}: unrecognized load failure {diagnostic}")
        result = (0, failure, -1) if startup else (0, failure, -1, -1, -1)
    elif (
        run.returncode == 127
        and entered
        and len(output) == 1
        and "undefined symbol: aux_seed, version AUX_1" in diagnostic
    ):
        result = (1, 4, -1) if startup else (1, 4, -1, -1, 0)
    else:
        raise ValueError(
            f"{stage}: unexpected native outcome {run.returncode}: {output}, {diagnostic}"
        )
    fallback_warning = "libfallback.so: no version information available" in diagnostic
    aux_warning = "libaux.so: no version information available" in diagnostic
    if startup:
        result += int(fallback_warning), int(aux_warning)
    elif fallback_warning or aux_warning or (run.returncode == 0 and diagnostic):
        raise ValueError(f"{stage}: unexpected dlopen warning {diagnostic}")
    return {
        "trace": result,
        "process_status": run.returncode,
        "loader_diagnostic": diagnostic,
    }


def _levels(
    old: Path, new: Path, shape: Fallback | Aux, version: str, seed: str
) -> dict[str, Any]:
    expected: set[tuple[str, str]] = set()
    if shape != "retained":
        expected.add(("soname_bump_recommended", "DT_SONAME"))
    if shape == "hole":
        expected.update(
            {
                ("symbol_moved_version_node", seed),
                ("symbol_version_defined_added", f"{version}_2"),
            }
        )
    elif shape != "retained":
        expected.add(("symbol_version_node_removed", f"{version}_1"))
        expected.add(
            ("symbol_version_defined_added", f"{version}_2")
            if shape == "wrong-node"
            else ("version_script_missing", "<version-script>")
        )
    if shape == "wrong-node" and version == "AUX":
        expected.add(("symbol_moved_version_node", seed))
    levels = {}
    for level, headers in (("L0", False), ("L2", True)):
        code = 4 if expected else (0 if headers else 1)
        verdict = (
            "BREAKING" if expected else ("NO_CHANGE" if headers else "UNCONFIRMED")
        )
        report = compare_stripped_cxx(old, new, new, headers=headers, expected=code)
        changes = report["changes"]
        if (
            report["verdict"] != verdict
            or len(changes) != len(expected)
            or {(c["kind"], c["symbol"]) for c in changes} != expected
        ):
            raise ValueError(
                f"{new}/{level}: unexpected {report['verdict']}, {changes}"
            )
        levels[level] = {"verdict": verdict, "diagnostics": changes}
    return levels


def _measure(
    client: Path, stage: Path, p: Profile, *, startup: bool = False
) -> dict[str, Any]:
    result = _observe(client, stage, p.lazy, startup=startup)
    expected = p.startup if startup else p.trace
    if result["trace"] != expected:
        raise ValueError(
            f"{p.name}: unexpected native evidence {result}, expected {expected}"
        )
    return result


def _fallback_symbols(folder: Path, shape: Fallback) -> dict[str, Any]:
    wanted = (
        {"SEED_1"}
        if shape == "retained"
        else {"SEED_2"}
        if shape == "wrong-node"
        else set()
    )
    export = "guard_seed@@SEED_1" if shape == "retained" else "guard_seed"
    return _audit(folder, "guard_seed", "SEED", export, wanted)


def _aux_symbols(folder: Path, shape: Aux) -> dict[str, Any]:
    wanted = {
        "retained": {"AUX_1"},
        "plain": set(),
        "hole": {"AUX_1", "AUX_2"},
        "wrong-node": {"AUX_2"},
    }[shape]
    export = {
        "retained": "aux_seed@@AUX_1",
        "plain": "aux_seed",
        "hole": "aux_seed@@AUX_2",
        "wrong-node": "aux_seed@@AUX_2",
    }[shape]
    result = _audit(folder, "aux_seed", "AUX", export, wanted)
    if not result["has_versym"] or "File: libc.so.6" not in result["version_info"]:
        raise ValueError(f"{folder}: expected an auxiliary libc version requirement")
    return result


def replay(
    root: Path, *, client_compiler: str, compact: bool = False
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old_aux, old_fallback, consumer = (
        root / name for name in ("released-aux", "released-fallback", "consumer")
    )
    released_aux = _aux(old_aux, "retained", release=True)
    released_fallback = _fallback(old_fallback, "retained", old_aux, release=True)
    consumer_elf = _consumer(consumer, old_fallback, versioned=True)
    require_strong_seed_need(consumer_elf)
    _stage(root / "release", consumer, old_fallback, old_aux)
    client = _freeze(root, client_compiler)
    startup = _freeze_startup(root, client_compiler, root / "release")
    digests = {
        binary.name: sha256(binary.read_bytes()).hexdigest()
        for binary in (client, startup)
    }
    baselines = {
        mode: _measure(client, root / "release", Profile("retained", "retained", mode))
        for mode in (False, True)
    }
    startup_baseline = _measure(
        startup, root / "release", Profile("retained", "retained", True), startup=True
    )

    fallbacks = {}
    for fallback_name in FALLBACKS:
        directory = root / f"fallback-{fallback_name}"
        elf = _fallback(directory, fallback_name, old_aux)
        if (
            elf["header_sha256"] != released_fallback["header_sha256"]
            or elf["elf_sha256"] == released_fallback["elf_sha256"]
        ):
            raise ValueError(
                f"{directory}: expected revised ELF and stable fallback header"
            )
        fallbacks[fallback_name] = {
            "elf": {**elf, **_fallback_symbols(directory, fallback_name)},
            **_levels(old_fallback, directory, fallback_name, "SEED", "guard_seed"),
        }
    auxiliaries = {}
    for aux_name in AUXES:
        directory = root / f"aux-{aux_name}"
        elf = _aux(directory, aux_name)
        if (
            elf["header_sha256"] != released_aux["header_sha256"]
            or elf["elf_sha256"] == released_aux["elf_sha256"]
        ):
            raise ValueError(
                f"{directory}: expected revised ELF and stable auxiliary header"
            )
        auxiliaries[aux_name] = {
            "elf": {**elf, **_aux_symbols(directory, aux_name)},
            **_levels(old_aux, directory, aux_name, "AUX", "aux_seed"),
        }

    startups = {}
    for fallback in FALLBACKS:
        (root / fallback).mkdir()
        for aux in AUXES:
            stage = root / fallback / aux
            _stage(stage, consumer, root / f"fallback-{fallback}", root / f"aux-{aux}")
            result = _measure(
                startup, stage, Profile(fallback, aux, True), startup=True
            )
            startups[f"{fallback}/{aux}"] = {
                **result,
                "call_compatible": result["trace"][:3] == startup_baseline["trace"][:3],
            }

    rows = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        result = _measure(client, root / p.fallback / p.aux, p)
        baseline = baselines[p.lazy]["trace"]
        rows[p.name] = {
            "fallback": p.fallback,
            "aux": p.aux,
            "baseline": baseline,
            "compatible": result["trace"] == baseline,
            **result,
        }
    for p in PROFILES:
        if p.name in rows:
            row, rep = rows[p.name], rows[p.representative.name]
            if any(
                row[k] != rep[k]
                for k in ("trace", "compatible", "loader_diagnostic", "process_status")
            ):
                raise ValueError(f"{p.name}: representative lost a native observation")
    for binary in (client, startup):
        if sha256(binary.read_bytes()).hexdigest() != digests[binary.name]:
            raise ValueError(f"{binary}: frozen client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digests,
        "consumer": consumer_elf,
        "release": {
            "fallback": {
                **released_fallback,
                **_fallback_symbols(old_fallback, "retained"),
            },
            "aux": {**released_aux, **_aux_symbols(old_aux, "retained")},
        },
        "fallbacks": fallbacks,
        "auxiliaries": auxiliaries,
        "startup_release": startup_baseline,
        "startup": startups,
        "release_traces": {"now": baselines[False], "lazy": baselines[True]},
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "trace_columns": [
            "loaded",
            "failure",
            "cached_value",
            "final_plt_owner",
            "prior_plt_owner",
        ],
        "startup_trace_columns": [
            "entered_main",
            "failure",
            "cached_value",
            "fallback_warning",
            "aux_warning",
        ],
        "failure_values": {
            "none": 0,
            "SEED_1_node_missing": 1,
            "AUX_1_node_missing": 2,
            "eager_aux_symbol_missing": 3,
            "lazy_aux_symbol_missing": 4,
        },
        "owner_values": {"consumer": 0, "needed_provider": 1},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build, client_compiler=args.client_compiler, compact=args.compact
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
