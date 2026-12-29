# SPDX-License-Identifier: Apache-2.0
"""Replay cross-DSO initialization with a shared object and independent guards."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_mixed_scope import (
    PROFILES as MIXED_SCOPE_PROFILES,
    Profile as MixedScopeProfile,
)
from abiforge.model.sysv_cxx_guard_sharing import GUARD, PROFILES, STORAGE, Profile
from abiforge.model.sysv_cxx_guard_weak_scope import (
    PROFILES as WEAK_SCOPE_PROFILES,
    Profile as WeakScopeProfile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_relocations import RELOCATION_OBSERVER
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx, observe_frozen_client
from abiforge.run.sysv_elf_tls_interposition import _stage

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

namespace {
int attempts[2];
int init_left() { ++attempts[0]; return 17; }
int init_right() { ++attempts[1]; return 29; }
int owner(const void* object) {
    Dl_info info{};
    if (!dladdr(object, &info) || !info.dli_fname) return -1;
    const char* slash = std::strrchr(info.dli_fname, '/');
    const char* name = slash ? slash + 1 : info.dli_fname;
    if (std::strcmp(name, "libleft.so") == 0) return 0;
    if (std::strcmp(name, "libright.so") == 0) return 1;
    return std::strcmp(name, "libthird.so") == 0 ? 2 : -1;
}

RELOCATION_OBSERVER_SOURCE

int load_third(int mode, void* left = nullptr, void* right = nullptr) {
    void* prior[] = {left, right};
    const void* guards[2]{};
    const void* storage[2]{};
    for (int i = 0; i < 2; ++i) {
        if (!prior[i]) continue;
        guards[i] = bound_object(prior[i], "GUARD_SYMBOL");
        storage[i] = bound_object(prior[i], "STORAGE_SYMBOL");
        if (!guards[i] || !storage[i]) return -1;
    }
    void* third = dlopen("./libthird.so", mode);
    Lmid_t third_id;
    if (!third || dlinfo(third, RTLD_DI_LMID, &third_id) || third_id != LM_ID_BASE) return -1;
    auto marker = reinterpret_cast<int (*)()>(dlsym(third, "third_marker"));
    if (!marker || marker() != 11) return -1;

    int checked = 0;
    for (int i = 0; i < 2; ++i) {
        if (!prior[i]) continue;
        if (guards[i] != bound_object(prior[i], "GUARD_SYMBOL") ||
            storage[i] != bound_object(prior[i], "STORAGE_SYMBOL")) return -1;
        checked += 2;
    }
    return checked;
}
}

int main(int argc, char** argv) {
    if (argc < 3 || argc > 7) return 1;
    const bool timing_case = argc == 7;
    const bool third_case = argc >= 6;
    if (third_case && std::strcmp(argv[5], "third") != 0) return 2;
    const bool guard_case = argc >= 5;
    if (guard_case && std::strcmp(argv[4], "guards") != 0) return 2;
    const bool scope_case = argc >= 4;
    const bool separate = !scope_case && std::strcmp(argv[1], "separate") == 0;
    const bool first_global = scope_case && std::strcmp(argv[1], "global") == 0;
    const bool load_right = scope_case && std::strcmp(argv[2], "load-right") == 0;
    const char* order = argv[scope_case ? 3 : 2];
    const bool right_first = std::strcmp(order, "right-first") == 0;
    if (!right_first && std::strcmp(order, "left-first") != 0) return 2;
    if (scope_case) {
        if ((!first_global && std::strcmp(argv[1], "local") != 0) ||
            (!load_right && std::strcmp(argv[2], "load-left") != 0)) return 2;
    } else if (!separate && std::strcmp(argv[1], "same") != 0) return 2;
    constexpr int local = RTLD_NOW | RTLD_LOCAL;
    const int first_mode = RTLD_NOW | (first_global ? RTLD_GLOBAL : RTLD_LOCAL);
    const bool between = timing_case && std::strcmp(argv[6], "between") == 0;
    const bool late = timing_case && std::strcmp(argv[6], "late") == 0;
    if (timing_case && !between && !late && std::strcmp(argv[6], "early") != 0) return 2;
    int preserved_relocations = 0;
    if (third_case) {
        if (load_right) return 2;
        if (!between && !late && load_third(first_mode) < 0) return 9;
    }
    void* left;
    void* right;
    if (load_right) {
        right = dlopen("./libright.so", first_mode);
        left = dlopen("./libleft.so", local);
    } else {
        left = dlopen("./libleft.so", third_case ? local : first_mode);
        if (!left) return 3;
        if (between) preserved_relocations = load_third(first_mode, left);
        if (preserved_relocations < 0) return 9;
        right = separate ? dlmopen(LM_ID_NEWLM, "./libright.so", local)
                         : dlopen("./libright.so", local);
    }
    if (!left || !right) return 3;
    if (late) preserved_relocations = load_third(first_mode, left, right);
    if (preserved_relocations < 0) return 9;
    Lmid_t left_id, right_id;
    if (dlinfo(left, RTLD_DI_LMID, &left_id) || dlinfo(right, RTLD_DI_LMID, &right_id))
        return 4;
    if (left_id != LM_ID_BASE || (left_id != right_id) != separate) return 5;
    using Access = int* (*)(int (*)());
    auto get_left = reinterpret_cast<Access>(dlsym(left, "left_value"));
    auto get_right = reinterpret_cast<Access>(dlsym(right, "right_value"));
    if (!get_left || !get_right) return 6;

    int* first = right_first ? get_right(init_right) : get_left(init_left);
    const int initial = *first;
    int* second = right_first ? get_left(init_left) : get_right(init_right);
    if (scope_case) {
        const char* first_symbol = third_case ? "third_marker" : (load_right ? "right_value" : "left_value");
        const bool visible = dlsym(RTLD_DEFAULT, first_symbol) != nullptr;
        if (visible != first_global) return 7;
        std::printf("%d %d %d %d %d %d %d %d %d %d", visible, load_right,
                    first == second, initial, *first, *second,
                    attempts[right_first], attempts[!right_first], owner(first), owner(second));
        if (guard_case) {
            const void* left_guard = bound_object(left, "GUARD_SYMBOL");
            const void* right_guard = bound_object(right, "GUARD_SYMBOL");
            const void* first_storage = bound_object(right_first ? right : left, "STORAGE_SYMBOL");
            const void* second_storage = bound_object(right_first ? left : right, "STORAGE_SYMBOL");
            if (first_storage != first || second_storage != second) return 8;
            if (!left_guard || !right_guard) return 8;
            const void* first_guard = right_first ? right_guard : left_guard;
            const void* second_guard = right_first ? left_guard : right_guard;
            std::printf(" %d %d %d", first_guard == second_guard, owner(first_guard),
                        owner(second_guard));
        }
        if (timing_case) std::printf(" %d", preserved_relocations);
        std::putchar('\n');
        return 0;
    }
    std::printf("%d %d %d %d %d %d %d\n", separate, first == second,
                initial, *first, *second, attempts[right_first], attempts[!right_first]);
}
"""

