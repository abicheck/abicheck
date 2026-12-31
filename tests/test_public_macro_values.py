# SPDX-License-Identifier: Apache-2.0
"""Every spelling of a public macro constant is compared.

Two oracles, neither of them abicheck: the C compiler evaluates each constant
expression, and a client that uses the macro is compiled against both headers.
"""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from _line_markers import in_marker

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.public_macro_constants import (
    diff_public_macro_constants,
    diff_public_macro_declarations,
)
from abicheck.extract.headers.macro_constants import observe
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.model.macro_constants import Widths, evaluate
from abicheck.model.macro_definitions import MacroTable, encode, tokens_of
from abicheck.policy.analysis_assurance._macro_values import macro_value_findings
from abicheck.workflows.dump.native import run_dump


def _number(text: str, widths: Widths = Widths()) -> object:
    """The integer *text* is for a target, or None."""
    constant = evaluate(tokens_of(text), cxx=False, widths=widths)
    return constant.value if constant and isinstance(constant.value, int) else None


_EXPRESSIONS = (
    "0",
    "007",
    "0x7fffffff",
    "0xFFFFFFFF",
    "0x100000000",
    "2147483648",
    "(-5)",
    "-2147483647 - 1",
    "1 << 31",
    "1u << 31",
    "~0",
    "~0U",
    "~0UL",
    "4096UL * 2",
    "7 / -2",
    "-7 % 3",
    "-7 / 2",
    "10u - 11u",
    "-1 < 1u",
    "-1L < 1u",
    "(unsigned char)300",
    "(signed char)200",
    "(short)0x18000",
    "((int)1) + 4",
    "(unsigned long)-1",
    "(size_t)-1",
    "(uint16_t)-1",
    "(int64_t)-1",
    "'a' + 1",
    "'\\n'",
    "'\\0'",
    "'\\x41'",
    "1 ? 2 : 3u",
    "0 ? -1 : 3u",
    "1 ? -1 : 3u",
    "1 || 0 && 0",
    "6 & 3 ^ 1 | 8",
    "1 + 2 * 3 - 4 / 2 % 3",
    "!5 == 0",
    "1 == 1 != 0",
    "(1 << 3) | (1 << 5)",
    "0b101 << 1",
)


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="the recorded sizes are those of x86-64 Linux",
)
def test_evaluation_agrees_with_the_compiler(tmp_path: Path) -> None:
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    source = tmp_path / "values.c"
    # An unsigned 64-bit result needs its own format: test it through the type.
    rows = "\n".join(
        f'_Generic(({e}), unsigned long: printf("%lu\\n", (unsigned long)({e})),'
        f' default: printf("%lld\\n", (long long)({e})));'
        for e in _EXPRESSIONS
    )
    source.write_text(
        "#include <stdio.h>\n#include <stdint.h>\n#include <stddef.h>\n"
        f"int main(void) {{ {rows} return 0; }}\n"
    )
    subprocess.run(["gcc", "-w", source, "-o", tmp_path / "values"], check=True)
    expected = subprocess.run(
        [tmp_path / "values"], check=True, capture_output=True, text=True
    ).stdout.split()
    actual = [str(_number(e)) for e in _EXPRESSIONS]
    assert dict(zip(_EXPRESSIONS, actual)) == dict(zip(_EXPRESSIONS, expected))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1 / 0",
        "1 % 0",
        "2147483647 + 1",
        "-(-2147483647 - 1)",
        "1 << 32",
        "1 << -1",
        "08",
        "1.0",
        '"a"',
        "'ab'",
        "'\\xff'",
        # The sign of plain char is the target's.
        "(char)200",
        "(mytype)1",
        "sizeof(int)",
        "NAME",
        "NAME + 1",
        "1 +",
        "(1",
        "1 2",
        "1, 2",
        "0x1FFFFFFFFFFFFFFFF",
    ],
)
def test_what_has_no_portable_value_is_not_evaluated(text: str) -> None:
    assert _number(text) is None


