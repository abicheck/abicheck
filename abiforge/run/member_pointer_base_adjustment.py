"""Replay converted C++ member pointers across a base layout change."""

from __future__ import annotations

import argparse
import csv
import json
import os
import tempfile
from enum import StrEnum
from itertools import product
from pathlib import Path
from typing import NamedTuple

from abiforge.checkers.abicheck import CHECKER, REFUSED
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver

TABLE = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/member_pointer_base_adjustment.csv"
)
KINDS = {"base_class_offset_changed", "base_class_position_changed"}
STANDARDS = ("c++17", "c++20", "c++23")


class Profile(StrEnum):
    ALIAS = "alias"
    DIRECT = "direct"
    INDIRECT = "indirect"
    REFERENCES = "references"


EXPORTS = {
    Profile.ALIAS: ("invoke", "read_field"),
    Profile.DIRECT: ("invoke", "read_field"),
    Profile.INDIRECT: ("invoke", "invoke_direct_slot", "read_direct_slot", "read_slot"),
    Profile.REFERENCES: (
        "invoke",
        "invoke_rref",
        "read_direct_lref",
        "read_lref",
        "read_rref",
    ),
}


class Release(NamedTuple):
    reordered: bool
    method_spelling: bool = False
    field_spelling: bool = False


CLIENT = r"""#include "api.hpp"
#include <cstdio>
int main() {
    api::PM converted = &api::Base::read;
    api::Field field = &api::Base::value;
#if REFERENCES
    api::Field null_field = nullptr;
    const int invoked = invoke(converted);
    const int read = read_lref(field);
    const int null_result = read_lref(null_field);
    const int invoked_rref = invoke_rref(static_cast<api::PM&&>(converted));
    const int read_rref_value = read_rref(static_cast<api::Field&&>(field));
    if (read_rref(static_cast<api::Field&&>(null_field)) != 0) return 1;
#elif INDIRECT
    api::Field null_field = nullptr;
    const int invoked = invoke(&converted);
    const int read = read_slot(&field);
    const int null_result = read_slot(&null_field);
    if (read_slot(nullptr) != 0) return 1;
#else
    const int invoked = invoke(converted);
    const int read = read_field(field);
    const int null_result = read_field(nullptr);
#endif
    std::printf("%d %d %d %d %d %d %d %d", direct(), invoked,
                unconverted(&api::Base::read), other(&control::D::read),
                read, unconverted_field(&api::Base::value),
                other_field(&control::D::value), null_result);
#if REFERENCES
    std::printf(" %d %d %d", invoked_rref, read_rref_value, read_direct_lref(field));
#elif INDIRECT
    std::printf(" %d %d", invoke_direct_slot(&converted), read_direct_slot(&field));
#endif
    std::printf(" %d\n", base_offset());
}
"""

PROVIDER = """#include "api.hpp"
#include <cstdint>
int api::Base::read() const { return value; }
int control::D::read() const { return 31; }
static api::D object;
static void init() { object.Other::value = 11; object.Base::value = 23; }
extern "C" int direct() { init(); return object.Base::read(); }
#if REFERENCES
extern "C" int invoke(api::MethodLRef pm) { init(); return (object.*pm)(); }
extern "C" int invoke_rref(api::PM&& pm) { init(); return (object.*pm)(); }
extern "C" int read_lref(api::Field const& field) {
    init(); return field ? object.*field : 0;
}
extern "C" int read_rref(api::FieldRRef field) {
    init(); return field ? object.*field : 0;
}
extern "C" int read_direct_lref(api::Field& field) { return read_lref(field); }
extern "C" int unconverted_field(api::BaseField const& slot) {
    init(); return static_cast<api::Base &>(object).*slot;
}
extern "C" int other(control::PM const& pm) { return (control::D{}.*pm)(); }
extern "C" int chained_reference(api::Field const*&) { return 0; }
#elif INDIRECT
extern "C" int invoke(api::MethodSlot pm) { init(); return (object.**pm)(); }
extern "C" int read_slot(api::Field const* slot) {
    init(); return slot && *slot ? object.**slot : 0;
}
extern "C" int invoke_direct_slot(api::MethodSlot pm) { return invoke(pm); }
extern "C" int read_direct_slot(api::Field* slot) { return read_slot(slot); }
extern "C" int late_alias(shadow::late::Field const* slot) {
    return control::D{37}.**slot;
}
#else
extern "C" int invoke(api::PM pm) { init(); return (object.*pm)(); }
extern "C" int read_field(api::Field slot) {
    init(); return slot ? object.*slot : 0;
}
#endif
extern "C" int unconverted(api::BasePM pm) {
    init(); return (static_cast<api::Base &>(object).*pm)();
}
#if !REFERENCES
extern "C" int other(control::PM pm) { return (control::D{}.*pm)(); }
extern "C" int unconverted_field(api::BaseField slot) {
    init(); return static_cast<api::Base &>(object).*slot;
}
#endif
extern "C" int other_field(control::Field slot) { return control::D{37}.*slot; }
extern "C" int nested_field(int control::Owner::***) { return 0; }
extern "C" int deep_field(api::DeepField) { return 0; }
extern "C" int base_offset() {
    return static_cast<int>(reinterpret_cast<std::uintptr_t>(static_cast<api::Base*>(&object))
                            - reinterpret_cast<std::uintptr_t>(&object));
}
"""


