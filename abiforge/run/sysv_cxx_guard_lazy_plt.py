# SPDX-License-Identifier: Apache-2.0
"""Replay PLT initializer binding independently of eagerly relocated static data."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_lazy_plt import PROFILES, Profile
from abiforge.model.sysv_cxx_guard_versioned_plt import (
    PROFILES as VERSIONED_PROFILES,
    Exports,
    Profile as VersionedProfile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_relocations import RELOCATION_OBSERVER
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_sharing import _audit
from abiforge.run.sysv_cxx_reports import compare_undeclared_additions

GUARD = "_ZGVZ7guardedvE5value"
STORAGE = "_ZZ7guardedvE5value"

_CONSUMER = """\
extern "C" int guard_seed();
[[gnu::always_inline]] inline int& guarded() {
    static int value = guard_seed();
    return value;
}
extern "C" int cached() { return guarded(); }
extern "C" int warm() { return guard_seed(); }
"""

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

namespace {
RELOCATION_OBSERVER_SOURCE

int owner(const void* value) {
    Dl_info info{};
    if (!value || !dladdr(value, &info) || !info.dli_fname) return -1;
    const char* slash = std::strrchr(info.dli_fname, '/');
    const char* name = slash ? slash + 1 : info.dli_fname;
    if (!std::strcmp(name, "libconsumer.so")) return 0;
    if (!std::strcmp(name, "libfallback.so")) return 1;
    return !std::strcmp(name, "liblate.so") ? 2 : -1;
}
}

int main(int argc, char** argv) {
    if (argc != 3 && argc != 4) return 2;
    const bool versioned = argc == 4;
    if (versioned && std::strcmp(argv[3], "versioned")) return 2;
    const bool eager = !std::strcmp(argv[1], "now");
    const bool warm = !std::strcmp(argv[1], "lazy-warm");
    const bool global = !std::strcmp(argv[2], "global");
    if (!eager && !warm && std::strcmp(argv[1], "lazy-cold")) return 2;
    if (!global && std::strcmp(argv[2], "local")) return 2;
    void* consumer = dlopen("./libconsumer.so", (eager ? RTLD_NOW : RTLD_LAZY) | RTLD_LOCAL);
    if (!consumer) return 3;
    using Call = int (*)();
    auto cached = reinterpret_cast<Call>(dlsym(consumer, "cached"));
    auto warmup = reinterpret_cast<Call>(dlsym(consumer, "warm"));
    if (!cached || !warmup || dlsym(RTLD_DEFAULT, "guard_seed")) return 4;
    const void* guard = bound_object(consumer, "GUARD_SYMBOL");
    const void* storage = bound_object(consumer, "STORAGE_SYMBOL");
    if (owner(guard) != 0 || owner(storage) != 0) return 5;
    const auto plt = [&] { return relocation_target(consumer, "guard_seed", R_X86_64_JUMP_SLOT); };
    const int initial = owner(plt());
    const int warmed = warm ? warmup() : -1;
    const void* before = plt();

    void* late = dlopen("./liblate.so", RTLD_NOW | (global ? RTLD_GLOBAL : RTLD_LOCAL));
    if (!late) return 6;
    Lmid_t consumer_id, late_id;
    if (dlinfo(consumer, RTLD_DI_LMID, &consumer_id) || dlinfo(late, RTLD_DI_LMID, &late_id)
        || consumer_id != LM_ID_BASE || late_id != LM_ID_BASE) return 6;
    auto marker = reinterpret_cast<Call>(dlsym(late, "late_marker"));
    const bool visible = dlsym(RTLD_DEFAULT, "late_marker") != nullptr;
    if (!marker || marker() != 11 || visible != global) return 7;
    const auto default_seed = versioned ? reinterpret_cast<Call>(dlsym(late, "guard_seed")) : nullptr;
    const auto seed_v1 = versioned ? reinterpret_cast<Call>(dlvsym(late, "guard_seed", "SEED_1")) : nullptr;
    const auto seed_v2 = versioned ? reinterpret_cast<Call>(dlvsym(late, "guard_seed", "SEED_2")) : nullptr;
    const void* after = plt();
    if (before != after || guard != bound_object(consumer, "GUARD_SYMBOL")
        || storage != bound_object(consumer, "STORAGE_SYMBOL")) return 8;
    const int first = cached();
    const int again = cached();
    if (guard != bound_object(consumer, "GUARD_SYMBOL")
        || storage != bound_object(consumer, "STORAGE_SYMBOL")) return 8;
    std::printf("%d %d %d %d %d %d %d %d %d %d %d", visible, initial,
                owner(before), owner(after), owner(plt()), owner(guard), owner(storage),
                2, warmed, first, again);
    if (versioned)
        std::printf(" %d %d %d", default_seed ? default_seed() : -1,
                    seed_v1 ? seed_v1() : -1, seed_v2 ? seed_v2() : -1);
    std::putchar('\n');
}
"""


