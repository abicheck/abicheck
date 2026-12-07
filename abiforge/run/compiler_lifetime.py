"""Prove GCC lifetime lowering with two frozen consumers on Linux x86-64."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_lifetime import (
    DESTRUCTOR_EXPORTS,
    EXCEPTION_IMPORT,
    GUARD_IMPORTS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liblife_fixture.so"
_PROVIDER = """\
extern "C" void record_event(int);
static int attempts;
struct TYPE_VISIBILITY Guarded {
    Guarded() {
        if (++attempts == 1) {
            record_event(11);
            throw 73;
        }
        record_event(12);
    }
    ~Guarded() { record_event(13); }
};
extern "C" int touch() {
    try {
        static Guarded instance;
        return 7;
    } catch (int code) {
        return code;
    }
}

#include <exception>
struct Left { int left; };
struct Right {
    int value;
    explicit Right(int n) : value(n) {}
    Right(const Right& rhs) : value(rhs.value) {
        record_event(14 + std::uncaught_exceptions());
    }
};
struct Raised : Left, Right {
    Raised() : Left{11}, Right(96) {}
};
extern "C" int slice() {
    try {
        throw Raised();
    } catch (Right copy) {
        return copy.value;
    }
}
"""
_LIFECYCLE_CLIENT = """\
#include <dlfcn.h>
static int events[4], event_count;
extern "C" void record_event(int event) {
    if (event_count < 4) events[event_count] = event;
    ++event_count;
}
int main(int argc, char** argv) {
    if (argc != 2) return 99;
    void* lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 98;
    auto touch = reinterpret_cast<int(*)()>(dlsym(lib, "touch"));
    if (!touch || touch() != 73 || touch() != 7 || touch() != 7) return 97;
    if (event_count != 2 || events[0] != 11 || events[1] != 12) return 96;
    auto slice = reinterpret_cast<int(*)()>(dlsym(lib, "slice"));
    if (!slice || slice() != 96 || event_count != 3) return 94;
    int copy_event = events[2];
    if (dlclose(lib) != 0 || event_count != 4 || events[3] != 13) return 95;
    return copy_event == 15 ? 48 : copy_event == 14 ? 47 : 93;
}
"""
_LEGACY_CLIENT = """\
extern "C" void record_event(int) {}
extern "C" void complete(void*) asm("_ZN7GuardedD1Ev");
extern "C" void base(void*) asm("_ZN7GuardedD2Ev");
int main() {
    using Destructor = void(*)(void*);
    volatile Destructor complete_address = &complete, base_address = &base;
    return complete_address && base_address ? 49 : 99;
}
"""
_CORE_EXPORTS = {
    "touch",
    "slice",
    *(
        f"{prefix}{type_name}"
        for prefix in ("_ZTI", "_ZTS")
        for type_name in ("4Left", "5Right", "6Raised")
    ),
}
_CXA_RUNTIME = {
    "__cxa_atexit": "GLIBC_2.2.5",
    EXCEPTION_IMPORT: "CXXABI_1.3.1",
    **{symbol: "CXXABI_1.3" for symbol in GUARD_IMPORTS},
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _object_imports(obj: Path, profile: Profile) -> list[str]:
    proc = run(["nm", "--undefined-only", "--format=posix", obj], obj.parent)
    imports = {line.split()[0] for line in proc.stdout.splitlines()}
    expected = {"__cxa_atexit" if profile.uses_cxa_atexit else "atexit"}
    if profile.uses_guards:
        expected.update(GUARD_IMPORTS)
    if profile.uses_exception_ptr:
        expected.add(EXCEPTION_IMPORT)
    observed = imports & (_CXA_RUNTIME.keys() | {"atexit"})
    if proc.stderr or observed != expected:
        raise ValueError(
            f"{profile.name}: unexpected object lifetime imports {observed}"
        )
    return sorted(observed)


def _library_symbols(lib: Path, profile: Profile) -> dict[str, Any]:
    exports = dynamic_symbols(lib, "--defined-only")
    expected_exports = set(_CORE_EXPORTS)
    if profile.exposes_destructors:
        expected_exports.update(DESTRUCTOR_EXPORTS)
    imports = dynamic_symbols(lib, "--undefined-only")
    observed = {
        symbol
        for symbol in imports
        if symbol.split("@", 1)[0] in _CXA_RUNTIME.keys() | {"atexit"}
    }
    expected = {f"__cxa_atexit@{_CXA_RUNTIME['__cxa_atexit']}"}
    if profile.uses_guards:
        expected.update(f"{symbol}@{_CXA_RUNTIME[symbol]}" for symbol in GUARD_IMPORTS)
    if profile.uses_exception_ptr:
        expected.add(f"{EXCEPTION_IMPORT}@{_CXA_RUNTIME[EXCEPTION_IMPORT]}")
    if exports.keys() != expected_exports or observed != expected:
        raise ValueError(
            f"{profile.name}: unexpected linked lifetime symbols {exports}, {observed}"
        )
    return {"exports": sorted(exports), "runtime_imports": sorted(observed)}


def _build(work: Path, cc: str, profile: Profile) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    obj = work / "provider.o"
    lib = work / _LIBRARY
    source = _PROVIDER.replace(
        "TYPE_VISIBILITY ",
        "" if profile.public_type else '__attribute__((visibility("hidden"))) ',
    )
    compiled = run(
        [cc, "-O2", "-fPIC", *profile.flags, "-x", "c++", "-c", "-", "-o", obj],
        work,
        source,
    )
    object_imports = _object_imports(obj, profile)
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            obj,
            "-o",
            lib,
        ],
        work,
    )
    if any(proc.stdout or proc.stderr for proc in (compiled, linked)):
        raise ValueError(
            f"{profile.name}: unexpected lifetime build output {compiled}, {linked}"
        )
    return lib, {
        "object_sha256": _sha(obj),
        "object_imports": object_imports,
        "library_sha256": _sha(lib),
        **_library_symbols(lib, profile),
    }


def _lifecycle(client: Path, lib: Path, profile: Profile) -> int:
    proc = subprocess.run(
        [client, lib],
        cwd=lib.parent,
        env={"LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != profile.lifecycle_exit or proc.stdout or proc.stderr:
        raise ValueError(f"{profile.name}: unexpected lifecycle client result {proc}")
    return proc.returncode


def _legacy(client: Path, lib: Path, profile: Profile) -> dict[str, Any]:
    if profile.exposes_destructors:
        return {"exit": run_exit_client(client, lib.parent, 49)}
    proc = subprocess.run(
        [client],
        cwd=lib.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(lib.parent)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    match = re.search(r"undefined symbol: (_ZN7GuardedD[12]Ev)", proc.stderr)
    if proc.returncode != 127 or proc.stdout or match is None:
        raise ValueError(f"{profile.name}: unexpected legacy loader result {proc}")
    return {"exit": proc.returncode, "undefined_symbol": match.group(1)}


def _compare(
    baselines: dict[str, AbiSnapshot], lib: Path, profile: Profile
) -> dict[str, Any]:
    current = binary_snapshot(lib, "new")
    observations = {}
    for name, old in baselines.items():
        expected: list[tuple[str, str]] = []
        if name == "public" and not profile.exposes_destructors:
            expected.extend(
                ("FUNC_REMOVED_ELF_ONLY", symbol) for symbol in DESTRUCTOR_EXPORTS
            )
            expected.append(("SONAME_BUMP_RECOMMENDED", "DT_SONAME"))
        elif name == "hidden" and profile.exposes_destructors:
            expected.extend(("FUNC_ADDED", symbol) for symbol in DESTRUCTOR_EXPORTS)
        if not profile.uses_guards:
            expected.extend(
                ("IMPORTED_SYMBOL_REMOVED", symbol) for symbol in GUARD_IMPORTS
            )
        if not profile.uses_exception_ptr:
            expected.extend(
                (
                    ("IMPORTED_SYMBOL_REMOVED", EXCEPTION_IMPORT),
                    ("SYMBOL_VERSION_REQUIRED_REMOVED", _CXA_RUNTIME[EXCEPTION_IMPORT]),
                )
            )
        verdict = (
            "BREAKING"
            if name == "public" and not profile.exposes_destructors
            else ("COMPATIBLE" if expected else "NO_CHANGE")
        )
        result = CHECKER.judge(old, current)
        actual = sorted((f.kind, f.symbol) for f in result.findings)
        if result.verdict != verdict or actual != sorted(expected):
            raise ValueError(
                f"{profile.name}: unexpected checker result from {name}: {result}"
            )
        observations[name] = {"verdict": result.verdict, "findings": actual}
    return observations


def _freeze(
    work: Path, cc: str
) -> tuple[Path, Path, dict[str, AbiSnapshot], dict[str, Any]]:
    public_profile = Profile(True, (), (), ())
    hidden_profile = Profile(False, (), (), ())
    public, _ = _build(work / "baseline" / "public", cc, public_profile)
    hidden, _ = _build(work / "baseline" / "hidden", cc, hidden_profile)
    lifecycle = work / "lifecycle-client"
    legacy = work / "legacy-client"
    run(
        [cc, "-O2", "-rdynamic", "-x", "c++", "-", "-ldl", "-o", lifecycle],
        work,
        _LIFECYCLE_CLIENT,
    )
    run(
        [
            cc,
            "-O2",
            "-rdynamic",
            "-Wl,-z,now",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            public,
            "-o",
            legacy,
        ],
        work,
        _LEGACY_CLIENT,
    )
    if (
        not set(DESTRUCTOR_EXPORTS)
        <= dynamic_symbols(legacy, "--undefined-only").keys()
    ):
        raise ValueError("the frozen legacy client lacks its destructor imports")
    if {"touch", "slice"} & dynamic_symbols(lifecycle, "--undefined-only").keys():
        raise ValueError("the frozen lifecycle client must use dlsym")
    return (
        lifecycle,
        legacy,
        {
            "public": binary_snapshot(public, "old"),
            "hidden": binary_snapshot(hidden, "old"),
        },
        {
            "lifecycle": _lifecycle(lifecycle, public, public_profile),
            "legacy_public": _legacy(legacy, public, public_profile),
            "legacy_hidden": _legacy(legacy, hidden, hidden_profile),
        },
    )


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    lifecycle, legacy, baselines, controls = _freeze(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    profiles = selected if compact else cover
    rows = {}
    for profile in profiles:
        lib, artifact = _build(work / "profiles" / profile.name, cc, profile)
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {
                "artifact": artifact,
                "lifecycle_exit": _lifecycle(lifecycle, lib, profile),
                "legacy": _legacy(legacy, lib, profile),
                "checker": _compare(baselines, lib, profile),
            },
        }
    for profile in profiles:
        rep = cover[profile]
        if rows[profile.name]["observation"] != rows[rep.name]["observation"]:
            raise ValueError(
                f"{profile.name}: lifetime observation differs from {rep.name}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError("two lifetime representatives produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in cover.items()
            },
            "minimum_replacements": len(selected),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
