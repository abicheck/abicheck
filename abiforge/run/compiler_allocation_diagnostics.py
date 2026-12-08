"""Replay allocation warning orders through actual build and ABI outcomes."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_allocation_diagnostics import (
    AlignedProfile,
    Profile,
    SizedProfile,
    minimum_cover,
)
from abiforge.run.compiler_allocation import ALLOCATION_PROVIDER, ALLOCATOR_SHIM
from abiforge.run.compiler_option_interactions import binary_snapshot, native_gcc
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LIBRARY = "liballoc_warning_fixture.so"
_COMMON = (
    ALLOCATION_PROVIDER
    + """\
#include <cstdlib>
namespace {
struct alignas(64) Owned {
    int value;
    static void* operator new(__SIZE_TYPE__ size) {
        void* ptr = nullptr;
        if (posix_memalign(&ptr, 64, size) != 0) std::abort();
        return ptr;
    }
    static void operator delete(void* ptr) noexcept { std::free(ptr); }
};
int local_route;
}
extern "C" void* create_owned() { return new Owned{37}; }
extern "C" int consume_owned(void* address) {
    auto* item = static_cast<Owned*>(address);
    int value = item->value;
    delete item;
    return value;
}
extern "C" int provider_release() { return local_route; }
"""
)
_DELETES = {
    "ordinary": """\
void operator delete(void* ptr) noexcept {
    local_route = 1;
    std::free(ptr);
}
""",
    "sized": """\
void operator delete(void* ptr, __SIZE_TYPE__ size) noexcept {
    if (size != 64) std::abort();
    local_route = 2;
    std::free(ptr);
}
""",
}
_CLIENT = (
    ALLOCATOR_SHIM
    + """\
extern "C" void* create_owned();
extern "C" int consume_owned(void*);
extern "C" int provider_release();