_IMPLEMENTATION = """\
#include "api.h"

[[gnu::always_inline]] inline int* guarded(Initializer init) {
    static int value = init();
    return &value;
}

extern "C" int* SIDE_value(Initializer init) {
    BODY
}
"""


Binding = Literal["unique", "local", "weak"]


def _audit(
    binary: Path, binding: Binding, *, guard: str = GUARD, storage: str = STORAGE
) -> dict[str, str]:
    symbols = {}
    table = _readelf(binary, "--dyn-syms")
    for name, size in ((guard, 8), (storage, 4)):
        matches = [
            line.split() for line in table.splitlines() if line.endswith(f" {name}")
        ]
        if name == guard and binding == "local":
            if matches:
                raise ValueError(f"{binary}: unexpectedly exported guard {matches}")
            continue
        [fields] = matches
        observed = " ".join(fields[4:-3])
        allowed = {"WEAK"} if binding == "weak" else {"UNIQUE", "<OS specific>: 10"}
        if (
            fields[2:4] != [str(size), "OBJECT"]
            or observed not in allowed
            or fields[-3] != "DEFAULT"
            or fields[-2] == "UND"
        ):
            raise ValueError(f"{binary}: unexpected guard or storage symbol {fields}")
        symbols[name] = "WEAK" if binding == "weak" else "GNU_UNIQUE"
    relocations = _readelf(binary, "--relocs")
    for name in symbols:
        if not any(
            "R_X86_64_GLOB_DAT" in line and f" {name} " in line
            for line in relocations.splitlines()
        ):
            raise ValueError(f"{binary}: missing dynamic relocation to {name}")
    if binding == "local" and any(
        f" {guard} " in line for line in relocations.splitlines()
    ):
        raise ValueError(f"{binary}: local guard still has a dynamic symbol relocation")
    return symbols