def build(
    root: Path,
    cc: str,
    release: Release,
    *,
    profile: Profile = Profile.ALIAS,
    standard: str = "c++17",
) -> None:
    root.mkdir()
    direct = profile == Profile.DIRECT
    indirect = profile == Profile.INDIRECT
    references = profile == Profile.REFERENCES
    order = "Base, Other" if release.reordered else "Other, Base"
    method_alias = (
        "typedef int (D::*PM)() const;"
        if release.method_spelling and not direct
        else "using PM = int (D::*)() const;"
    )
    field_alias = (
        "typedef int D::*Field;"
        if release.field_spelling and not direct
        else "using Field = int D::*;"
    )
    method_owner = "::api::Owner" if release.method_spelling else "api::Owner"
    field_owner = "::api::Owner" if release.field_spelling else "api::Owner"
    method_param = f"int ({method_owner}::*)() const" if direct else "api::PM"
    field_param = f"int {field_owner}::*" if direct else "api::Field"
    field_export = "read_field"
    if indirect:
        method_param = "api::MethodSlot"
        field_param = "api::Field const*"
        field_export = "read_slot"
    elif references:
        method_param = "api::MethodLRef"
        field_param = "api::Field const&"
        field_export = "read_lref"
    base_method = "int (api::Base::*)() const" if direct else "api::BasePM"
    base_field = "int api::Base::*" if direct else "api::BaseField"
    other_method = "int (control::Owner::*)() const" if direct else "control::PM"
    other_field = "int control::Owner::*" if direct else "control::Field"
    if references:
        base_field = "api::BaseField const&"
        other_method = "control::PM const&"
    (root / "api.hpp").write_text(
        f"""#define INDIRECT {int(indirect)}
#define REFERENCES {int(references)}
namespace api {{
struct Other {{ int value; }};
struct Base {{ int value; int read() const; }};
struct D : {order} {{}};
using Owner = D;
{method_alias}
{field_alias}
using BasePM = int (Base::*)() const;
using BaseField = int Base::*;
using MethodSlot = PM const*;
#if REFERENCES
using MethodLRef = PM const&;
using FieldRRef = Field&&;
#endif
using DeepField = Field const**;
}}
namespace control {{
struct D {{ int value; int read() const; }};
using Owner = D;
using PM = int (D::*)() const;
using Field = int D::*;
}}
extern "C" int direct();
extern "C" int invoke({method_param});
extern "C" int unconverted({base_method});
extern "C" int other({other_method});
extern "C" int {field_export}({field_param});
extern "C" int unconverted_field({base_field});
extern "C" int other_field({other_field});
extern "C" int nested_field(int control::Owner::***);
extern "C" int deep_field(api::DeepField);
extern "C" int base_offset();
#if REFERENCES
extern "C" int invoke_rref(api::PM&&);
extern "C" int read_rref(api::FieldRRef);
extern "C" int read_direct_lref(int ::api::D::*&);
extern "C" int chained_reference(api::Field const*&);
#endif
#if INDIRECT
extern "C" int invoke_direct_slot(int (::api::D::*const *)() const);
extern "C" int read_direct_slot(int ::api::D::**);
namespace shadow::late {{ using Field = int control::D::*; }}
using namespace shadow;
extern "C" int late_alias(late::Field const*);
namespace late {{ using Field = int api::D::*; }}
#endif
""",
        encoding="utf-8",
    )
    run(
        [
            cc,
            f"-std={standard}",
            "-pedantic-errors",
            "-fPIC",
            "-shared",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            "libprobe.so",
        ],
        root,
        PROVIDER,
    )
    run(
        [
            cc,
            f"-std={standard}",
            "-pedantic-errors",
            "-x",
            "c++",
            "-",
            "-L.",
            "-lprobe",
            "-o",
            "client",
        ],
        root,
        CLIENT,
    )
    imports = run(["nm", "-u", "client"], root).stdout
    if not {
        "direct",
        *EXPORTS[profile],
        "unconverted",
        "other",
        "unconverted_field",
        "other_field",
        "base_offset",
    } <= {line.split()[-1] for line in imports.splitlines()}:
        raise ValueError(f"unexpected consumer imports in {root}")


def observe_client(old: Path, new: Path) -> tuple[int, ...]:
    output = run(
        ["env", f"LD_LIBRARY_PATH={new}", old / "client"],
        old,
    ).stdout
    return tuple(map(int, output.split()))


def affected(changes: list[dict]) -> list[tuple[str, str, str, str, tuple[str, ...]]]:
    return sorted(
        (
            row["kind"],
            row["symbol"],
            row["old_value"],
            row["new_value"],
            tuple(row.get("affected_symbols") or ()),
        )
        for row in changes
        if row["kind"] in KINDS
    )


