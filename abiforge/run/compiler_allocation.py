"""Check GCC allocation overloads, version needs, and frozen replacement clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile
from elftools.elf.gnuversions import GNUVerNeedSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_allocation import ALIGNMENT, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liballoc_fixture.so"
_RUNTIME = "libstdc++.so.6"
_MACROS = {
    "__cplusplus",
    "__cpp_aligned_new",
    "__STDCPP_DEFAULT_NEW_ALIGNMENT__",
    "__cpp_sized_deallocation",
}
ALLOCATION_PROVIDER = """\
struct alignas(ITEM_ALIGNMENT) Item { int value; };
extern "C" void* create() { return new Item{43}; }
extern "C" int consume(void* address) {
    auto* item = static_cast<Item*>(address);
    int value = item->value;
    delete item;
    return value;
}
""".replace("ITEM_ALIGNMENT", str(ALIGNMENT))
ALLOCATOR_SHIM = """\
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <new>

extern "C" void* create();
extern "C" int consume(void*);
static int allocation, deallocation, allocation_calls, deallocation_calls;
static void* allocate(std::size_t size, std::size_t alignment, int route) {
    if (size != ITEM_ALIGNMENT) std::abort();
    ++allocation_calls;
    allocation = route;
    void* ptr = nullptr;
    if (posix_memalign(&ptr, alignment, size) != 0) std::abort();
    return ptr;
}
static void release(void* ptr, int route) {
    ++deallocation_calls;
    deallocation = route;
    std::free(ptr);
}
void* operator new(std::size_t size) {
    return allocate(size, 128, 1);
}
void* operator new(std::size_t size, std::align_val_t align) {
    if (static_cast<std::size_t>(align) != ITEM_ALIGNMENT) std::abort();
    return allocate(size, static_cast<std::size_t>(align), 2);
}
void operator delete(void* ptr) noexcept { release(ptr, 1); }
void operator delete(void* ptr, std::size_t size) noexcept {
    if (size != ITEM_ALIGNMENT) std::abort();
    release(ptr, 2);
}
void operator delete(void* ptr, std::align_val_t align) noexcept {
    if (static_cast<std::size_t>(align) != ITEM_ALIGNMENT) std::abort();
    release(ptr, 3);
}
void operator delete(void* ptr, std::size_t size, std::align_val_t align) noexcept {
    if (size != ITEM_ALIGNMENT || static_cast<std::size_t>(align) != ITEM_ALIGNMENT)
        std::abort();
    release(ptr, 4);
}
""".replace("ITEM_ALIGNMENT", str(ALIGNMENT))
_CLIENT = (
    ALLOCATOR_SHIM
    + """\