def _provider(
    root: Path,
    directory: Path,
    side: str,
    *,
    binding: Binding = "unique",
    release: bool = False,
) -> dict[str, Any]:
    header = (
        f'using Initializer = int (*)();\nextern "C" int* {side}_value(Initializer);\n'
    )
    body = (
        "return guarded(init);"
        if release
        else "int* volatile ptr = guarded(init); return ptr;"
    )
    flags: tuple[str, ...] = ()
    if binding == "local":
        flags = (f"-Wl,--version-script={root / 'guard.map'}",)
    elif binding == "weak":
        flags = ("-fno-gnu-unique",)
    artifact = _build(
        directory,
        Source(
            header,
            _IMPLEMENTATION.replace("SIDE", side).replace("BODY", body),
            is_cxx=True,
        ),
        extra_flags=flags,
    )
    return {**artifact, "symbols": _audit(directory / "libpilot.so", binding)}


def _freeze(root: Path, compiler: str) -> Path:
    unit = root / "frozen.cpp"
    unit.write_text(
        _CLIENT.replace("RELOCATION_OBSERVER_SOURCE", RELOCATION_OBSERVER)
        .replace("GUARD_SYMBOL", GUARD)
        .replace("STORAGE_SYMBOL", STORAGE),
        encoding="utf-8",
    )
    binary = root / "frozen"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", unit.name, "-ldl", "-o", binary.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(binary, "--dynamic")
    if any(name in dynamic for name in ("libleft.so", "libright.so", "libthird.so")):
        raise ValueError(f"{binary}: a provider became a startup dependency")
    return binary


def _observe(frozen: Path, stage: Path, p: Profile) -> tuple[int, ...]:
    measured = observe_frozen_client(frozen, stage, *p.arguments[1:])
    if measured != p.trace:
        raise ValueError(f"{stage}/{p.name}: observed {measured}, expected {p.trace}")
    return measured


def _levels(old: Path, new: Path, *, localized: bool) -> dict[str, Any]:
    levels = {}
    for level, headers, control_exit in (("L0", False, 1), ("L2", True, 0)):
        report = compare_stripped_cxx(
            old, new, new, headers=headers, expected=4 if localized else control_exit
        )
        verdict = (
            "BREAKING" if localized else ("NO_CHANGE" if headers else "UNCONFIRMED")
        )
        expected = {("var_removed_elf_only", GUARD)} if localized else set()
        if headers:
            expected.add(("exported_not_public", STORAGE))
            if not localized:
                expected.add(("exported_not_public", GUARD))
        elif localized:
            expected.add(("public_surface_shrank", "<surface>"))
        diagnostics = report["changes"]
        if (
            report["verdict"] != verdict
            or len(diagnostics) != len(expected)
            or {(c["kind"], c["symbol"]) for c in diagnostics} != expected
        ):
            raise ValueError(
                f"{new}/{level}: unexpected report {report['verdict']}, {diagnostics}"
            )
        levels[level] = {"verdict": verdict, "diagnostics": diagnostics}
    return levels


def replay(root: Path, *, client_compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    (root / "guard.map").write_text(f"{{ local: {GUARD}; }};\n", encoding="utf-8")
    left, old = root / "left", root / "released-right"
    left_elf = _provider(root, left, "left", release=True)
    old_elf = _provider(root, old, "right", release=True)
    release = root / "release"
    _stage(release, left, old)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        p.name: _observe(frozen, release, p) for p in PROFILES if not p.localized
    }
    providers = {}
    bindings: tuple[Binding, ...] = ("unique", "local")
    for mode in bindings:
        folder = root / f"{mode}-right"
        elf = _provider(root, folder, "right", binding=mode)
        if (
            elf["elf_sha256"] == old_elf["elf_sha256"]
            or elf["header_sha256"] != old_elf["header_sha256"]
        ):
            raise ValueError(f"{folder}: expected revised code and a stable API header")
        _stage(root / mode, left, folder)
        providers[mode] = {
            "elf": elf,
            **_levels(old, folder, localized=mode == "local"),
        }

    rows = {}
    for p in PROFILES:
        name = p.arguments[0]
        baseline = baselines[Profile(False, p.separate, p.right_first).name]
        trace = _observe(frozen, root / name, p)
        rows[p.name] = {
            "provider": name,
            "baseline": baseline,
            "trace": trace,
            "compatible": trace == baseline,
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen guard-sharing client changed during replay")
    return {
        "glibc": native_glibc_version(),
        "frozen_sha256": digest,
        "client_compiler": client_compiler,
        "left": left_elf,
        "released_right": old_elf,
        "providers": providers,
        "trace_columns": [
            "separate_namespace",
            "same_storage",
            "first_result",
            "first_after_second",
            "second_result",
            "first_attempts",
            "second_attempts",
        ],
        "rows": rows,
    }


def _weak_scope_levels(old: Path, new: Path, *, weak: bool) -> dict[str, Any]:
    kind = "symbol_binding_lost_unique"
    l0 = compare_stripped_cxx(
        old,
        new,
        new,
        headers=False,
        expected=1,
        unconfirmed_kinds=(kind,) if weak else (),
    )
    l2 = compare_stripped_cxx(old, new, new, headers=True, expected=0)
    binding_findings = {item["symbol"]: item["description"] for item in l0["changes"]}
    descriptions = (
        {
            name: f"Symbol binding lost GNU_UNIQUE: {name} — namespace-local coalescing removed"
            for name in (GUARD, STORAGE)
        }
        if weak
        else {}
    )
    filtered = l2["surface_scope"]["out_of_surface_changes"]
    if binding_findings != descriptions or len(l0["changes"]) != len(descriptions):
        raise ValueError(f"{new}: unexpected L0 binding findings {l0['changes']}")
    if (
        l2["verdict"] != "NO_CHANGE"
        or {(c["kind"], c["symbol"]) for c in l2["changes"]}
        != {("exported_not_public", GUARD), ("exported_not_public", STORAGE)}
        or len(l2["changes"]) != 2
        or len(filtered) != len(descriptions)
        or any(
            c["kind"] != kind or c["description"] != descriptions.get(c["symbol"])
            for c in filtered
        )
        or {c["symbol"] for c in filtered} != descriptions.keys()
    ):
        raise ValueError(f"{new}: unexpected L2 findings {l2['changes']}, {filtered}")
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {
            "verdict": l2["verdict"],
            "diagnostics": l2["changes"],
            "filtered": filtered,
        },
    }