@pytest.mark.parametrize(
    ("long", "pointer", "values"),
    [
        (64, 64, {"~0UL": 2**64 - 1, "(size_t)-1": 2**64 - 1, "1L << 31": 2**31}),
        (32, 64, {"~0UL": 2**32 - 1, "(size_t)-1": 2**64 - 1, "1L << 31": -(2**31)}),
        (32, 32, {"~0UL": 2**32 - 1, "(size_t)-1": 2**32 - 1, "1L << 31": -(2**31)}),
    ],
)
def test_the_target_decides_the_wide_types(
    long: int, pointer: int, values: dict[str, int]
) -> None:
    widths = Widths(long, pointer)
    fixed = {
        "1 << 3": 8,
        "(int64_t)-1": -1,
        "(uint64_t)-1": 2**64 - 1,
        "~0ULL": 2**64 - 1,
    }
    for text, value in {**values, **fixed}.items():
        assert _number(text, widths) == value, text
    # Both sides are read for one target: another ``long`` is no edit.
    table = MacroTable({"N": encode(" ~0UL"), "@widths": f"{long} {pointer}"})
    constant = table.constant("N", cxx=False)
    assert constant is not None and constant.value == values["~0UL"]


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("3.14", "3.140", True),
        ("(3.14)", "314e-2", True),
        ("3.14", "3.14159", False),
        # A float constant is not the double with the same digits.
        ("3.14f", "3.14", False),
        ("0.5f", "0.5", True),  # and of another type, which is a finding too
        ("-1.5", "- 1.5", True),
        ('"ab"', '"a" "b"', True),
        ('("ab")', '"ab"', True),
        ('"a b"', '"ab"', False),
        ('L"ab"', '"ab"', False),
        ('u8"a" "b"', 'u8"ab"', True),
    ],
)
def test_literals_compare_by_value(left: str, right: str, same: bool) -> None:
    before = evaluate(tokens_of(left), cxx=True)
    after = evaluate(tokens_of(right), cxx=True)
    assert before is not None and after is not None
    if '"' in left:
        assert ((before.type, before.value) == (after.type, after.value)) is same
    else:
        assert before.same_value(after) is same


_LIBRARY_MACROS = """
#define A 1
#define B A
#define ADD(x, y) ((x) + (y))
#define SUM ADD(B, ADD(2, 3))
#define STR(x) #x
#define XSTR(x) STR(x)
#define RAW STR(B)
#define SHOWN XSTR(B)
#define JOIN(a, b) a##b
#define JOINED JOIN(A, B)
#define PASTED JOIN(1, 2)
#define SELF_CALL ADD
#define CALLED SELF_CALL(1, 2)
#define FIRST(x, ...) x
#define REST(x, ...) __VA_ARGS__
#define PICKED FIRST(7, 8, 9) REST(7, 8, 9)
#define LOOP LOOP2 + 1
#define LOOP2 LOOP + 2
#define QUOTED STR("a\\n")
#define QUOTED_CHAR STR('b')
#define COMMA (ADD((1, 2), 3))
#define NONE() 5
#define CALLED_NONE NONE()
#define NAME_ONLY ADD
"""


