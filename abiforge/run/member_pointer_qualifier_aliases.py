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
from abiforge.run.toolchains import _identify, resolve_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

EXPORT = "read_slot"
QUALIFIER_ADDITION = "PARAM_POINTEE_QUALIFIER_ADDED"
QUALIFIER_CHANGE = "PARAM_POINTEE_QUALIFIER_CHANGED"
SIGNATURE_CHANGE = "FUNC_PARAMS_CHANGED"
HEADER = """#pragma once
namespace element { struct Record { int marker; }; }
"""
SCALAR_MEMBERS = """struct D { const element::Record value{23}; };
using Field = const element::Record D::*;
using MutableSlot = Field*;
using ConstSlot = Field const*;
"""
SCALAR_VALUE_PEER = """namespace peer {
struct D {
    element::Record mutable_value{23};
    const element::Record const_value{23};
};
}
"""
SCALAR_VALUE_MEMBERS = """struct D {
    element::Record mutable_value{23};
    const element::Record const_value{23};
};
using FieldMutableD = element::Record D::*;
using FieldConstD = const element::Record D::*;
using FieldMutablePeer = element::Record peer::D::*;
using FieldConstPeer = const element::Record peer::D::*;
using SlotMutableD = FieldMutableD;
using SlotConstD = FieldConstD;
using SlotMutablePeer = FieldMutablePeer;
using SlotConstPeer = FieldConstPeer;
"""
SCALAR_REFERENCE_MEMBERS = """struct D {
    const element::Record valueRecord{23};
    const element::Other valueOther{23};
};
using FieldRecord = const element::Record D::*;
using MutableSlotLRecord = FieldRecord&;
using ConstSlotLRecord = FieldRecord const&;
using MutableSlotRRecord = FieldRecord&&;
using ConstSlotRRecord = FieldRecord const&&;
using FieldOther = const element::Other D::*;
using MutableSlotLOther = FieldOther&;
using ConstSlotLOther = FieldOther const&;
using MutableSlotROther = FieldOther&&;
using ConstSlotROther = FieldOther const&&;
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
ARRAY_BOUND_MEMBERS = """struct D {
    const element::Record values[2][3]{{{11}, {23}, {31}}, {{37}, {41}, {43}}};
};
using FieldKnown = const element::Record (D::*)[2][3];
using MutableSlotLKnown = FieldKnown&;
using ConstSlotLKnown = FieldKnown const&;
using MutableSlotRKnown = FieldKnown&&;
using ConstSlotRKnown = FieldKnown const&&;
using FieldUnknown = const element::Record (D::*)[][3];
using MutableSlotLUnknown = FieldUnknown&;
using ConstSlotLUnknown = FieldUnknown const&;
using MutableSlotRUnknown = FieldUnknown&&;
using ConstSlotRUnknown = FieldUnknown const&&;
"""
ARRAY_VALUE_MEMBERS = """struct D {
    element::Record mutable_values[2][3]{{{11}, {23}, {31}}, {{37}, {41}, {43}}};
    const element::Record const_values[2][3]{{{11}, {23}, {31}}, {{37}, {41}, {43}}};
};
using FieldMutableKnown = element::Record (D::*)[2][3];
using FieldConstKnown = const element::Record (D::*)[2][3];
using FieldMutableUnknown = element::Record (D::*)[][3];
using FieldConstUnknown = const element::Record (D::*)[][3];
using SlotMutableKnown = FieldMutableKnown;
using SlotConstKnown = FieldConstKnown;
using SlotMutableUnknown = FieldMutableUnknown;
using SlotConstUnknown = FieldConstUnknown;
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
    array_bounds: tuple[int | None, ...] = ()
    method_const: bool | None = None
    indirection: Literal["", "*", "&", "&&"] = "*"
    field_type: Literal["Record", "Other"] = "Record"
    owner: Literal["api::D", "peer::D"] = "api::D"