def _observe_weak_scope(
    frozen: Path, stage: Path, profile: WeakScopeProfile | MixedScopeProfile
) -> tuple[int, ...]:
    measured = observe_frozen_client(frozen, stage, *profile.arguments)
    if measured != profile.trace:
        raise ValueError(
            f"{stage}/{profile.name}: observed {measured}, expected {profile.trace}"
        )
    return measured


def replay_weak_scope(
    root: Path, *, client_compiler: str, mixed: bool = False
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    release = {
        side: _provider(root, root / f"{side}-released", side, release=True)
        for side in ("left", "right")
    }
    _stage(root / "release", root / "left-released", root / "right-released")
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    profiles = MIXED_SCOPE_PROFILES if mixed else WEAK_SCOPE_PROFILES
    baselines = {
        p.arguments: _observe_weak_scope(frozen, root / "release", p)
        for p in profiles
        if p.binding == ("unique-unique" if mixed else "unique")
    }
    providers = {}
    bindings: tuple[Binding, ...] = ("unique", "weak")
    for binding in bindings:
        sides = {}
        for side in ("left", "right"):
            old = root / f"{side}-released"
            new = root / f"{side}-{binding}"
            elf = _provider(root, new, side, binding=binding)
            if (
                release[side]["elf_sha256"] == elf["elf_sha256"]
                or release[side]["header_sha256"] != elf["header_sha256"]
            ):
                raise ValueError(f"{new}: expected revised binary and stable headers")
            sides[side] = {
                "elf": elf,
                **_weak_scope_levels(old, new, weak=binding == "weak"),
            }
        providers[binding] = sides
        if not mixed:
            _stage(root / binding, root / f"left-{binding}", root / f"right-{binding}")
    if mixed:
        for left in bindings:
            for right in bindings:
                _stage(
                    root / f"{left}-{right}",
                    root / f"left-{left}",
                    root / f"right-{right}",
                )

    rows = {}
    for p in profiles:
        trace = _observe_weak_scope(frozen, root / p.binding, p)
        baseline = baselines[p.arguments]
        rows[p.name] = {
            "binding": p.binding,
            "baseline": baseline,
            "trace": trace,
            "compatible": trace == baseline,
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen weak-scope client changed during replay")
    return {
        "scenario": "mixed-scope" if mixed else "weak-scope",
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "provider_compiler": "g++",
        "frozen_sha256": digest,
        "release": release,
        "providers": providers,
        "trace_columns": [
            "first_globally_visible",
            "loaded_right_first",
            "same_storage",
            "first_result",
            "first_after_second",
            "second_result",
            "first_attempts",
            "second_attempts",
            "first_storage_owner",
            "second_storage_owner",
            *(
                ["same_guard", "first_guard_owner", "second_guard_owner"]
                if mixed
                else []
            ),
        ],
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument(
        "--scenario",
        choices=("localized", "weak-scope", "mixed-scope"),
        default="localized",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    if args.scenario == "localized":
        report = replay(args.build, client_compiler=args.client_compiler)
    else:
        report = replay_weak_scope(
            args.build,
            client_compiler=args.client_compiler,
            mixed=args.scenario == "mixed-scope",
        )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