@pytest.mark.integration
def test_expansion_agrees_with_the_preprocessor() -> None:
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    names, macros = [], {}
    for name, tail in re.findall(r"#define (\w+)(.*)", _LIBRARY_MACROS):
        macros[name] = encode(tail)
        if macros[name].startswith("="):
            names.append(name)
    table = MacroTable(macros)
    out = subprocess.run(
        ["gcc", "-E", "-P", "-"],
        input=_LIBRARY_MACROS + "".join(f"\n@{n}@ {n}\n" for n in names),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # The label itself is expanded too, so the rows are read by position.
    rows = [row for row in out.splitlines() if row.strip()]
    assert len(rows) == len(names)
    for name, row in zip(names, rows, strict=True):
        mine = table.expansion(name)
        assert tokens_of(row)[-len(mine) :] == mine, name


@pytest.mark.parametrize(
    ("tail", "expands"),
    [
        ("(x) x", True),
        (" # x", True),
        (" F(1)", False),
        (" F(1, 2, 3)", False),
        (" F(1", False),
        (" HUGE16", False),
        (" OPT(1)", False),
        # An entry does not say how two tokens were spaced.
        (""" STR("a\\n" 'b')""", False),
    ],
)
def test_an_unreadable_expansion_is_no_value(tail: str, expands: bool) -> None:
    text = "#define STR(x) #x\n#define F(x, y) x\n#define OPT(x, ...) x __VA_OPT__(,)\n#define HUGE0 1 1\n"
    text += "".join(f"#define HUGE{i + 1} HUGE{i} HUGE{i}\n" for i in range(16))
    macros = {n: encode(rest) for n, rest in re.findall(r"#define (\w+)(.*)", text)}
    table = MacroTable({**macros, "X": encode(tail)})
    assert table.constant("X", cxx=False) is None
    # It keeps its own text, and what that depends on takes part in a comparison.
    assert (not table.meaning("X").leaves) is expands


_VALUE, _RISK, _GONE = "value", "risk", "removed"
_KINDS = {
    ChangeKind.PUBLIC_MACRO_VALUE_CHANGED: _VALUE,
    ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED: _RISK,
    ChangeKind.PUBLIC_MACRO_REMOVED: _GONE,
}


@pytest.mark.parametrize(
    ("before", "after", "change"),
    [
        (" 1", " 1", None),
        (" 1", " -1", _VALUE),
        (' "a"', ' "b"', _VALUE),
        (" 5", ' "5"', _VALUE),
        (" ((lib_err)1)", " ((lib_err)2)", _VALUE),
        (" ((lib_err)16)", " ((lib_err)0x10)", _RISK),
        (" ((lib_err)1)", ' ((lib_err)"1")', _RISK),
        (" __attribute__((aligned(8)))", " __attribute__((aligned(16)))", _VALUE),
        # Specifiers that change nothing a client declares with them.
        (" extern", "", None),
        (' __attribute__((deprecated("use 1")))', ' __attribute__((deprecated("use 2")))', None),
        # Another way to write it, or another meaning: the text does not say.
        (" x1", " x2", _RISK),
        (" 5", " ENUMERATOR", _RISK),
        ("(x) (x)", "(y) (y)", None),
        ("(x) (x + 7)", "(x) (x + 15)", _RISK),
        ("(x) (x + 7)", "(x) f(x)", _RISK),
        ("(x) x", "(x, y) x", _VALUE),
        ("(x, y) x", "(x) x", _VALUE),
        # Every old call still fits, and the body is equal.
        ("(x) x", "(x, ...) x", None),
        ("(x, ...) x", "(x) x", _VALUE),
        ("(x, ...) x", "(x, y, ...) x", _VALUE),
        ("(x) x", " 5", _VALUE),
        (" 5", "(x) x", _VALUE),
    ],
)  # fmt: skip
def test_only_a_shown_difference_is_a_change(
    before: str, after: str, change: str | None
) -> None:
    changes, _ = _changes({"N": encode(before)}, {"N": encode(after)})
    assert [_KINDS[c.kind] for c in changes] == ([change] if change else [])


@pytest.mark.parametrize(
    ("before", "after", "noted"),
    [("?", "5", ["N"]), ("5", "?", ["N"]), ("?guard", "1", []), ("?self", "?self", [])],
)
def test_a_definition_that_was_not_recorded_is_no_change(
    before: str, after: str, noted: list[str]
) -> None:
    assert _changes({"N": before}, {"N": after}) == ([], noted)


def _inventory(
    tmp_path: Path, side: str, files: dict[str, str], predefined: str = ""
) -> dict[str, str]:
    """An inventory of ``lib.h`` made by the compiler's own preprocessor."""
    from abicheck.extract.declaration_provenance import build_public_set
    from abicheck.extract.headers.macro_constants import (
        MACRO_TABLE,
        public_macro_constants,
    )

    root = tmp_path / side
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    header = root / "lib.h"
    aggregate = root / "aggregate.c"
    aggregate.write_text(f'#include "{header}"\n')
    stream = subprocess.run(
        ["gcc", "-E", "-dD", *predefined.split(), f"-I{root / 'dep'}", aggregate],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    headers, directories, have = build_public_set([header], None)

    class Parser:
        _have_public_set = have
        _pub_header_segs = headers
        _pub_dir_segs = directories
        _root = {MACRO_TABLE: observe(stream, header)}

    table = public_macro_constants(Parser(), "clang")
    assert table is not None
    return table


_SCOPE = {
    "@producer": "clang",
    "@header": "lib.h",
    "@format": "2",
    "@names": "all",
}


def _changes(
    old: dict[str, str], new: dict[str, str]
) -> tuple[list[Change], list[str]]:
    """The findings of the macro comparison, and the names its note gives."""
    left, right = (
        AbiSnapshot(
            library="l",
            version="1",
            from_headers=True,
            language_profile="c",
            public_macro_constants={**_SCOPE, **table},
        )
        for table in (old, new)
    )
    changes = diff_public_macro_constants(left, right)
    changes += diff_public_macro_declarations(left, right)
    notes = macro_value_findings(left, right)
    return (
        [c for c in changes if c.kind in _KINDS],
        [name for note in notes for name in re.findall(r"'(\w+)'", note.reason)],
    )


def _compared(old: dict[str, str], new: dict[str, str]) -> tuple[list[str], list[str]]:
    """What is claimed as a source break, and what is named as undecided: with a
    risk finding or in the note."""
    changes, noted = _changes(old, new)
    risks = [c for c in changes if _KINDS[c.kind] == _RISK]
    return (
        [f"{c.symbol}:{c.new_value}" for c in changes if c not in risks],
        [c.symbol for c in risks] + noted,
    )


_GUARDED = "#ifndef LIB_H\n#define LIB_H\n{}\n#endif\n"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("old", "new", "flags", "found", "unknown"),
    [
        # Another #include, or a macro the header does not use, hides nothing.
        ("#define F 1", "#include <stdint.h>\n#define F 2", "", ["F:2"], []),
        ("#define F 1", "#define F 2", "-DOTHER=1", ["F:2"], []),
        # The environment, not the header, explains these.
        ("#define F WIDTH", "#define F WIDTH", "-DWIDTH=9", [], ["F"]),
        ("#ifdef W\n#define F 2\n#else\n#define F 1\n#endif",
         "#ifdef W\n#define F 2\n#else\n#define F 1\n#endif", "-DW", [], ["F"]),
        ("#ifndef W\n#define F 1\n#endif", "#ifndef W\n#define F 1\n#endif",
         "-DW", [], ["F"]),
        ("#ifdef W\n#define M 1\n#endif\n#ifndef M\n#define F 1\n#endif",
         "#ifdef W\n#define M 1\n#endif\n#ifndef M\n#define F 1\n#endif",
         "-DW", [], ["F"]),
        # The same environment on both sides leaves a real edit visible.
        ("#ifdef __linux__\n#define F 1\n#endif",
         "#ifdef __linux__\n#define F 2\n#endif", "", ["F:2"], []),
        ("#ifdef __linux__\n#define F 1\n#endif",
         "#ifdef __linux__\n#endif", "", ["F:"], []),
        # The user's own definition replaces a default.
        ("#ifndef F\n#define F 1\n#endif", "#ifndef F\n#define F 1\n#endif",
         "-DF=9", [], ["F"]),
        # A system header still defines the name for the client, as it was.
        ("#define EOF (-1)", "#include <stdio.h>", "", [], []),
        # A client that does not override a default reads the new one.
        ("#ifndef F\n#define F 1\n#endif", "#ifndef F\n#define F 2\n#endif",
         "", ["F:2"], []),
        # The last definition counts, and no stream shows a saved one.
        ("#define F 1", "#define F 1\n#undef F\n#define F 3", "", ["F:3"], []),
        ('#define G 1\n#define F 1\n#pragma push_macro("F")\n#undef F\n#pragma pop_macro("F")',
         '#define G 2\n#define F 2\n#pragma push_macro("F")\n#undef F\n#pragma pop_macro("F")',
         "", ["G:2"], ["F"]),
        # Through another macro of the header, and through a call.
        ("#define MK(a,b) ((a)*100+(b))\n#define F MK(1,2)",
         "#define MK(a,b) ((a)*100+(b))\n#define F MK(1,3)", "", ["F:103"], []),
        # Other spellings of one value.
        ("#define F 16", "#define F (0x10)", "", [], []),
        ("#define F 16", "#define F (0x10u)", "", [], ["F"]),  # another type
        ("#define F (1<<4)", "#define F 0x10", "", [], []),
        ('#define F "ab"', '#define F "a" "b"', "", [], []),
        # In parentheses it joins no other literal.
        ('#define F "ab"', '#define F ("a" "b")', "", [], ["F"]),
        # Reserved to the implementation by convention, so not an interface.
        ("#define _F 1", "#define _F 2", "", [], []),
        ("#define F", "", "", ["F:"], []),
        ("#define F (1)", "#define F f()", "", [], ["F"]),
    ],
)  # fmt: skip
def test_a_macro_is_compared_on_its_own(
    tmp_path: Path, old: str, new: str, flags: str, found: list[str], unknown: list[str]
) -> None:
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    # These two rows specifically exercise an active target guard.
    target = "-D__linux__=1" if "__linux__" in old else ""
    before = _inventory(tmp_path, "old", {"lib.h": _GUARDED.format(old)}, target)
    after = _inventory(
        tmp_path, "new", {"lib.h": _GUARDED.format(new)}, f"{target} {flags}"
    )
    assert _compared(before, after) == (found, unknown)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("header", "public"),
    [
        ("flags.h", True),
        ("api/deep/flags.h", True),
        ("detail/flags.h", False),
        ("api/internal/flags.h", False),
        ("flags_p.h", False),
    ],
)
def test_macros_of_an_included_header(
    tmp_path: Path, header: str, public: bool
) -> None:
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    sides = [
        _inventory(
            tmp_path,
            side,
            {
                "lib.h": f'#include "{header}"\n#define SAME 1\n#define VIA F\n',
                header: f"#pragma once\n#define F {value}\n",
            },
        )
        for side, value in (("old", 1), ("new", 2))
    ]
    # VIA is public itself, and its value moved with the header it uses. The
    # note names a macro of a private header.
    found = (["F:2"] if public else []) + ["VIA:2"]
    assert _compared(*sides) == (found, [] if public else ["F"])


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("scope", ["file", "directory", "two_files"])
def test_client_oracle(tmp_path: Path, backend: str, scope: str) -> None:
    """A client that asserts the old value is rejected by the new header
    exactly where abicheck reports a macro."""
    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    lib = tmp_path / "libapi.so"
    subprocess.run(
        ["gcc", "-s", "-shared", "-fPIC", "-x", "c", "-", "-o", lib],
        input="int api(void){return 1;}",
        text=True,
        check=True,
    )
    old = {
        "E_IO": "(-5)",
        "F_SHIFT": "(1 << 3)",
        "F_BIG": "0x10000",
        "F_UL": "4096UL",
        "lib_max": "10",
        "F_ALIAS": "F_SHIFT",
        "F_SAME": "8",
        "F_GONE": "0x100000",
    }
    new = {
        **old,
        "E_IO": "(-6)",
        "F_SHIFT": "(1 << 4)",
        "F_BIG": "0x20000",
        "F_UL": "8192UL",
        "lib_max": "20",
        "F_SAME": "(1 << 3)",
    }
    del new["F_GONE"]
    snapshots = []
    for side, macros in (("old", old), ("new", new)):
        root = tmp_path / side
        (root / "api").mkdir(parents=True)
        body = "".join(f"#define {name} {value}\n" for name, value in macros.items())
        extra = "#include <stdint.h>\n" if side == "new" else ""
        flags = root / "api" / "flags.h"
        flags.write_text(f"#ifndef FLAGS_H\n#define FLAGS_H\n{body}#endif\n")
        header = root / "api.h"
        header.write_text(
            f'#pragma once\n{extra}#include "api/flags.h"\nint api(void);\n'
        )
        headers = [header] if scope == "file" else [flags, header]
        snapshots.append(
            run_dump(
                lib,
                "elf",
                headers,
                public_headers=headers,
                public_header_dirs=[root] if scope == "directory" else None,
                version=side,
                lang="c",
                lang_explicit=True,
                frontend=backend,
            )
        )
    rejected = set()
    for name, value in old.items():
        client = subprocess.run(
            ["gcc", "-fsyntax-only", "-x", "c", "-", f"-I{tmp_path / 'new'}"],
            input=f'#include "api.h"\n_Static_assert({name} == {value.replace("F_SHIFT", "8")}, "");\n',
            text=True,
            capture_output=True,
        )
        if client.returncode:
            rejected.add(name)
    assert rejected == set(old) - {"F_SAME"}
    result = compare(*snapshots)
    assert result.verdict == Verdict.API_BREAK
    assert {c.symbol for c in result.changes} == rejected
    assert {
        c.symbol for c in result.changes if c.kind is ChangeKind.PUBLIC_MACRO_REMOVED
    } == {"F_GONE"}
    assert not compare(snapshots[0], snapshots[0]).changes