_CALL_TRACE_COLUMNS = (
    "late_visible",
    "plt_initial_owner",
    "plt_before_late_owner",
    "plt_after_late_owner",
    "plt_after_call_owner",
    "guard_owner",
    "storage_owner",
    "preserved_data_relocations",
    "warm_call_result",
    "first_cached_result",
    "second_cached_result",
)
_VERSION_TRACE_COLUMNS = ("late_default", "late_seed_1", "late_seed_2")


def _consumer(
    folder: Path, fallback: Path, *, versioned: bool = False
) -> dict[str, Any]:
    artifact = _build(
        folder,
        Source(
            'extern "C" int cached();\nextern "C" int warm();\n', _CONSUMER, is_cxx=True
        ),
        extra_flags=(
            "-fno-gnu-unique",
            "-fplt",
            "-Wl,-z,lazy",
            "-Wl,-rpath,$ORIGIN",
            "-Wl,--push-state,--no-as-needed",
            str(fallback / "libpilot.so"),
            "-Wl,--pop-state",
        ),
    )
    binary = folder / "libpilot.so"
    relocations = _readelf(binary, "--relocs").splitlines()
    dynamic = _readelf(binary, "--dynamic")
    required = "guard_seed@SEED_1" if versioned else "guard_seed"
    matches = [line.strip() for line in relocations if f" {required} " in line]
    version_needs = _readelf(binary, "--version-info") if versioned else ""
    fallback_needs = version_needs.partition("File: libfallback.so")[2].partition(
        "File: "
    )[0]
    if versioned and "Name: SEED_1" not in fallback_needs:
        raise ValueError(
            f"{binary}: missing the SEED_1 requirement on the fallback DSO"
        )
    if (
        len(matches) != 1
        or "R_X86_64_JUMP_SLOT" not in matches[0]
        or "[libfallback.so]" not in dynamic
        or any("(FLAGS" in line and "NOW" in line for line in dynamic.splitlines())
    ):
        raise ValueError(
            f"{binary}: expected a lazy seed PLT slot and a local fallback"
        )
    return {
        **artifact,
        "data_symbols": _audit(binary, "weak", guard=GUARD, storage=STORAGE),
        "seed_relocation": matches[0],
        **({"version_needs": version_needs} if versioned else {}),
    }


def _late(folder: Path, *, exposed: bool, release: bool = False) -> dict[str, Any]:
    visibility = "default" if exposed else "hidden"
    marker = "return 11;" if release else "int volatile value = 11; return value;"
    header = 'extern "C" int late_marker();\n'
    source = f"""#include "api.h"
extern "C" [[gnu::used, gnu::visibility("{visibility}")]] int guard_seed() {{ return 41; }}
extern "C" int late_marker() {{ {marker} }}
"""
    elf = _build(folder, Source(header, source, is_cxx=True))
    symbols = _readelf(folder / "libpilot.so", "--dyn-syms").splitlines()
    matches = [line.split() for line in symbols if line.endswith(" guard_seed")]
    if len(matches) != int(exposed) or (
        exposed
        and (
            matches[0][3:6] != ["FUNC", "GLOBAL", "DEFAULT"] or matches[0][-2] == "UND"
        )
    ):
        raise ValueError(f"{folder}: unexpected guard_seed function {matches}")
    return elf