int main() {
    allocation_calls = deallocation_calls = 0;
    auto* owned = create_owned();
    if (reinterpret_cast<std::uintptr_t>(owned) % 64 != 0 ||
        consume_owned(owned) != 37 || allocation_calls || deallocation_calls)
        return 98;
    auto* item = create();
    if (reinterpret_cast<std::uintptr_t>(item) % 64 != 0 ||
        consume(item) != 43 || allocation_calls != 1)
        return 99;
    const int local = provider_release();
    if (local)
        return deallocation_calls == 0 && allocation == 1 ? 14 + local : 97;
    return deallocation_calls == 1 ? allocation * 10 + deallocation : 96;
}
"""
)
_ALIGNED = re.compile(
    r"(warning|error): 'new' of type '(?:\{anonymous\}::)?(\w+)' with extended alignment 64"
)
_SIZED = re.compile(
    r"(warning|error): the program should also define 'void operator delete\((.*?)\)'"
)
_PRIMARY = re.compile(r"(?m)^.*?:\d+:\d+: (?:warning|error): .*$")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source(profile: Profile) -> str:
    if profile.definitions == "neither":
        return _COMMON
    if profile.definitions == "both":
        return _COMMON + _DELETES["ordinary"] + _DELETES["sized"]
    return _COMMON + _DELETES[profile.definitions]


def _build(work: Path, cc: str, profile: Profile) -> tuple[Path | None, dict[str, Any]]:
    work.mkdir(parents=True)
    obj = work / "provider.o"
    lib = work / _LIBRARY
    proc = run(
        [
            cc,
            "-std=c++17",
            "-O2",
            "-fPIC",
            *profile.code_flags,
            *profile.warning_flags,
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            obj,
        ],
        work,
        _source(profile),
        check=False,
    )
    pattern = _ALIGNED if isinstance(profile, AlignedProfile) else _SIZED
    actual = tuple(pattern.findall(proc.stderr))
    rejected = bool(actual and actual[0][0] == "error")
    if actual != profile.diagnostics or len(_PRIMARY.findall(proc.stderr)) != len(
        actual
    ):
        raise ValueError(
            f"{profile.name}: unexpected allocation diagnostics {actual}: {proc.stderr}"
        )
    if proc.stdout or proc.returncode != int(rejected) or obj.is_file() == rejected:
        raise ValueError(f"{profile.name}: unexpected compilation result {proc}")
    result = {
        "diagnostics": actual,
        "stderr": proc.stderr,
        "compile_exit": proc.returncode,
    }
    if rejected:
        return None, result
    link = run(
        [
            cc,
            "-shared",
            "-Wl,-Bsymbolic-functions",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            obj,
            "-o",
            lib,
        ],
        work,
    )
    if link.stdout or link.stderr or not lib.is_file():
        raise ValueError(f"{profile.name}: unexpected provider link output {link}")
    return lib, {**result, "object_sha256": _sha(obj), "library_sha256": _sha(lib)}


def _controls(work: Path, cc: str) -> list[dict[str, Any]]:
    results = []
    for flag, message in (
        (
            "-Werror=aligned-new",
            "'-Waligned-new' is not an option that controls warnings",
        ),
        ("-Werror=aligned-new=", "missing argument to '-Waligned-new='"),
    ):
        obj = work / "invalid.o"
        proc = run([cc, flag, "-x", "c++", "-c", "-", "-o", obj], work, "", check=False)
        if (
            proc.returncode != 1
            or proc.stdout
            or obj.exists()
            or message not in proc.stderr
        ):
            raise ValueError(f"{flag}: unexpected invalid-option result {proc}")
        results.append({"flag": flag, "exit": proc.returncode, "stderr": proc.stderr})
    return results


def _baseline_profile(profile: Profile) -> Profile:
    if isinstance(profile, AlignedProfile):
        return AlignedProfile(
            "-faligned-new=16" if profile.client_exit == 24 else "-fno-aligned-new", ()
        )
    return SizedProfile(profile.definitions, profile.sized_flags, ())


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, exact: bool
) -> None:
    observations = {}
    for name, row in rows.items():
        observed = row["observation"]
        observations[name] = (
            observed
            if exact
            else {key: value for key, value in observed.items() if key != "stderr"}
        )
    for profile, rep in cover.items():
        if (
            profile.name in observations
            and observations[profile.name] != observations[rep.name]
        ):
            raise ValueError(
                f"{profile.name}: diagnostic observation differs from {rep.name}"
            )
    representatives = {rep.name for rep in cover.values()}
    if len(
        {json.dumps(observations[name], sort_keys=True) for name in representatives}
    ) != len(representatives):
        raise ValueError(
            "two allocation diagnostic representatives produce identical observations"
        )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, summary: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    baseline, _ = _build(
        work / "baseline" / "frozen", cc, AlignedProfile("-fno-aligned-new", ())
    )
    assert baseline is not None
    client = work / "frozen-client"
    run(
        [
            cc,
            "-std=c++17",
            "-O2",
            "-rdynamic",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            baseline,
            "-o",
            client,
        ],
        work,
        _CLIENT,
    )
    control = run_exit_client(client, baseline.parent, 12)
    invalid = _controls(work, cc)
    exact_cover = minimum_cover()
    summary_cover = minimum_cover(exact=False)
    cover = summary_cover if summary else exact_cover
    selected = tuple(dict.fromkeys(cover.values()))
    baselines: dict[Profile, Path] = {}
    rows = {}
    for profile in selected if compact or summary else cover:
        lib, observation = _build(work / "profiles" / profile.name, cc, profile)
        if lib is not None:
            key = _baseline_profile(profile)
            if key not in baselines:
                old, _ = _build(work / "baseline" / str(len(baselines)), cc, key)
                assert old is not None
                baselines[key] = old
            old = baselines[key]
            result = CHECKER.judge(
                binary_snapshot(old, "old"), binary_snapshot(lib, "new")
            )
            if result.verdict != "NO_CHANGE" or result.findings:
                raise ValueError(f"{profile.name}: unexpected checker result {result}")
            if _sha(old) != observation["library_sha256"]:
                raise ValueError(
                    f"{profile.name}: warning settings changed library bytes"
                )
            observation.update(
                client_exit=run_exit_client(client, lib.parent, profile.client_exit),
                checker_verdict=result.verdict,
                checker_findings=[],
            )
        rows[profile.name] = {
            "flags": ("-std=c++17", *profile.code_flags, *profile.warning_flags),
            "observation": observation,
        }
    if not summary:
        _check_cover(rows, exact_cover, exact=True)
    _check_cover(rows, summary_cover, exact=False)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "summary" if summary else "compact" if compact else "reference",
        "control_client_exit": control,
        "invalid_options": invalid,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                p.name: r.name for p, r in exact_cover.items()
            },
            "minimum_replacements": len(set(exact_cover.values())),
            "summary_profile_to_representative": {
                p.name: r.name for p, r in summary_cover.items()
            },
            "minimum_summary_replacements": len(set(summary_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact", action="store_true")
    mode.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact, summary=args.summary)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