def parameter_type(
    release: Release, *, name: str = "", outer_const: bool = False
) -> str:
    indirection = release.indirection
    pointer_cv = "const " if indirection and release.qualified else ""
    pointer = f"{release.owner}::*{pointer_cv}{indirection}"
    if outer_const and indirection in ("", "*"):
        pointer += "const"
    if name:
        pointer += f" {name}"
    if release.method_const is not None:
        suffix = " const" if release.method_const else ""
        return f"int ({pointer})(int){suffix}"
    if release.array_bounds:
        bounds = "".join(
            f"[{'' if bound is None else bound}]" for bound in release.array_bounds
        )
        pointer = f"({pointer}){bounds}"
    field_cv = "const " if indirection or release.qualified else ""
    return f"{field_cv}element::{release.field_type} {pointer}"


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release
) -> AbiSnapshot:
    root.mkdir()
    indirection = release.indirection
    by_value = not indirection
    header_prelude = HEADER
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
    elif len(release.array_bounds) == 2:
        known = release.array_bounds[0] is not None
        suffix = "Known" if known else "Unknown"
        if by_value:
            suffix = ("Const" if release.qualified else "Mutable") + suffix
        declarations = ARRAY_VALUE_MEMBERS if by_value else ARRAY_BOUND_MEMBERS
        result = "(slot ? (api::D{}.*slot)[0][1].marker : 0)"
    elif release.array_bounds:
        suffix = str(release.array_bounds[0])
        declarations = ARRAY_MEMBERS
        result = f"(api::D{{}}.*({access}))[0].marker"
    elif by_value:
        suffix = ("Const" if release.qualified else "Mutable") + (
            "D" if release.owner == "api::D" else "Peer"
        )
        declarations = SCALAR_VALUE_MEMBERS
        header_prelude += SCALAR_VALUE_PEER
        result = f"({release.owner}{{}}.*slot).marker"
    elif indirection == "*":
        suffix = ""
        declarations = SCALAR_MEMBERS
        result = "(api::D{}.*(*slot)).marker"
    else:
        suffix = release.field_type
        header_prelude += "namespace element { struct Other { int marker; }; }\n"
        declarations = SCALAR_REFERENCE_MEMBERS
        result = "(api::D{}.*slot).marker"
    transport_suffix = {"": "", "*": "", "&": "L", "&&": "R"}[indirection]
    if by_value:
        alias = f"api::Slot{suffix}"
    else:
        alias = (
            ("api::ConstSlot" if release.qualified else "api::MutableSlot")
            + transport_suffix
            + suffix
        )
    spelling = alias
    if release.spelling is Spelling.MEMBER_POINTER_ALIAS:
        spelling = (
            f"api::Field{suffix}"
            + (" const" if by_value or release.qualified else "")
            + indirection
        )
    elif release.spelling is Spelling.DIRECT:
        spelling = parameter_type(release, outer_const=True)
    header = root / "api.hpp"
    header.write_text(
        header_prelude
        + "namespace api {\n"
        + declarations
        + f'}}\nextern "C" int {EXPORT}({spelling});\n',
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
    if len(release.array_bounds) == 2:
        member = "values"
        if by_value:
            member = "const_values" if release.qualified else "mutable_values"
        initializer = (
            "nullptr"
            if release.array_bounds[0] is None and standard == "c++17"
            else f"&api::D::{member}"
        )
        field = f"api::Field{suffix} field = {initializer}"
    elif by_value:
        member = "const_value" if release.qualified else "mutable_value"
        field = f"auto field = &{release.owner}::{member}"
    else:
        field = f"auto field = &api::D::value{suffix}"
    run(
        [*compile_args, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + f"static_assert(__is_same(decltype(&{EXPORT}), int (*)({parameter_type(release)})));"
        + f'int main() {{ {field}; std::printf("%d\\n", {EXPORT}({argument})); }}',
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


def _bound_edit_allows_direct_call(
    old: Release, new: Release, compiler_family: str, standard: str
) -> bool:
    if old.array_bounds[0] is None:
        return False
    if compiler_family == "gcc":
        return not old.qualified or new.qualified
    if not new.indirection:
        return standard != "c++17" and (not old.qualified or new.qualified)
    return standard != "c++17" and (new.indirection == "&&" or new.qualified)


def replay(
    root: Path,
    cc: str,
    standard: str,
    backend: str,
    *,
    array_member: bool = False,
    method_member: bool = False,
    unknown_bound: bool = False,
    indirection: Literal["", "*", "&", "&&"] = "*",
    reduced: bool = False,
) -> dict:
    cc = resolve_driver(cc)
    scalar_value = not indirection and not unknown_bound
    if scalar_value and (array_member or method_member):
        raise ValueError("select a single by-value member shape")
    compiler_family = ""
    if unknown_bound:
        array_member = True
        if indirection == "*":
            raise ValueError("the unknown-bound replay requires a reference or a value")
        toolchain = _identify(cc)
        if toolchain is None or toolchain[0] not in {"gcc", "clang"}:
            raise ValueError("the unknown-bound replay requires GCC or Clang")
        compiler_family = toolchain[0]
    if array_member and method_member:
        raise ValueError("select a single member shape")
    bounds: tuple[tuple[int | None, ...], ...] = ((),)
    if unknown_bound:
        bounds = ((2, 3), (None, 3))
    elif array_member:
        bounds = ((2,),) if indirection == "*" else ((2,), (3,))
    receivers = (False, True) if method_member else (None,)
    fields = (
        ("Record", "Other")
        if indirection in ("&", "&&") and not array_member and not method_member
        else ("Record",)
    )
    owners = ("api::D", "peer::D") if scalar_value else ("api::D",)
    states = tuple(
        Release(
            qualified,
            array_bounds=array_bounds,
            method_const=method_const,
            indirection=indirection,
            field_type=field_type,
            owner=owner,
        )
        for array_bounds, method_const, field_type, owner, qualified in product(
            bounds, receivers, fields, owners, (False, True)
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
        release: root / f"release-{index}" for index, release in enumerate(releases)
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
            old.method_const != new.method_const
            or old.array_bounds != new.array_bounds
            or old.field_type != new.field_type
            or old.owner != new.owner
        )
        qualifier_changed = old.qualified != new.qualified
        # A member function pointer that becomes ``const`` holds the same value,
        # so only a rebuild notices.
        only_method_const = member_type_changed and old == new._replace(
            method_const=old.method_const,
            qualified=old.qualified,
            spelling=old.spelling,
        )
        findings = sorted(
            (finding.kind, finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
        )
        verdict, expected = "NO_CHANGE", []
        if member_type_changed:
            verdict = "API_BREAK" if only_method_const else "BREAKING"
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
        if unknown_bound and member_type_changed:
            expected_direct = _bound_edit_allows_direct_call(
                old, new, compiler_family, standard
            )
        # In the by-value replay, the qualifier changes the member type itself.
        same_frozen_type = only_method_const or (
            not member_type_changed and (indirection != "" or not qualifier_changed)
        )
        frozen = observe_client(paths[old], paths[new]) if same_frozen_type else ()
        expected_frozen = (
            (0,)
            if unknown_bound and standard == "c++17" and old.array_bounds[0] is None
            else (23,)
        )
        if findings != expected or result.verdict != verdict:
            raise ValueError(f"{backend} {old} -> {new}: {result.verdict}, {findings}")
        if (
            typed != expected_typed
            or direct != expected_direct
            or (same_frozen_type and frozen != expected_frozen)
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
        "compiler_family": compiler_family,
        "standard": standard,
        "backend": backend,
        "array_member": array_member,
        "method_member": method_member,
        "unknown_bound": unknown_bound,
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
    shape.add_argument("--scalar-reference", choices=("lvalue", "rvalue"))
    shape.add_argument("--scalar-value", action="store_true")
    shape.add_argument("--array-member", action="store_true")
    shape.add_argument("--array-reference", choices=("lvalue", "rvalue"))
    shape.add_argument("--array-bound-reference", choices=("lvalue", "rvalue"))
    shape.add_argument("--array-bound-value", action="store_true")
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
            method_member=args.method_member or args.method_reference is not None,
            unknown_bound=args.array_bound_value
            or args.array_bound_reference is not None,
            indirection=(
                ""
                if args.array_bound_value or args.scalar_value
                else {"lvalue": "&", "rvalue": "&&"}.get(
                    args.scalar_reference
                    or args.array_reference
                    or args.array_bound_reference
                    or args.method_reference,
                    "*",
                )
            ),
            reduced=args.reduced,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