_VERSIONED_ALIASES: dict[Exports, tuple[tuple[str, str, int], ...]] = {
    "hidden": (),
    "wrong": (("v2", "@@SEED_2", 73),),
    "matching": (("v1", "@@SEED_1", 41),),
    "dual": (("v1", "@SEED_1", 41), ("v2", "@@SEED_2", 73)),
}


def _build_fallback(
    folder: Path, *, versioned: bool, instrumented: bool = False
) -> dict[str, Any]:
    flags: tuple[str, ...] = ("-Wl,-soname,libfallback.so",)
    if versioned:
        script = folder.parent / "fallback.map"
        script.write_text("SEED_1 { global: guard_seed; };\n", encoding="utf-8")
        flags += (f"-Wl,--version-script={script}",)
    source = '#include "api.h"\n'
    if instrumented:
        source += 'extern "C" int fixture_seed_enter(int);\n'
    value = "fixture_seed_enter(17)" if instrumented else "17"
    source += f"int guard_seed() {{ return {value}; }}\n"
    elf = _build(
        folder,
        Source('extern "C" int guard_seed();\n', source, is_cxx=True),
        extra_flags=flags,
    )
    if versioned:
        binary = folder / "libpilot.so"
        if not any(
            line.endswith(" guard_seed@@SEED_1")
            for line in _readelf(binary, "--dyn-syms").splitlines()
        ):
            raise ValueError(f"{binary}: expected the versioned fallback export")
        elf["version_definitions"] = _readelf(binary, "--version-info")
    return elf


def _versioned_late(
    folder: Path, exports: Exports, *, release: bool = False, instrumented: bool = False
) -> dict[str, Any]:
    script = folder.parent / "late.map"
    if not script.exists():
        script.write_text(
            "SEED_1 { local: seed_impl_*; };\nSEED_2 {};\n", encoding="utf-8"
        )
    aliases = _VERSIONED_ALIASES[exports]
    header = 'extern "C" int late_marker();\n'
    source = '#include "api.h"\n'
    if instrumented:
        source += 'extern "C" int fixture_seed_enter(int);\n'
    marker_value = "fixture_seed_enter(11)" if instrumented else "11"
    marker = (
        f"return {marker_value};"
        if release
        else f"int volatile value = {marker_value}; return value;"
    )
    source += f"int late_marker() {{ {marker} }}\n"
    for impl, version, value in aliases:
        body = f"fixture_seed_enter({value})" if instrumented else str(value)
        source += f'extern "C" int seed_impl_{impl}() {{ return {body}; }}\n'
        source += f'__asm__(".symver seed_impl_{impl},guard_seed{version}");\n'
    elf = _build(
        folder,
        Source(header, source, is_cxx=True),
        extra_flags=(f"-Wl,--version-script={script}",),
    )
    binary = folder / "libpilot.so"
    matches = [
        line.split()
        for line in _readelf(binary, "--dyn-syms").splitlines()
        if " guard_seed@" in line
    ]
    expected = {f"guard_seed{version}" for _, version, _ in aliases}
    if {fields[-1] for fields in matches} != expected or any(
        fields[3:6] != ["FUNC", "GLOBAL", "DEFAULT"] or fields[-2] == "UND"
        for fields in matches
    ):
        raise ValueError(f"{folder}: expected {expected}, found {matches}")
    return {
        **elf,
        "seed_exports": sorted(expected),
        "version_definitions": _readelf(binary, "--version-info"),
    }


