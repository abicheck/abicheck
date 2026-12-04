"""Replay a source qualifier change through aliases for member-pointer parameters."""

from __future__ import annotations

import argparse
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_base_adjustment import STANDARDS, observe_client
from abiforge.run.member_pointer_reference_aliases import Spelling
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

EXPORT = "read_slot"
QUALIFIER_ADDITION = "PARAM_POINTEE_QUALIFIER_ADDED"
QUALIFIER_CHANGE = "PARAM_POINTEE_QUALIFIER_CHANGED"
HEADER = """#pragma once
namespace element { struct Record { int marker; }; }
namespace api {
"""
SCALAR_MEMBERS = """struct D { const element::Record value{23}; };
using Field = const element::Record D::*;
using MutableSlot = Field*;
using ConstSlot = Field const*;
"""
ARRAY_MEMBERS = """struct D {
    const element::Record value2[2]{{23}, {22}};
    const element::Record value3[3]{{23}, {22}, {21}};
};
using Field2 = const element::Record (D::*)[2];
using MutableSlot2 = Field2*;
using ConstSlot2 = Field2 const*;
using Field3 = const element::Record (D::*)[3];
using MutableSlot3 = Field3*;
using ConstSlot3 = Field3 const*;
"""


class Release(NamedTuple):
    qualified: bool
    spelling: Spelling = Spelling.PARAMETER_ALIAS
    array_extent: int | None = None


def parameter_type(
    release: Release, *, name: str = "", outer_const: bool = False
) -> str:
    pointer = "api::D::*" + ("const *" if release.qualified else "*")
    if outer_const:
        pointer += "const"
    if name:
        pointer += f" {name}"
    if release.array_extent is not None:
        pointer = f"({pointer})[{release.array_extent}]"
    return f"const element::Record {pointer}"


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release
) -> AbiSnapshot:
    root.mkdir()
    extent = str(release.array_extent) if release.array_extent is not None else ""
    alias = ("api::ConstSlot" if release.qualified else "api::MutableSlot") + extent
    spelling = alias
    if release.spelling is Spelling.MEMBER_POINTER_ALIAS:
        spelling = f"api::Field{extent}" + (" const*" if release.qualified else "*")
    elif release.spelling is Spelling.DIRECT:
        spelling = parameter_type(release, outer_const=True)
    declarations = ARRAY_MEMBERS if extent else SCALAR_MEMBERS
    member = "(api::D{}.*(*slot))" + ("[0]" if extent else "")
    header = root / "api.hpp"
    header.write_text(
        HEADER + declarations + f'}}\nextern "C" int {EXPORT}({spelling});\n',
        encoding="utf-8",
    )
    flag = f"-std={standard}"
    compile_args = [cc, flag, "-pedantic-errors", "-x", "c++", "-"]
    library = root / "libprobe.so"
    run(
        [*compile_args, "-shared", "-fPIC", "-s", "-o", library],
        root,
        '#include "api.hpp"\n'
        + f'extern "C" int {EXPORT}({alias} slot) {{ return {member}.marker; }}',
    )
    run(
        [*compile_args, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + f"static_assert(__is_same(decltype(&{EXPORT}), int (*)({parameter_type(release)})));"
        + f'int main() {{ auto field = &api::D::value{extent}; std::printf("%d\\n", {EXPORT}(&field)); }}',
    )
    if EXPORT not in {
        line.split()[-1]
        for line in run(["nm", "-u", "client"], root).stdout.splitlines()
    }:
        raise ValueError(f"{release}: the frozen client does not import {EXPORT}")
    return inspect(
        library, header, backend, [flag], castxml_compiler=cc, clang_compiler=cc
    )


def source_client_accepts(
    root: Path, cc: str, standard: str, old: Release, *, address: bool
) -> bool:
    """Recompile an old direct call or a client holding the old function pointer."""
    source = (
        f"int (*frozen)({parameter_type(old)}) = &{EXPORT};\n"
        if address
        else f"int call({parameter_type(old, name='slot')}) {{ return {EXPORT}(slot); }}\n"
    )
    result = run(
        [cc, f"-std={standard}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        '#include "api.hpp"\n' + source,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError(result.stderr)
    return result.returncode == 0


def replay(
    root: Path,
    cc: str,
    standard: str,
    backend: str,
    *,
    array_member: bool = False,
    reduced: bool = False,
) -> dict:
    cc = resolve_driver(cc)
    extent = 2 if array_member else None
    states = tuple(
        Release(qualified, array_extent=extent) for qualified in (False, True)
    )
    releases = (
        states
        if reduced
        else tuple(
            Release(qualified, spelling, extent)
            for qualified, spelling in product((False, True), Spelling)
        )
    )
    paths = {
        release: root / f"{int(release.qualified)}-{int(release.spelling)}"
        for release in releases
    }
    snapshots = {
        release: build(path, cc, standard, backend, release)
        for release, path in paths.items()
    }
    source_clients = {
        (old.qualified, new, address): source_client_accepts(
            paths[new], cc, standard, old, address=address
        )
        for old, new, address in product(states, releases, (True, False))
    }
    rows = {}
    for old, new in product(releases, repeat=2):
        result = CHECKER.judge(snapshots[old], snapshots[new])
        before, after = parameter_type(old), parameter_type(new)
        changed = old.qualified != new.qualified
        findings = sorted(
            (finding.kind, finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
        )
        verdict, expected = "NO_CHANGE", []
        if changed:
            verdict, kind = (
                ("API_BREAK", QUALIFIER_CHANGE)
                if old.qualified
                else ("COMPATIBLE_WITH_RISK", QUALIFIER_ADDITION)
            )
            expected = [(kind, EXPORT, before, after)]
        typed = source_clients[old.qualified, new, True]
        direct = source_clients[old.qualified, new, False]
        expected_direct = not old.qualified or new.qualified
        frozen = observe_client(paths[old], paths[new])
        if findings != expected or result.verdict != verdict:
            raise ValueError(f"{backend} {old} -> {new}: {result.verdict}, {findings}")
        if typed == changed or direct != expected_direct or frozen != (23,):
            raise ValueError(
                f"{backend} {old} -> {new}: typed {typed}, direct {direct}, frozen {frozen}"
            )
        rows[old, new] = (
            before,
            after,
            result.verdict,
            findings,
            typed,
            direct,
            frozen,
        )
    for (old, new), observation in rows.items():
        representatives = (
            old._replace(spelling=Spelling.PARAMETER_ALIAS),
            new._replace(spelling=Spelling.PARAMETER_ALIAS),
        )
        if observation != rows[representatives]:
            raise ValueError(f"{old} -> {new}: alias spelling changed the observation")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "standard": standard,
        "backend": backend,
        "array_member": array_member,
        "compiled_releases": len(releases),
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in product(states, repeat=2)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--std", choices=STANDARDS, default="c++20")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--array-member", action="store_true")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="member-pointer-qualifier-aliases-"
    ) as temp:
        report = replay(
            Path(temp),
            args.cc,
            args.std,
            args.backend,
            array_member=args.array_member,
            reduced=args.reduced,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
