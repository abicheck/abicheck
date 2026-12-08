"""Check prefix-map precedence in __FILE__, DWARF, and binary comparison."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.prefix_map_options import minimum_cover, projection
from abiforge.run.compiler_option_interactions import binary_snapshot, native_gcc
from abiforge.run.single_factors import run

_PROVIDER = """extern "C" const char* source_path() { return __FILE__; }
extern "C" int release_id() { return RELEASE_ID; }
"""
_CLIENT = """#include <cstdio>
extern "C" const char* source_path();
extern "C" int release_id();
int main() { std::printf("%d\\n%s\\n", release_id(), source_path()); }
"""
_LIBRARY = "libsource_path.so"


def _name(profile: tuple[str, ...]) -> str:
    return "-".join(profile) or "unmapped"


def _flags(profile: tuple[str, ...], prefix: str) -> tuple[str, ...]:
    return tuple(
        "-fcanon-prefix-map"
        if kind == "canon"
        else f"-f{kind}-prefix-map={prefix}=/{kind}"
        for kind in profile
    )


def _build(
    directory: Path, source: Path, cc: str, profile: tuple[str, ...], release: int
) -> Path:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    run(
        [
            cc,
            "-std=c++17",
            "-g",
            "-gdwarf-5",
            *_flags(profile, str(source.parent.resolve())),
            f"-DRELEASE_ID={release}",
            "-shared",
            "-fPIC",
            f"-Wl,-soname,{_LIBRARY}",
            source,
            "-o",
            library,
        ],
        source.parent,
    )
    return library


def _read_paths(
    library: Path,
    client: Path,
    source: Path,
    profile: tuple[str, ...],
    release: int,
    *,
    canonical: bool,
) -> dict[str, str]:
    result = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
        library.parent,
    )
    marker, macro = result.stdout.splitlines()
    with library.open("rb") as stream:
        debug_info = ELFFile(stream).get_dwarf_info()
        (unit,) = debug_info.iter_CUs()
        debug = unit.get_top_DIE().attributes["DW_AT_name"].value.decode()
    observed = tuple(
        p.replace(str(source.parent) + "/", "/original/", 1) for p in (macro, debug)
    )
    expected = tuple(
        f"/{kind}/{source.name}" for kind in projection(profile, canonical=canonical)
    )
    if marker != str(release) or observed != expected:
        raise ValueError(
            f"{_name(profile)}: expected release {release} and paths {expected}, got {marker} and {observed}"
        )
    return {"macro_path": observed[0], "dwarf_path": observed[1]}


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, canonical: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    if run([cc, "-dumpfullversion"], None).stdout.strip() != "14.2.0":
        raise ValueError("this precedence model is for GCC 14.2.0")
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    source = work / "provider.cpp"
    if canonical:
        actual = work / "actual"
        actual.mkdir()
        linked = work / "linked"
        linked.symlink_to(actual, target_is_directory=True)
        source = linked / source.name
    source.write_text(_PROVIDER)
    baseline = _build(work / "baseline", source, cc, (), 17)
    client = work / "client"
    run(
        [cc, "-std=c++17", "-x", "c++", "-", "-x", "none", baseline, "-o", client],
        work,
        _CLIENT,
    )
    control = _read_paths(baseline, client, source, (), 17, canonical=canonical)
    baseline_snapshot = binary_snapshot(baseline, "old")
    cover = minimum_cover(canonical=canonical)
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        name = _name(profile)
        library = _build(work / name, source, cc, profile, 73)
        observation = _read_paths(
            library, client, source, profile, 73, canonical=canonical
        )
        result = CHECKER.judge(baseline_snapshot, binary_snapshot(library, "new"))
        if result.verdict != "NO_CHANGE" or result.findings:
            raise ValueError(f"{name}: path remapping yielded {result}")
        observation["dwarf_checker_verdict"] = result.verdict
        rows[name] = {
            "flags": _flags(profile, "<source-root>"),
            "observation": observation,
        }
    for profile, representative in cover.items():
        name = _name(profile)
        if (
            name in rows
            and rows[name]["observation"] != rows[_name(representative)]["observation"]
        ):
            raise ValueError(
                f"{name}: path observation differs from its representative"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "canonical": canonical,
        "controls": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {_name(p): _name(r) for p, r in cover.items()},
            "minimum_replacements": len(selected),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument(
        "--canonical", action="store_true", help="use a source path through a symlink"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(
            Path(tmp), args.cc, compact=args.compact, canonical=args.canonical
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