def _freeze(root: Path, compiler: str) -> Path:
    unit, binary = root / "frozen.cpp", root / "frozen"
    unit.write_text(
        _CLIENT.replace("RELOCATION_OBSERVER_SOURCE", RELOCATION_OBSERVER)
        .replace("GUARD_SYMBOL", GUARD)
        .replace("STORAGE_SYMBOL", STORAGE),
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "-O2", "-std=c++17", unit.name, "-ldl", "-o", binary.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(binary, "--dynamic")
    if any(
        name in dynamic for name in ("libconsumer.so", "libfallback.so", "liblate.so")
    ):
        raise ValueError(f"{binary}: fixture DSOs must enter through dlopen")
    return binary


def _stage(folder: Path, consumer: Path, fallback: Path, late: Path) -> None:
    folder.mkdir()
    for name, source in (
        ("consumer", consumer),
        ("fallback", fallback),
        ("late", late),
    ):
        (folder / f"lib{name}.so").hardlink_to(source / "libpilot.so")


def _observe(
    client: Path, stage: Path, p: Profile | VersionedProfile
) -> tuple[int, ...]:
    env = os.environ.copy()
    # The requested dlopen mode controls the fixture.
    env.pop("LD_BIND_NOW", None)
    output = subprocess.check_output(
        [client, *p.arguments], cwd=stage, env=env, text=True, timeout=10
    )
    observed = tuple(map(int, output.split()))
    if observed != p.trace:
        raise ValueError(f"{stage}/{p.name}: measured {observed}, expected {p.trace}")
    return observed


def replay(
    root: Path, *, client_compiler: str, versioned: bool = False
) -> dict[str, Any]:
    profiles = VERSIONED_PROFILES if versioned else PROFILES
    root = root.resolve()
    root.mkdir()
    fallback, consumer, old = (
        root / name for name in ("fallback", "consumer", "released-late")
    )
    fallback_elf = _build_fallback(fallback, versioned=versioned)
    consumer_elf = _consumer(consumer, fallback, versioned=versioned)
    released = (
        _versioned_late(old, "hidden", release=True)
        if versioned
        else _late(old, exposed=False, release=True)
    )
    _stage(root / "release", consumer, fallback, old)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        p.arguments: _observe(frozen, root / "release", p)
        for p in profiles
        if p.exports == "hidden"
    }
    providers = {}
    for p in profiles:
        name = p.exports
        if name in providers:
            continue
        directory = root / f"provider-{name}"
        if isinstance(p, VersionedProfile):
            elf = _versioned_late(directory, p.exports)
        else:
            elf = _late(directory, exposed=p.exposed)
        if (
            elf["elf_sha256"] == released["elf_sha256"]
            or elf["header_sha256"] != released["header_sha256"]
        ):
            raise ValueError(f"{directory}: expected distinct ELF and stable header")
        _stage(root / name, consumer, fallback, directory)
        providers[name] = {
            "elf": elf,
            **compare_undeclared_additions(
                old,
                directory,
                {"guard_seed"} if name != "hidden" else set(),
                declaration="func",
            ),
        }
    rows = {}
    for p in profiles:
        trace = _observe(frozen, root / p.exports, p)
        baseline = baselines[p.arguments]
        rows[p.name] = {
            "exports": p.exports,
            "baseline": baseline,
            "trace": trace,
            "compatible": trace[: len(_CALL_TRACE_COLUMNS)]
            == baseline[: len(_CALL_TRACE_COLUMNS)],
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen lazy PLT client changed during replay")
    return {
        "scenario": "versioned" if versioned else "unversioned",
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "consumer": consumer_elf,
        "fallback": fallback_elf,
        "release": released,
        "providers": providers,
        "trace_columns": [
            *_CALL_TRACE_COLUMNS,
            *(_VERSION_TRACE_COLUMNS if versioned else ()),
        ],
        "owner_values": {"consumer": 0, "fallback": 1, "late": 2},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument(
        "--scenario", choices=("unversioned", "versioned"), default="unversioned"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build,
        client_compiler=args.client_compiler,
        versioned=args.scenario == "versioned",
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
