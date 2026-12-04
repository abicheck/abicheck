"""Check C++26 pack-indexed returns at C-linkage exports."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.pack_indexing import EDITION, ELEMENTS, GRAMMAR_HEAD
from abiforge.run.pack_index_callable import PROFILES as CALLABLE_PROFILES
from abiforge.run.single_factors import answer, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

SHAPES = {
    "value": ("{type}", "return 0;"),
    "pointer": ("{type} *", "return nullptr;"),
    "lvalue": ("{type} &", "static api::Selected value; return value;"),
    "rvalue": (
        "{type} &&",
        "static api::Selected value; return static_cast<api::Selected &&>(value);",
    ),
}
CALLBACK_SHAPES = {
    "callback_result": ("{type} (*)(char)", "return nullptr;"),
    "callback_parameter": ("void (*)({type})", "return nullptr;"),
    "callback_pair": ("{type} (*)({type})", "return nullptr;"),
    "callback_noexcept": ("{type} (*)({type}) noexcept", "return nullptr;"),
}
TABLE = Path(__file__).resolve().parents[2] / "formal/fixtures/pack_indexing.csv"
CONTROL = "control_return"
TEMPLATE_MEMBER_TYPES = {
    "Direct": (
        "Result (Host<int>::*)(char) const",
        "Result (Host<long>::*)(char) const",
    ),
    "Qualified": (
        "Result (owners::Outer<int>::Inner<char>::*)(char) const noexcept",
        "Result (owners::Outer<long>::Inner<char>::*)(char) const noexcept",
    ),
    "Nested": (
        "Result (Host<Token<int (*)(short)>>::*)(char)",
        "Result (Host<Token<long (*)(short)>>::*)(char)",
    ),
    "Literal": ("Result (Mark<'>'>::*)(char)", "Result (Mark<'<'>::*)(char)"),
}
ReturnMode = Literal[
    "scalar",
    "callbacks",
    "selected-callbacks",
    "wrapped-callbacks",
    "cv-callbacks",
    "template-owners",
    "alias-chains",
    "decorated-aliases",
    "stacked-aliases",
    "reference-aliases",
]


class ReturnProfile(NamedTuple):
    written: str
    concrete: tuple[str, str]
    body: str


def return_profiles(mode: ReturnMode) -> dict[str, ReturnProfile]:
    if mode == "reference-aliases":
        return {
            "lvalue_lvalue": ReturnProfile(
                "api::ArrayLValue",
                ("int (*(&)[2])(char)", "long (*(&)[2])(char)"),
                "static api::Table value; return value;",
            ),
            "lvalue_rvalue": ReturnProfile(
                "api::KeepLValue",
                ("int (*&)(char)", "long (*&)(char)"),
                "static seed::Selected value = nullptr; return value;",
            ),
            "rvalue_lvalue": ReturnProfile(
                "api::MakeLValue",
                ("int (*&)(char)", "long (*&)(char)"),
                "static seed::Selected value = nullptr; return value;",
            ),
            "rvalue_rvalue": ReturnProfile(
                "api::KeepRValue",
                ("int (*&&)(char)", "long (*&&)(char)"),
                "static seed::Selected value = nullptr; return static_cast<api::KeepRValue>(value);",
            ),
        }
    if mode == "stacked-aliases":
        return {
            "qualified_pointer": ReturnProfile(
                "api::QualifiedPointer",
                ("int (*const *)(char)", "long (*const *)(char)"),
                "return nullptr;",
            ),
            "pointer_qualified": ReturnProfile(
                "api::PointerQualified &",
                ("int (**const &)(char)", "long (**const &)(char)"),
                "static api::PointerQualified value = nullptr; return value;",
            ),
            "pointer_array": ReturnProfile(
                "api::PointerArray &",
                ("int (**(&)[2])(char)", "long (**(&)[2])(char)"),
                "static api::PointerArray value; return value;",
            ),
            "array_pointer": ReturnProfile(
                "api::ArrayPointer",
                ("int (*(*)[2])(char)", "long (*(*)[2])(char)"),
                "return nullptr;",
            ),
        }
    if mode == "decorated-aliases":
        return {
            "qualified": ReturnProfile(
                "api::Qualified &",
                ("int (*const &)(char)", "long (*const &)(char)"),
                "static api::Qualified value = nullptr; return value;",
            ),
            "pointer": ReturnProfile(
                "api::Pointer",
                ("int (**)(char)", "long (**)(char)"),
                "return nullptr;",
            ),
            "table_ref": ReturnProfile(
                "api::Table &",
                ("int (*(&)[2])(char)", "long (*(&)[2])(char)"),
                "static api::Table value; return value;",
            ),
            "table_pointer": ReturnProfile(
                "api::Relay *",
                ("int (*(*)[2])(char)", "long (*(*)[2])(char)"),
                "return nullptr;",
            ),
        }
    if mode == "alias-chains":
        return {
            "value": ReturnProfile(
                "api::Value",
                ("int (*)(char)", "long (*)(char)"),
                "return nullptr;",
            ),
            "pointer": ReturnProfile(
                "api::Pointer *",
                ("int (**)(short)", "long (**)(short)"),
                "return nullptr;",
            ),
            "const_lvalue": ReturnProfile(
                "api::Reference const&",
                (
                    "Result (*const &)(int (*)(char))",
                    "Result (*const &)(long (*)(char))",
                ),
                "static api::Reference value; return value;",
            ),
            "member_rvalue": ReturnProfile(
                "api::Move &&",
                (
                    "Result (Owner::*&&)(char) const",
                    "Result (Owner::*&&)(char) const noexcept",
                ),
                "static api::Move value; return static_cast<api::Move &&>(value);",
            ),
        }
    if mode == "template-owners":
        return {
            "const_lvalue": ReturnProfile(
                "api::Direct const&",
                (
                    "Result (Host<int>::*const &)(char) const",
                    "Result (Host<long>::*const &)(char) const",
                ),
                "static api::Direct value; return value;",
            ),
            "qualified_rvalue": ReturnProfile(
                "volatile api::Qualified &&",
                (
                    "Result (owners::Outer<int>::Inner<char>::*volatile &&)(char) const noexcept",
                    "Result (owners::Outer<long>::Inner<char>::*volatile &&)(char) const noexcept",
                ),
                "static api::Qualified value; return static_cast<volatile api::Qualified &&>(value);",
            ),
            "nested_pointer": ReturnProfile(
                "api::Nested *",
                (
                    "Result (Host<Token<int (*)(short)>>::**)(char)",
                    "Result (Host<Token<long (*)(short)>>::**)(char)",
                ),
                "return nullptr;",
            ),
            "literal_lvalue": ReturnProfile(
                "api::Literal &",
                ("Result (Mark<'>'>::*&)(char)", "Result (Mark<'<'>::*&)(char)"),
                "static api::Literal value; return value;",
            ),
        }
    if mode == "cv-callbacks":
        return {
            "const_lvalue": ReturnProfile(
                "api::Free const&",
                ("Result (*const &)(char)", "OtherResult (*const &)(char)"),
                "static api::Free value; return value;",
            ),
            "volatile_lvalue": ReturnProfile(
                "api::Volatile &",
                ("Result (*volatile &)(char)", "OtherResult (*volatile &)(char)"),
                "static api::Volatile value; return value;",
            ),
            "const_volatile_rvalue": ReturnProfile(
                "const volatile api::Exception &&",
                (
                    "Result (Owner::*const volatile &&)(char) const",
                    "Result (Owner::*const volatile &&)(char) const noexcept",
                ),
                "static api::Exception value; return static_cast<const volatile api::Exception &&>(value);",
            ),
            "const_value": ReturnProfile(
                "const api::Free",
                ("Result (*const)(char)", "OtherResult (*const)(char)"),
                "return nullptr;",
            ),
        }
    if mode == "wrapped-callbacks":
        return {
            "pointer": ReturnProfile(
                "api::Free *",
                ("Result (**)(char)", "OtherResult (**)(char)"),
                "return nullptr;",
            ),
            "lvalue": ReturnProfile(
                "api::Free &",
                ("Result (*&)(char)", "OtherResult (*&)(char)"),
                "static api::Free value; return value;",
            ),
            "rvalue": ReturnProfile(
                "api::Nested &&",
                ("Result (*&&)(int (*)(char))", "Result (*&&)(long (*)(char))"),
                "static api::Nested value; return static_cast<api::Nested &&>(value);",
            ),
            "member_lvalue": ReturnProfile(
                "api::Exception &",
                (
                    "Result (Owner::*&)(char) const",
                    "Result (Owner::*&)(char) const noexcept",
                ),
                "static api::Exception value; return value;",
            ),
        }
    if mode == "selected-callbacks":
        return {
            name.lower(): ReturnProfile(f"api::{name}", pair, "return nullptr;")
            for name, pair in CALLABLE_PROFILES.items()
        }
    shapes = CALLBACK_SHAPES if mode == "callbacks" else SHAPES
    return {
        name: ReturnProfile(
            shape.format(type="api::Selected"),
            (shape.format(type=ELEMENTS[0]), shape.format(type=ELEMENTS[1])),
            body,
        )
        for name, (shape, body) in shapes.items()
    }


def compile_release(
    root: Path,
    cc: str,
    flag: str,
    backend: str,
    index: int,
    spelling: int,
    *,
    mode: ReturnMode = "scalar",
) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    library = root / "libprobe.so"
    expr = (str(index), f"0 + {index}")[spelling]
    profiles = return_profiles(mode)
    if mode == "reference-aliases":
        aliases = [
            "namespace seed { using Selected = Pick<Index, int (*)(char), long (*)(char)>; }",
            "namespace api {",
            "using Table = seed::Selected[2];",
            "using TableRef = Table &;",
            "typedef TableRef &ArrayLValue;",
            "using LValue = seed::Selected &;",
            "using RValue = seed::Selected &&;",
            "typedef LValue &&KeepLValue;",
            "using MakeLValue = RValue &;",
            "typedef RValue &&KeepRValue;",
            "}",
            "namespace control {",
            "using Fixed = Pick<Index, void (*)(short), void (*)(short)>;",
            "using RValue = Fixed &&;",
            "typedef RValue &&KeepRValue;",
            "}",
        ]
        stable = "void (*&&)(short)"
        control = ReturnProfile(
            "control::KeepRValue",
            (stable, stable),
            "static control::Fixed value = nullptr; return static_cast<control::KeepRValue>(value);",
        )
    elif mode in {"decorated-aliases", "stacked-aliases"}:
        aliases = [
            "namespace seed { using Selected = Pick<Index, int (*)(char), long (*)(char)>; }",
            "namespace api {",
            "using Qualified = seed::Selected const;",
            "using Pointer = seed::Selected *;",
            "using Table = seed::Selected[2];",
            "typedef Table Relay;",
        ]
        if mode == "stacked-aliases":
            aliases.extend(
                [
                    "using QualifiedPointer = Qualified *;",
                    "using PointerQualified = Pointer const;",
                    "using PointerArray = Pointer[2];",
                    "typedef Relay *ArrayPointer;",
                ]
            )
        aliases.extend(
            [
                "}",
                "namespace control {",
                "using Fixed = Pick<Index, void (*)(short), void (*)(short)>;",
                "using Table = Fixed[2];",
            ]
        )
        if mode == "stacked-aliases":
            aliases.append("typedef Table *ArrayPointer;")
            stable = "void (*(*)[2])(short)"
            control = ReturnProfile(
                "control::ArrayPointer", (stable, stable), "return nullptr;"
            )
        else:
            stable = "void (*(&)[2])(short)"
            control = ReturnProfile(
                "control::Table &",
                (stable, stable),
                "static control::Table value; return value;",
            )
        aliases.append("}")
    elif mode == "alias-chains":
        aliases = [
            "struct Result {};",
            "struct Owner {};",
            "namespace seed {",
            "using Free = Pick<Index, int (*)(char), long (*)(char)>;",
            "typedef Pick<Index, int (*)(short), long (*)(short)> CStyle;",
            "using Nested = Pick<Index, Result (*)(int (*)(char)), Result (*)(long (*)(char))>;",
            "using Member = Pick<Index, Result (Owner::*)(char) const, Result (Owner::*)(char) const noexcept>;",
            "}",
            "namespace detail {",
            "using Hop = seed::Free;",
            "using First = seed::Nested;",
            "typedef First Second;",
            "using Member = seed::Member;",
            "}",
            "namespace api {",
            "using Value = detail::Hop;",
            "typedef seed::CStyle Pointer;",
            "using Reference = detail::Second;",
            "typedef detail::Member Move;",
            "}",
            "namespace control {",
            "using Fixed = Pick<Index, void (*)(short), void (*)(short)>;",
            "using Reference = Fixed;",
            "}",
        ]
        stable = "void (*const &)(short)"
        control = ReturnProfile(
            "control::Reference const&",
            (stable, stable),
            "static control::Reference value; return value;",
        )
    elif mode == "template-owners":
        aliases = [
            "struct Result {};",
            "template<class T> struct Host {};",
            "template<class T> struct Token {};",
            "template<char C> struct Mark {};",
            "namespace owners { template<class T> struct Outer { template<class U> struct Inner {}; }; }",
            "namespace api {",
            *(
                f"using {name} = Pick<Index, {first}, {second}>;"
                for name, (first, second) in TEMPLATE_MEMBER_TYPES.items()
            ),
            "}",
            "namespace control { using Direct = Pick<Index, Result (Host<short>::*)(char), Result (Host<short>::*)(char)>; }",
        ]
        stable = "Result (Host<short>::*const &)(char)"
        control = ReturnProfile(
            "control::Direct const&",
            (stable, stable),
            "static control::Direct value; return value;",
        )
    elif mode in {"selected-callbacks", "wrapped-callbacks", "cv-callbacks"}:
        aliases = [
            "struct Owner {};",
            "struct Result {};",
            "struct OtherResult {};",
            "namespace api {",
            *(
                f"using {name} = Pick<Index, {first}, {second}>;"
                for name, (first, second) in CALLABLE_PROFILES.items()
            ),
            "}",
            "namespace control {",
            "using Free = Pick<Index, void (*)(short), void (*)(short)>;",
            "}",
        ]
        if mode == "cv-callbacks":
            aliases.append(
                "namespace api { using Volatile = Pick<Index, "
                "Result (*volatile)(char), OtherResult (*volatile)(char)>; }"
            )
            cv = ("const", "volatile")[index]
            stable = f"void (*{cv} &)(short)"
            control = ReturnProfile(
                f"control::Free {cv}&",
                (stable, stable),
                "static control::Free value; return value;",
            )
        else:
            control_written, control_concrete = (
                ("control::Free *", "void (**)(short)")
                if mode == "wrapped-callbacks"
                else ("control::Free", "void (*)(short)")
            )
            control = ReturnProfile(
                control_written, (control_concrete, control_concrete), "return nullptr;"
            )
    else:
        aliases = [
            "namespace api { using Selected = Pick<Index, int, long>; }",
            "namespace control { using Selected = Pick<0, short, char>; }",
        ]
        if mode == "callbacks":
            stable = "void (*)(short) noexcept"
            control = ReturnProfile(
                "void (*)(control::Selected) noexcept",
                (stable, stable),
                "return nullptr;",
            )
        else:
            control = ReturnProfile(
                "control::Selected", ("short", "short"), "return 0;"
            )
    exports = {f"probe_{name}": profile for name, profile in profiles.items()}
    exports[CONTROL] = control
    header.write_text(
        "\n".join(
            [
                "#pragma once",
                f"enum : unsigned {{ Index = {expr} }};",
                "template<unsigned I, class... T> using Pick = T...[I];",
                *aliases,
                *(
                    f'extern "C" auto {symbol}() -> {profile.written};'
                    for symbol, profile in exports.items()
                ),
                "",
            ]
        ),
        encoding="utf-8",
    )
    assertions = [
        f"using Expected_{symbol} = {profile.concrete[index]};\n"
        f"static_assert(__is_same(decltype(&{symbol}), Expected_{symbol} (*)()));"
        for symbol, profile in exports.items()
    ] + [
        f"using Other_probe_{name} = {profile.concrete[1 - index]};\n"
        f"static_assert(!__is_same(decltype(&probe_{name}), Other_probe_{name} (*)()));"
        for name, profile in profiles.items()
    ]
    if mode == "cv-callbacks":
        assertions.extend(
            (
                "static_assert(__is_same(decltype(probe_const_value()), api::Free));",
                "static_assert(!__is_same(decltype(probe_const_value()), Expected_probe_const_value));",
                "static_assert(__is_same(decltype(probe_const_lvalue()), Expected_probe_const_lvalue));",
            )
        )
    definitions = [
        f'extern "C" auto {symbol}() -> {profile.written} {{ {profile.body} }}'
        for symbol, profile in exports.items()
    ]
    client = "\n".join(
        [
            '#include "api.hpp"',
            *assertions,
            *definitions,
        ]
    )
    run(
        [
            cc,
            flag,
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        root,
        client,
    )
    symbols = run(["nm", "-D", "--defined-only", library], root).stdout
    if {line.split()[-1] for line in symbols.splitlines()} != exports.keys():
        raise ValueError(f"unexpected exports in {library}")
    return inspect(library, header, backend, [flag], castxml_compiler=cc)


def replay(
    root: Path,
    cc: str,
    backend: str,
    *,
    reduced: bool = False,
    mode: ReturnMode = "scalar",
) -> dict:
    standard = std_flag_for_driver(cc, STANDARD_BY_NAME[EDITION])
    if standard is None:
        raise ValueError(f"{cc} cannot select {EDITION}")
    flag = f"-std={standard}"
    profiles = return_profiles(mode)
    probes = {f"probe_{name}" for name in profiles}
    states = tuple(product(range(2), repeat=2))
    releases = {
        state: compile_release(
            root / f"{state[0]}-{state[1]}",
            cc,
            flag,
            backend,
            *state,
            mode=mode,
        )
        for state in states
    }
    with TABLE.open(encoding="utf-8") as table:
        certified = [tuple(map(int, row)) for row in csv.reader(table)]
    chosen = [state for state in states if not reduced or state[1] == 0]
    rows, compact = {}, {}
    for old, new in product(chosen, repeat=2):
        findings = answer(releases[old], releases[new])["findings"]
        changed = {name for kind, name in findings if kind == "FUNC_RETURN_CHANGED"}
        expected = probes if old[0] != new[0] else set()
        if changed != expected:
            raise ValueError(
                f"{backend} {old} to {new}: expected {sorted(expected)}, got {sorted(changed)}"
            )
        for shape_id, (name, profile) in enumerate(profiles.items()):
            row = {
                "shape": name,
                "old": profile.concrete[old[0]],
                "new": profile.concrete[new[0]],
                "changed": f"probe_{name}" in changed,
            }
            rows[shape_id, old, new] = row
            if old[1] == new[1] == 0:
                compact[shape_id, old[0], new[0]] = row
    if len(certified) != len(compact) or set(certified) != compact.keys():
        raise ValueError("compiled compact rows differ from the Lean schedule")
    for (shape_id, old, new), row in rows.items():
        if row != compact[shape_id, old[0], new[0]]:
            raise ValueError("the compact schedule changes the observed projection")
    return {
        "standard": EDITION,
        "standard_flag": flag,
        "grammar": GRAMMAR_HEAD,
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "reference_scenarios": len(profiles) * len(states) ** 2,
        "executed_scenarios": len(rows),
        "compact_rows": [compact[key] for key in certified],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--callbacks", dest="mode", action="store_const", const="callbacks"
    )
    modes.add_argument(
        "--selected-callbacks",
        dest="mode",
        action="store_const",
        const="selected-callbacks",
    )
    modes.add_argument(
        "--wrapped-callbacks",
        dest="mode",
        action="store_const",
        const="wrapped-callbacks",
    )
    modes.add_argument(
        "--cv-callbacks", dest="mode", action="store_const", const="cv-callbacks"
    )
    modes.add_argument(
        "--template-owners", dest="mode", action="store_const", const="template-owners"
    )
    modes.add_argument(
        "--alias-chains", dest="mode", action="store_const", const="alias-chains"
    )
    modes.add_argument(
        "--decorated-aliases",
        dest="mode",
        action="store_const",
        const="decorated-aliases",
    )
    modes.add_argument(
        "--stacked-aliases", dest="mode", action="store_const", const="stacked-aliases"
    )
    modes.add_argument(
        "--reference-aliases",
        dest="mode",
        action="store_const",
        const="reference-aliases",
    )
    parser.set_defaults(mode="scalar")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-pack-index-returns-") as tmp:
        receipt = replay(
            Path(tmp),
            args.cc,
            args.backend,
            reduced=args.reduced,
            mode=args.mode,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