int main() {
    allocation_calls = deallocation_calls = 0;
    auto* item = create();
    if (reinterpret_cast<std::uintptr_t>(item) % ITEM_ALIGNMENT != 0 ||
        consume(item) != 43 || allocation_calls != 1 || deallocation_calls != 1)
        return 99;
    return allocation * 10 + deallocation;
}
""".replace("ITEM_ALIGNMENT", str(ALIGNMENT))
)


def _compiler_macros(cc: str, work: Path, profile: Profile) -> dict[str, str]:
    proc = run([cc, *profile.flags, "-x", "c++", "-E", "-dM", "-"], work, "")
    definitions = {}
    for line in proc.stdout.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) == 3 and fields[1] in _MACROS:
            definitions[fields[1]] = fields[2]
    if proc.stderr or definitions != profile.macros:
        raise ValueError(f"{profile.name}: unexpected predefined macros {definitions}")
    return definitions


def _artifact(library: Path, profile: Profile) -> dict[str, Any]:
    exports = dynamic_symbols(library, "--defined-only")
    imports = dynamic_symbols(library, "--undefined-only")
    operators = dict(
        name.split("@", 1)
        for name in imports
        if name.startswith(("_Znw", "_Zdl")) and "@" in name
    )
    if (
        exports.keys() != {"create", "consume"}
        or any(fields[0] != "T" for fields in exports.values())
        or operators != profile.imports
    ):
        raise ValueError(
            f"{profile.name}: unexpected allocation artifact {exports}, {operators}"
        )
    with library.open("rb") as stream:
        section = ELFFile(stream).get_section_by_name(".gnu.version_r")
        if not isinstance(section, GNUVerNeedSection):
            raise ValueError(f"{library}: expected ELF version needs")
        needs = {
            (ver.name, aux.name)
            for ver, auxiliaries in section.iter_versions()
            for aux in auxiliaries
        }
    expected = {(_RUNTIME, value) for value in profile.imports.values()}
    if needs != expected:
        raise ValueError(f"{profile.name}: unexpected version needs {needs}")
    return {
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "exports": sorted(exports),
        "operator_imports": operators,
        "version_needs": sorted(needs),
    }


def _build(work: Path, cc: str, profile: Profile) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    library = work / _LIBRARY
    proc = run(
        [
            cc,
            "-shared",
            "-fPIC",
            "-O2",
            *profile.flags,
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        work,
        ALLOCATION_PROVIDER,
    )
    if proc.stdout or proc.stderr:
        raise ValueError(
            f"{profile.name}: unexpected provider build diagnostics {proc}"
        )
    return library, _artifact(library, profile)


def _freeze(
    work: Path, cc: str
) -> tuple[Path, dict[str, tuple[Profile, AbiSnapshot]], dict[str, int]]:
    profiles = {
        "ordinary": Profile("c++11", (), ()),
        "aligned_sized": Profile("c++17", (), ()),
    }
    baselines = {}
    libraries = {}
    for name, profile in profiles.items():
        library, _ = _build(work / "baseline" / name, cc, profile)
        baselines[name] = profile, binary_snapshot(library, "old")
        libraries[name] = library
    exe = work / "client"
    run(
        [
            cc,
            "-std=c++17",
            "-O2",
            "-rdynamic",
            "-Wl,--build-id=none",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            libraries["aligned_sized"],
            "-o",
            exe,
        ],
        work,
        _CLIENT,
    )
    exported = dynamic_symbols(exe, "--defined-only")
    operators = {
        "_Znwm",
        "_ZnwmSt11align_val_t",
        "_ZdlPv",
        "_ZdlPvm",
        "_ZdlPvSt11align_val_t",
        "_ZdlPvmSt11align_val_t",
    }
    if (
        not operators <= exported.keys()
        or not {"consume", "create"} <= dynamic_symbols(exe, "--undefined-only").keys()
    ):
        raise ValueError(
            "the frozen client must offer all six overloads and import both provider functions"
        )
    controls = {
        name: run_exit_client(exe, library.parent, profiles[name].client_exit)
        for name, library in libraries.items()
    }
    return exe, baselines, controls


def _at_least(version: str, old: set[str]) -> bool:
    family, _, number = version.partition("_")
    parts = tuple(map(int, number.split(".")))
    return any(
        candidate.startswith(f"{family}_")
        and tuple(map(int, candidate.partition("_")[2].split("."))) >= parts
        for candidate in old
    )


def _compare(
    baselines: dict[str, tuple[Profile, AbiSnapshot]], library: Path, profile: Profile
) -> dict[str, Any]:
    current = binary_snapshot(library, "new")
    next_imports = profile.imports
    next_versions = set(next_imports.values())
    observations = {}
    for name, (old_profile, old) in baselines.items():
        old_imports = old_profile.imports
        old_versions = set(old_imports.values())
        expected: list[tuple[str, str, str | None, str | None, str]] = []
        for version in next_versions - old_versions:
            compat = _at_least(version, old_versions)
            kind = (
                "SYMBOL_VERSION_REQUIRED_ADDED_COMPAT"
                if compat
                else "SYMBOL_VERSION_REQUIRED_ADDED"
            )
            severity = "COMPATIBLE" if compat else "COMPATIBLE_WITH_RISK"
            expected.append((kind, version, None, f"{_RUNTIME}:{version}", severity))
        for version in old_versions - next_versions:
            expected.append(
                (
                    "SYMBOL_VERSION_REQUIRED_REMOVED",
                    version,
                    f"{_RUNTIME}:{version}",
                    None,
                    "COMPATIBLE",
                )
            )
        for symbol in next_imports.keys() - old_imports.keys():
            version = next_imports[symbol]
            severity = (
                "COMPATIBLE"
                if _at_least(version, old_versions)
                else "COMPATIBLE_WITH_RISK"
            )
            expected.append(
                ("IMPORTED_SYMBOL_ADDED", symbol, None, f"{symbol}@{version}", severity)
            )
        for symbol in old_imports.keys() - next_imports.keys():
            expected.append(
                (
                    "IMPORTED_SYMBOL_REMOVED",
                    symbol,
                    f"{symbol}@{old_imports[symbol]}",
                    None,
                    "COMPATIBLE",
                )
            )
        verdict = "NO_CHANGE"
        if expected:
            verdict = (
                "COMPATIBLE_WITH_RISK"
                if any(finding[-1] == "COMPATIBLE_WITH_RISK" for finding in expected)
                else "COMPATIBLE"
            )
        result = CHECKER.judge(old, current)
        actual = sorted(
            (f.kind, f.symbol, f.old_value, f.new_value, f.impact)
            for f in result.findings
        )
        if result.verdict != verdict or actual != sorted(expected):
            raise ValueError(
                f"{profile.name}: unexpected allocation ABI result from {name}: {result}"
            )
        observations[name] = {"verdict": result.verdict, "findings": actual}
    return observations


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, abi_only: bool
) -> None:
    observations = {
        name: row["observation"]["abi"] if abi_only else row["observation"]
        for name, row in rows.items()
    }
    for profile, rep in cover.items():
        if (
            profile.name in observations
            and observations[profile.name] != observations[rep.name]
        ):
            raise ValueError(
                f"{profile.name}: allocation observation differs from {rep.name}"
            )
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(observations[name], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError(
            "two allocation representatives produce identical observations"
        )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, abi_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, baselines, controls = _freeze(work, cc)
    joint_cover = minimum_cover()
    abi_cover = minimum_cover(abi_only=True)
    cover = abi_cover if abi_only else joint_cover
    selected = tuple(dict.fromkeys(cover.values()))
    rows = {}
    for profile in selected if compact or abi_only else cover:
        directory = work / "profiles" / profile.name
        library, artifact = _build(directory, cc, profile)
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {
                "macros": _compiler_macros(cc, directory, profile),
                "abi": {
                    "artifact": artifact,
                    "client_exit": run_exit_client(
                        client, directory, profile.client_exit
                    ),
                    "checker": _compare(baselines, library, profile),
                },
            },
        }
    if not abi_only:
        _check_cover(rows, joint_cover, abi_only=False)
    _check_cover(rows, abi_cover, abi_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "abi" if abi_only else "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                p.name: rep.name for p, rep in joint_cover.items()
            },
            "minimum_replacements": len(set(joint_cover.values())),
            "abi_profile_to_representative": {
                p.name: rep.name for p, rep in abi_cover.items()
            },
            "minimum_abi_replacements": len(set(abi_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact", action="store_true")
    mode.add_argument("--abi", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact, abi_only=args.abi)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
