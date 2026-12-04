"""Replay a source qualifier change through aliases for member-pointer parameters."""

from __future__ import annotations

import argparse
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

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
SIGNATURE_CHANGE = "FUNC_PARAMS_CHANGED"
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
using MutableSlotL2 = Field2&;
using ConstSlotL2 = Field2 const&;
using MutableSlotR2 = Field2&&;
using ConstSlotR2 = Field2 const&&;
using Field3 = const element::Record (D::*)[3];
using MutableSlot3 = Field3*;
using ConstSlot3 = Field3 const*;
using MutableSlotL3 = Field3&;
using ConstSlotL3 = Field3 const&;
using MutableSlotR3 = Field3&&;
using ConstSlotR3 = Field3 const&&;
"""
METHOD_MEMBERS = """struct D {
    int value0(int n) { return n + 19; }
    int value1(int n) const { return n + 19; }
};
using Field0 = int (D::*)(int);
using MutableSlot0 = Field0*;
using ConstSlot0 = Field0 const*;
using MutableSlotL0 = Field0&;
using ConstSlotL0 = Field0 const&;
using MutableSlotR0 = Field0&&;
using ConstSlotR0 = Field0 const&&;
using Field1 = int (D::*)(int) const;
using MutableSlot1 = Field1*;
using ConstSlot1 = Field1 const*;
using MutableSlotL1 = Field1&;
using ConstSlotL1 = Field1 const&;
using MutableSlotR1 = Field1&&;
using ConstSlotR1 = Field1 const&&;
"""


class Release(NamedTuple):
    qualified: bool
    spelling: Spelling = Spelling.PARAMETER_ALIAS
    array_extent: int | None = None
    method_const: bool | None = None
    indirection: Literal["*", "&", "&&"] = "*"


def parameter_type(
    release: Release, *, name: str = "", outer_const: bool = False
) -> str:
    indirection = release.indirection
    pointer = "api::D::*" + ("const " if release.qualified else "") + indirection
    if outer_const and indirection == "*":
        pointer += "const"
    if name:
        pointer += f" {name}"
    if release.method_const is not None:
        suffix = " const" if release.method_const else ""
        return f"int ({pointer})(int){suffix}"
    if release.array_extent is not None:
        pointer = f"({pointer})[{release.array_extent}]"
    return f"const element::Record {pointer}"


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release
) -> AbiSnapshot:
    root.mkdir()
    indirection = release.indirection
    if indirection == "*":
        argument, access = "&field", "*slot"
    elif indirection == "&&":
        argument, access = "static_cast<decltype(field)&&>(field)", "slot"
    else:
        argument, access = "field", "slot"
    if release.method_const is not None:
        suffix = str(int(release.method_const))
        declarations = METHOD_MEMBERS
        result = f"(api::D{{}}.*({access}))(4)"
    elif release.array_extent is not None:
        suffix = str(release.array_extent)
        declarations = ARRAY_MEMBERS
        result = f"(api::D{{}}.*({access}))[0].marker"
    else:
        suffix = ""
        declarations = SCALAR_MEMBERS
        result = "(api::D{}.*(*slot)).marker"
    transport_suffix = {"*": "", "&": "L", "&&": "R"}[indirection]
    alias = (
        ("api::ConstSlot" if release.qualified else "api::MutableSlot")
        + transport_suffix
        + suffix
    )
    spelling = alias
    if release.spelling is Spelling.MEMBER_POINTER_ALIAS:
        spelling = (
            f"api::Field{suffix}"
            + (" const" if release.qualified else "")
            + indirection
        )
    elif release.spelling is Spelling.DIRECT:
        spelling = parameter_type(release, outer_const=True)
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
        + f'extern "C" int {EXPORT}({alias} slot) {{ return {result}; }}',
    )
    run(
        [*compile_args, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + f"static_assert(__is_same(decltype(&{EXPORT}), int (*)({parameter_type(release)})));"
        + f'int main() {{ auto field = &api::D::value{suffix}; std::printf("%d\\n", {EXPORT}({argument})); }}',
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
    argument = "slot"
    if old.indirection == "&&":
        argument = f"static_cast<{parameter_type(old)}>(slot)"
    source = (
        f"int (*frozen)({parameter_type(old)}) = &{EXPORT};\n"
        if address
        else f"int call({parameter_type(old, name='slot')}) {{ return {EXPORT}({argument}); }}\n"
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
    method_member: bool = False,
    indirection: Literal["*", "&", "&&"] = "*",
    reduced: bool = False,
) -> dict:
    if indirection != "*" and not array_member:
        method_member = True
    if array_member and method_member:
        raise ValueError("select a single member shape")
    cc = resolve_driver(cc)
    extents = (
        (2, 3)
        if array_member and indirection != "*"
        else (2 if array_member else None,)
    )
    receivers = (False, True) if method_member else (None,)
    states = tuple(
        Release(
            qualified,
            array_extent=extent,
            method_const=method_const,
            indirection=indirection,
        )
        for extent, method_const, qualified in product(
            extents, receivers, (False, True)
        )
    )
    releases = (
        states
        if reduced
        else tuple(
            release._replace(spelling=spelling)
            for release, spelling in product(states, Spelling)
        )
    )
    paths = {
        release: root
        / f"{release.array_extent}-{release.method_const}-{int(release.qualified)}-{int(release.spelling)}"
        for release in releases
    }
    snapshots = {
        release: build(path, cc, standard, backend, release)
        for release, path in paths.items()
    }
    source_clients = {
        (old, new, address): source_client_accepts(
            paths[new], cc, standard, old, address=address
        )
        for old, new, address in product(states, releases, (True, False))
    }
    rows = {}
    for old, new in product(releases, repeat=2):
        result = CHECKER.judge(snapshots[old], snapshots[new])
        before, after = parameter_type(old), parameter_type(new)
        member_type_changed = (
            old.method_const != new.method_const or old.array_extent != new.array_extent
        )
        qualifier_changed = old.qualified != new.qualified
        findings = sorted(
            (finding.kind, finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
        )
        verdict, expected = "NO_CHANGE", []
        if member_type_changed:
            verdict = "BREAKING"
            expected = [(SIGNATURE_CHANGE, EXPORT, before, after)]
        elif qualifier_changed:
            verdict, kind = (
                ("API_BREAK", QUALIFIER_CHANGE)
                if old.qualified
                else ("COMPATIBLE_WITH_RISK", QUALIFIER_ADDITION)
            )
            expected = [(kind, EXPORT, before, after)]
        old_type = old._replace(spelling=Spelling.PARAMETER_ALIAS)
        typed = source_clients[old_type, new, True]
        direct = source_clients[old_type, new, False]
        expected_typed = not member_type_changed and not qualifier_changed
        expected_direct = not member_type_changed and (
            not old.qualified or new.qualified
        )
        # A frozen client would pass a pointer to a different member type here.
        frozen = () if member_type_changed else observe_client(paths[old], paths[new])
        if findings != expected or result.verdict != verdict:
            raise ValueError(f"{backend} {old} -> {new}: {result.verdict}, {findings}")
        if (
            typed != expected_typed
            or direct != expected_direct
            or (not member_type_changed and frozen != (23,))
        ):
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
        "method_member": method_member,
        "indirection": indirection,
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
    shape = parser.add_mutually_exclusive_group()
    shape.add_argument("--array-member", action="store_true")
    shape.add_argument("--array-reference", choices=("lvalue", "rvalue"))
    shape.add_argument("--method-member", action="store_true")
    shape.add_argument("--method-reference", choices=("lvalue", "rvalue"))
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
            array_member=args.array_member or args.array_reference is not None,
            method_member=args.method_member,
            indirection={"lvalue": "&", "rvalue": "&&"}.get(
                args.method_reference or args.array_reference, "*"
            ),
            reduced=args.reduced,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