def expected_findings(
    old: Release, new: Release, *, profile: Profile = Profile.ALIAS
) -> list[tuple[str, str, str, str, tuple[str, ...]]]:
    if old.reordered == new.reordered:
        return []
    before = ["Base", "Other"] if old.reordered else ["Other", "Base"]
    # The caller of these passes a member pointer of ``D`` a few levels deeper.
    deeper = {"deep_field"}
    if profile == Profile.REFERENCES:
        deeper.add("chained_reference")
    users = tuple(sorted({*EXPORTS[profile], *deeper}))
    return [
        ("base_class_offset_changed", "api::D", "0", "32", users),
        ("base_class_offset_changed", "api::D", "32", "0", users),
        (
            "base_class_position_changed",
            "api::D",
            str(before),
            str(before[::-1]),
            users,
        ),
    ]


def expected_client(old: Release, new: Release, profile: Profile) -> tuple[int, ...]:
    converted = 11 if old.reordered != new.reordered else 23
    extra_reads = {
        Profile.INDIRECT: (converted, converted),
        Profile.REFERENCES: (converted, converted, converted),
    }.get(profile, ())
    return (
        23,
        converted,
        23,
        31,
        converted,
        23,
        37,
        0,
        *extra_reads,
        0 if new.reordered else 4,
    )


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool = False,
    profile: Profile = Profile.ALIAS,
    standard: str = "c++17",
) -> dict:
    cc = resolve_driver(cc)
    releases = [Release(*parts) for parts in product((False, True), repeat=3)]
    layouts = [Release(reordered) for reordered in (False, True)]
    with TABLE.open(encoding="utf-8") as table:
        canonical = [
            (Release(bool(int(old))), Release(bool(int(new))))
            for old, new in csv.reader(table)
        ]
    if len(canonical) != 4 or set(canonical) != set(product(layouts, repeat=2)):
        raise ValueError("invalid Lean schedule for ordered base layouts")

    roots = {
        row: root / "-".join(str(int(value)) for value in row)
        for row in (layouts if reduced else releases)
    }
    snapshots = {}
    matched = {}
    for row, path in roots.items():
        build(path, cc, row, profile=profile, standard=standard)
        matched[row] = observe_client(path, path)
        if matched[row] != expected_client(row, row, profile):
            raise ValueError(f"{row}: unexpected matched client values {matched[row]}")
        snapshots[row] = inspect(
            path / "libprobe.so",
            path / "api.hpp",
            backend,
            [f"-std={standard}"],
            castxml_compiler=cc,
        )
    rows = {}
    for old, new in canonical if reduced else product(releases, repeat=2):
        changed = old.reordered != new.reordered
        client = observe_client(roots[old], roots[new])
        if client != expected_client(old, new, profile):
            raise ValueError(f"{old} -> {new}: unexpected client values {client}")
        result = CHECKER.judge(snapshots[old], snapshots[new])
        if result.verdict == REFUSED:
            raise ValueError(
                f"{backend} {old} -> {new}: checker refused the comparison"
            )
        findings = affected(
            [
                {
                    "kind": c.kind.lower(),
                    "symbol": c.symbol,
                    "old_value": c.old_value,
                    "new_value": c.new_value,
                    "affected_symbols": c.affected_symbols,
                }
                for c in result.findings
            ]
        )
        if findings != expected_findings(old, new, profile=profile):
            raise ValueError(
                f"{backend} {old} -> {new}: unexpected attribution {findings}"
            )
        verdict = result.verdict
        if (verdict == "BREAKING") != changed:
            raise ValueError(f"{backend} {old} -> {new}: unexpected verdict {verdict}")
        rows[old, new] = {
            "client": client[:-1],
            "offsets": (matched[old][-1], client[-1]),
            "findings": findings,
            "verdict": verdict,
        }
    for (old, new), observed in rows.items():
        if observed != rows[Release(old.reordered), Release(new.reordered)]:
            raise ValueError("declarator spelling changed the projected observation")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": standard,
        "direct": profile == Profile.DIRECT,
        "indirect": profile == Profile.INDIRECT,
        "profile": profile.value,
        "compiled_releases": len(roots),
        "reference_scenarios": 64,
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in canonical],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default=os.environ.get("CXX", "clang++"))
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--std", choices=STANDARDS, default="c++17")
    parser.add_argument("--reduced", action="store_true")
    profile = parser.add_mutually_exclusive_group()
    for name in (Profile.DIRECT, Profile.INDIRECT, Profile.REFERENCES):
        profile.add_argument(
            f"--{name}", dest="profile", action="store_const", const=name
        )
    parser.set_defaults(profile=Profile.ALIAS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-member-pointer-") as tmp:
        result = replay(
            Path(tmp),
            args.cc,
            args.backend,
            reduced=args.reduced,
            profile=args.profile,
            standard=args.std,
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