def test_a_cut_stream_gives_no_inventory(tmp_path: Path) -> None:
    first, second = tmp_path / "a.h", tmp_path / "b.h"
    first.write_text("#define A 1\n")
    second.write_text("#define B 1\n")
    begin = f'# 1 "agg.c"\n# 1 "{in_marker(first)}" 1\n#define A 1\n# 2 "agg.c" 2\n'
    whole = begin + f'# 1 "{in_marker(second)}" 1\n#define B 1\n# 3 "agg.c" 2\n'
    payload = observe(whole, first, second)
    assert payload is not None
    assert json.loads(payload).keys() >= {"A", "B"}
    for cut in (begin, whole.rpartition("# 3")[0], "", begin + '# 1 "x.h" 2\n'):
        assert observe(cut, first, second) is None
    # A directive that renames the file makes ownership unknown.
    second.write_text('#line 4 "other.h"\n#define B 1\n')
    assert observe(whole, first, second) is None
    # What a raw string holds is no directive.
    literal = 'auto s = R"(\n#define B 2\n)";\n'
    second.write_text("#define B 1\n" + literal)
    text = whole.replace("#define B 1\n", "#define B 1\n" + literal)
    payload = observe(text, first, second)
    assert payload is not None and json.loads(payload)["B"] == "1"
