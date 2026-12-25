# SPDX-License-Identifier: Apache-2.0
"""Every form of a public macro is compared, judged by a compiled client.

The oracle is the C compiler: one client per macro is compiled against both
headers and prints the value and the type of a use.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.buildsource.source_extractors.clang_macros import (
    macros_from_preprocessor,
)
from abicheck.checker import compare
from abicheck.compare.public_macro_constants import (
    diff_public_macro_constants,
    diff_public_macro_declarations,
    diff_public_macro_enumerators,
)
from abicheck.compare.source_replay_twins import (
    SOURCE_REPLAY_EVIDENCE,
    drop_replay_twins,
)
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.entities import EnumMember, EnumType
from abicheck.model.fact import Fact
from abicheck.model.macro_constants import evaluate
from abicheck.model.macro_definitions import MacroTable, encode
from abicheck.model.public_macro_values import ALL_NAMES, NAMES_KEY
from abicheck.policy.analysis_assurance._macro_values import macro_value_findings
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump

VALUE = ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
EXPANSION = ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED
REMOVED = ChangeKind.PUBLIC_MACRO_REMOVED
ADDED = ChangeKind.PUBLIC_MACRO_ADDED
VERSION = ChangeKind.PUBLIC_MACRO_VERSION_CHANGED

#: ``#define NAME<old>`` -> ``#define NAME<new>`` and a use of NAME, written M.
#: None as a definition means that the header has none.
_EDITS: tuple[tuple[str | None, str | None, str], ...] = (
    (" 16", " 32", "M"),
    (" 16", " 0x10", "M"),
    (" 16", " (1 << 4)", "M"),
    (" 16", " 16u", "M"),
    (" 16", " 16L", "M"),
    (" 65536", " 65537", "M"),
    (" (-1)", " (~0)", "M"),
    (" (-1)", " (0u - 1)", "M"),
    (" (BASE + 1)", " (BASE + 2)", "M"),
    (" (BASE + 1)", " (1 + BASE)", "M"),
    (" ((unsigned char)300)", " 44", "M"),
    (" (7 / 2)", " (7 % 4)", "M"),
    (" (3 > 2 ? 5 : 6)", " (3 < 2 ? 5 : 6)", "M"),
    (" 'a'", " 97", "M"),
    (" 'a'", " 'b'", "M"),
    (" 1.5", " 1.25", "M"),
    (" 1.5", " 15e-1", "M"),
    (" 1.5", " 1.5f", "M"),
    (' "abc"', ' "abd"', "M"),
    (' "abc"', ' "a" "bc"', "M"),
    (' "\\x41"', ' "A"', "M"),
    ("(v) ((v) * 2)", "(v) ((v) * 3)", "M(4)"),
    ("(v) ((v) * 2)", "(x) ((x) * 2)", "M(4)"),
    ("(v) TWICE(v)", "(v) ((v) * 2)", "M(4)"),
    ("(v) ((v) * 2)", "(v, w) ((v) * (w))", "M(4)"),
    ("(v) ((v) * 2)", "(v, ...) ((v) * 2)", "M(4)"),
    ("(v) ((v) * 2)", " 2", "M(4)"),
    (" 2", "(v) ((v) * 2)", "M"),
    (" 2", None, "M"),
    ("(v) ((v) * 2)", None, "M(4)"),
    (None, " 5", "0"),
    (None, "(v) (v)", "0"),
)
_SHOW = """#include <stdio.h>
#include "api.h"
#define SHOW(e) printf(_Generic((e), int: "i %d", unsigned: "u %u", long: "l %ld", \\
    unsigned char: "h %d", float: "f %f", double: "d %f", char *: "s %s", default: "?"), (e))
int main(void) { SHOW(@); return 0; }
"""


def _headers() -> tuple[str, str]:
    sides = []
    for side in (0, 1):
        lines = [
            "#pragma once",
            "#define LIB_VERSION_MAJOR 1",
            f"#define LIB_VERSION_MINOR {side}",
            "#define LIB_VERSION_PATCH 0",
            "#define LIB_VERSION (LIB_VERSION_MAJOR * 100 + LIB_VERSION_MINOR)",
            "#define BASE 3",
            "#define TWICE(v) ((v) * 2)",
        ]
        lines += [
            f"#define M{i}{edit[side]}"
            for i, edit in enumerate(_EDITS)
            if edit[side] is not None
        ]
        sides.append("\n".join([*lines, "int api(void);", ""]))
    return sides[0], sides[1]


def _client(root: Path, use: str) -> str | None:
    """What a client of the header in *root* prints, or None if it is rejected."""
    built = subprocess.run(
        ["gcc", "-std=c11", "-w", "-Werror=implicit-function-declaration", "-xc", "-"]
        + ["-I", str(root), "-o", str(root / "client")],
        input=_SHOW.replace("@", use),
        text=True,
        capture_output=True,
    )
    if built.returncode:
        return None
    return subprocess.run([root / "client"], capture_output=True, text=True).stdout


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_every_form_agrees_with_a_compiled_client(tmp_path: Path, backend: str) -> None:
    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    lib = tmp_path / "libapi.so"
    subprocess.run(
        ["gcc", "-g0", "-s", "-shared", "-fPIC", "-xc", "-", "-o", lib],
        input="int api(void){return 1;}",
        text=True,
        check=True,
    )
    snapshots = []
    for side, text in zip(("old", "new"), _headers(), strict=True):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(text)
        snapshot = run_dump(
            lib,
            "elf",
            [root / "api.h"],
            public_headers=[root / "api.h"],
            version=side,
            lang="c",
            lang_explicit=True,
            frontend=backend,
        )
        save_snapshot(snapshot, root / "s.json")
        snapshots.append(load_snapshot(root / "s.json"))
    found = {c.symbol: c.kind for c in compare(*snapshots).changes}
    for i, (before, after, use) in enumerate(_EDITS):
        name = f"M{i}"
        use = use.replace("M", name)
        old, new = _client(tmp_path / "old", use), _client(tmp_path / "new", use)
        assert old is not None, (before, use)
        kind = found.pop(name, None)
        case = (before, after, old, new, kind)
        if after is None:
            assert new is None and kind is REMOVED, case
        elif before is None:
            assert kind is ChangeKind.PUBLIC_MACRO_ADDED, case
        elif new is None:
            assert kind is VALUE, case
        elif new == old:
            assert kind is None, case
        elif before.startswith("("):
            assert kind is ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED, case
        else:
            # The value moved, or only the type did.
            moved = old.split(maxsplit=1)[1] != new.split(maxsplit=1)[1]
            assert kind is (VALUE if moved else EXPANSION), case
    assert found == {"LIB_VERSION": VERSION, "LIB_VERSION_MINOR": VERSION}


@pytest.mark.parametrize(
    ("text", "cxx", "constant"),
    [
        ("4294967295", False, ("long", 4294967295)),
        ("0xffffffff", False, ("unsigned int", 4294967295)),
        ("-1 < 1u", False, ("int", 0)),
        ("-1 < 1L", False, ("int", 1)),
        ("-7 / 2", False, ("int", -3)),
        ("-7 % 2", False, ("int", -1)),
        ("(uint8_t)-1", False, ("unsigned char", 255)),
        ("(uint8_t)-1 + 0", False, ("int", 255)),
        ("(size_t)-1", False, ("unsigned long", 2**64 - 1)),
        ("'a'", True, ("char", 97)),
        ("0b101 | 1'000", True, ("int", 1005)),
        ("2147483647 + 1", False, None),  # signed overflow
        ("1 / 0", False, None),
        ("1 << 40", False, None),
        ("sizeof(int)", False, None),
        ("a", False, None),
        ("", False, None),
        ("( 1", False, None),
        ("1 2", False, None),
        ("{ 1, 2 }", False, None),
        ("(signed)", False, None),
    ],
)
def test_constants(text: str, cxx: bool, constant: tuple[str, object] | None) -> None:
    table = MacroTable({"N": encode(" " + text)})
    value = evaluate(table.expansion("N"), cxx=cxx)
    assert (value and (value.type, value.value)) == constant


def test_an_expansion_never_recurses() -> None:
    table = MacroTable(
        {"A": encode(" B"), "B": encode(" A + C(A)"), "C": encode("(x) A(x) C(x)")}
    )
    assert table.expansion("A") == tuple("A + A ( A ) C ( A )".split())


def test_a_definition_past_the_limit_is_not_recorded() -> None:
    assert encode(" 1" + " + 1" * 2000) == "?"
    assert encode("(a") == "?"


_SCOPE = {
    "@producer": "clang",
    "@header": "api.h",
    "@environment": "e",
    NAMES_KEY: ALL_NAMES,
}


def _snapshot(macros: dict[str, str], *enums: EnumType) -> AbiSnapshot:
    entries = {
        n: t.strip() if t[1:].isdigit() else encode(t) for n, t in macros.items()
    }
    snapshot = AbiSnapshot(
        library="l",
        version="1",
        language_profile="c",
        public_macro_constants={**_SCOPE, **entries},
    )
    snapshot.declarations.enums.extend(enums)
    return snapshot


def _function(name: str, arity: int) -> Function:
    f = Function(name, name, "int", params=[Param("a", "int")] * arity)
    f.declared_in_headers_fact = Fact.present(True)
    return f


def _found(old: AbiSnapshot, new: AbiSnapshot) -> list[tuple[ChangeKind, str]]:
    changes = diff_public_macro_constants(old, new)
    changes += diff_public_macro_enumerators(old, new)
    changes += diff_public_macro_declarations(old, new)
    return [(c.kind, c.symbol) for c in changes]


@pytest.mark.parametrize(
    ("before", "after", "kind"),
    [
        (' __attribute__((visibility("default")))', " __declspec(dllexport)", None),
        ("", " extern", None),
        (' extern "C" {', "", None),
        (" [[deprecated]] inline", " inline", None),
        (" __stdcall", " __cdecl", VALUE),
        (" __attribute__((ms_abi)) extern", " __attribute__((__ms_abi__))", None),
        (" __attribute__((sysv_abi))", "", None),
        ("(x) __attribute__((x, ms_abi))", "(x) __attribute__((x))", VALUE),
        (" __attribute__((visibility", " __attribute__((x)) y", EXPANSION),
        (" f", " g", EXPANSION),
        ("(x) #x", "(x) (x)", EXPANSION),
        # Nothing says that `open` is a function a use of N calls.
        (" open", "(p) open64(p)", VALUE),
        ("(p) open64(p)", " open", VALUE),
        ("(a, ...) f(a)", "(...) f(1)", EXPANSION),
        ("(a, ...) f(a)", "(a) f(a)", VALUE),
        ("(a) f(a)", "(a, b, ...) f(a)", VALUE),
        ("() 1", "(a) 1", VALUE),
    ],
)
def test_two_definitions(before: str, after: str, kind: ChangeKind | None) -> None:
    found = _found(_snapshot({"N": before}), _snapshot({"N": after}))
    assert found == ([] if kind is None else [(kind, "N")])


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("LIB_VERSION", VERSION),
        ("LIB_VERSION_STRING", VERSION),
        ("LIB_VER_NUM", VERSION),
        ("LIB_VERNUM", VERSION),
        ("LIB_CONFIG_VERSION", VALUE),
        ("TLS_VERSION", VALUE),
        ("LIB_ABI_VERSION", VALUE),
        ("LIB_API_VERSION_MAJOR", VALUE),
        ("LIB_PROTOCOL_VERSION", VALUE),
        ("LIB_MIN_VERSION", VALUE),
        ("LIB_CONVERSION", VALUE),
        ("LIB_MAJOR", VALUE),
    ],
)
def test_a_release_number_is_no_contract(name: str, kind: ChangeKind) -> None:
    release = {f"LIB_VERSION_{part}": " 1" for part in ("MAJOR", "MINOR", "PATCH")}
    later = {**release, "LIB_VERSION_PATCH": " 2"}
    for old, new in ((" 1", " 2"), (' "1.0"', ' "1.1"')):
        before, after = {name: old}, {name: new}
        # The name alone lowers nothing.
        assert _found(_snapshot(before), _snapshot(after)) == [(VALUE, name)]
        # Nor does it beside a release that is the same, or an earlier one.
        assert _found(
            _snapshot({**release, **before}), _snapshot({**release, **after})
        ) == [(VALUE, name)]
        assert (VALUE, name) in _found(
            _snapshot({**later, **before}), _snapshot({**release, **after})
        )
        assert dict(
            (n, k)
            for k, n in _found(
                _snapshot({**release, **before}), _snapshot({**later, **after})
            )
        ) == {name: kind, "LIB_VERSION_PATCH": VERSION}


@pytest.mark.parametrize(
    ("before", "after", "releases"),
    [
        # How released headers write it; the client asks for the number each time.
        (
            {"H_MAJOR": " 0", "H_MINOR": " 14", "H_PATCH": " 1", "H_SONAME": " 1"},
            {"H_MAJOR": " 1", "H_MINOR": " 2", "H_PATCH": " 0", "H_SONAME": " 2"},
            {"H_MAJOR", "H_MINOR", "H_PATCH"},
        ),
        (
            {
                "A_MAIN_VERSION": " 2",
                "A_SUB_VERSION": " 4",
                "A_SUBSUB_VERSION": " 6",
                "A_DATE": ' "May 4, 2016"',
            },
            {
                "A_MAIN_VERSION": " 3",
                "A_SUB_VERSION": " 3",
                "A_SUBSUB_VERSION": " 1",
                "A_DATE": ' "Jan 10, 2024"',
            },
            {"A_MAIN_VERSION", "A_SUB_VERSION", "A_SUBSUB_VERSION", "A_DATE"},
        ),
        (
            {"S_MAJOR_VERSION": " 1", "S_MINOR_VERSION": " 1", "S_PATCHLEVEL": " 8"},
            {"S_MAJOR_VERSION": " 1", "S_MINOR_VERSION": " 1", "S_PATCHLEVEL": " 9"},
            {"S_PATCHLEVEL"},
        ),
        ({"L_RELEASE": ' "L 5.4.4"'}, {"L_RELEASE": ' "L 5.4.6"'}, {"L_RELEASE"}),
        (
            {"X_DOTTED_VERSION": ' "1.1.34"', "X_VERSION": " 10134"},
            {"X_DOTTED_VERSION": ' "1.1.39"', "X_VERSION": " 10139"},
            {"X_DOTTED_VERSION", "X_VERSION"},
        ),
        # A key that was let go beside a release, and two parts of three.
        (
            {"G_VERSION_MAJOR": " 1", "G_VERSION_MINOR": " 1", "G_VERSION_PATCH": " 1"}
            | {"G_RELEASE": " 0"},
            {"G_VERSION_MAJOR": " 1", "G_VERSION_MINOR": " 1", "G_VERSION_PATCH": " 2"}
            | {"G_RELEASE": " 1"},
            {"G_VERSION_PATCH"},
        ),
        (
            {"T_MAJOR_VERSION": " 1", "T_MINOR_VERSION": " 1"},
            {"T_MAJOR_VERSION": " 1", "T_MINOR_VERSION": " 2"},
            set(),
        ),
    ],
)
def test_the_parts_of_a_release_are_told_by_what_they_add_up_to(
    before: dict[str, str], after: dict[str, str], releases: set[str]
) -> None:
    found = {n: k for k, n in _found(_snapshot(before), _snapshot(after))}
    changed = {name for name in before if before[name] != after[name]}
    assert found == {n: VERSION if n in releases else VALUE for n in changed}
    # An earlier release is no release of the same library.
    back = {n: k for k, n in _found(_snapshot(after), _snapshot(before))}
    assert set(back.values()) <= {VALUE}


def test_a_dotted_string_states_the_release_of_its_stem() -> None:
    old = {"ZLIB_VERSION": ' "1.2.13"', "ZLIB_VERNUM": " 0x12d0", "Z_BEST": " 9"}
    new = {"ZLIB_VERSION": ' "1.3.1"', "ZLIB_VERNUM": " 0x1310", "Z_BEST": " 8"}
    assert _found(_snapshot(old), _snapshot(new)) == [
        (VERSION, "ZLIB_VERNUM"),
        (VERSION, "ZLIB_VERSION"),
        (VALUE, "Z_BEST"),
    ]


def test_a_macro_that_only_reads_the_release_follows_it() -> None:
    def side(minor: int, factor: int) -> AbiSnapshot:
        return _snapshot(
            {
                "L_VERSION_MAJOR": " 1",
                "L_VERSION_MINOR": f" {minor}",
                "L_VERSION_MICRO": " 0",
                "L_AT_LEAST": f"(m) (L_VERSION_MINOR * {factor} >= (m))",
                "L_LIMIT": f" (4 * {factor})",
            }
        )

    assert _found(side(1, 1), side(2, 1)) == [
        (VERSION, "L_AT_LEAST"),
        (VERSION, "L_VERSION_MINOR"),
    ]
    assert _found(side(1, 1), side(2, 3)) == [
        (EXPANSION, "L_AT_LEAST"),
        (VALUE, "L_LIMIT"),
        (VERSION, "L_VERSION_MINOR"),
    ]


def test_a_declaration_that_takes_the_name_over_is_not_a_removal() -> None:
    old = _snapshot({"SIZE": " 16", "CALL": "(v) (v)"})
    same = _snapshot({}, EnumType("", [EnumMember("SIZE", 16)]))
    same.declarations.functions.append(_function("CALL", 1))
    assert _found(old, same) == [(EXPANSION, "CALL"), (EXPANSION, "SIZE")]
    other = _snapshot({}, EnumType("", [EnumMember("SIZE", 8)]))
    other.declarations.functions.append(_function("CALL", 2))
    assert _found(old, other) == [(REMOVED, "CALL"), (VALUE, "SIZE")]


def test_a_new_macro_over_a_declaration_is_not_an_addition() -> None:
    old, new = _snapshot({}), _snapshot({"api": "(v) other(v)", "FREE": " 1"})
    for side in (old, new):
        side.declarations.functions.append(_function("api", 1))
    assert _found(old, new) == [(ADDED, "FREE"), (EXPANSION, "api")]


def test_the_verdict_follows_what_the_definitions_prove() -> None:
    for old, new, verdict in (
        ({"A": " 1"}, {"A": " 2"}, Verdict.API_BREAK),
        ({"A": "(x) x"}, {"A": "(x) -x"}, Verdict.COMPATIBLE_WITH_RISK),
        ({}, {"A": " 1"}, Verdict.COMPATIBLE),
        (
            {"L_VERSION": ' "1.0.0"'},
            {"L_VERSION": ' "1.0.1"'},
            Verdict.COMPATIBLE,
        ),
        ({"L_VERSION": " 1"}, {"L_VERSION": " 2"}, Verdict.API_BREAK),
        ({"A": " 4"}, {"A": " (2 + 2)"}, Verdict.NO_CHANGE),
    ):
        assert compare(_snapshot(old), _snapshot(new)).verdict is verdict, (old, new)


def test_an_inventory_without_every_name_proves_no_addition() -> None:
    """Older snapshots hold plain integers only."""
    old, new = _snapshot({}), _snapshot({"A": " 1", "B": "(x) x"})
    assert old.public_macro_constants is not None
    old.public_macro_constants.pop(NAMES_KEY)
    assert not _found(old, new) and not _found(new, old)[1:]
    assert _found(new, old) == [(REMOVED, "A")]


def _surface(macros: dict[str, str]) -> SourceAbiSurface:
    text = "\n".join(f"#define {name}{tail}" for name, tail in macros.items())
    entities, _ = macros_from_preprocessor(f'# 1 "/w/api.h"\n{text}\n', ["/w/api.h"])
    return SourceAbiSurface(library="l", reachable_macros=entities)


@pytest.mark.parametrize(("before", "after", "use"), _EDITS)
def test_the_source_replay_reads_an_edit_as_the_header_does(
    before: str | None, after: str | None, use: str
) -> None:
    common = {"BASE": " 3", "TWICE": "(v) ((v) * 2)"}
    old, new = (
        {**common, **({} if tail is None else {"N": tail})} for tail in (before, after)
    )
    header = _found(_snapshot(old), _snapshot(new))
    replay = diff_source_abi(_surface(old), _surface(new))
    assert [(c.kind, c.symbol) for c in replay] == [
        f for f in header if f[0] is not ADDED
    ]


@pytest.mark.parametrize("kind", [REMOVED, VALUE, EXPANSION])
def test_one_finding_for_a_macro_that_became_a_declaration(kind: ChangeKind) -> None:
    """The header tier knows the value and the arguments; the replay does not."""
    (replay,) = diff_source_abi(
        _surface({"N": " 1", "M": " 1"}), _surface({"M": " 1"}), ({}, {"N": ()})
    )
    assert replay.kind is EXPANSION
    replay.evidence_category = SOURCE_REPLAY_EVIDENCE
    header = Change(kind=kind, symbol="N", description="header")
    assert drop_replay_twins([header, replay]) == [header]


def test_the_entry_is_json_text() -> None:
    entry = encode(' "a\\"b" /**/ + 1')
    assert json.loads(json.dumps({"A": entry}))["A"] == entry


#: A replacement in the primary tokens, and the same one in the other tokens
#: C++ has for them ([lex.digraph]).
_SPELLED_TWICE = (
    ("(x) #x", "(x) %:x"),
    ("(a, b) a##b", "(a, b) a%:%:b"),
    ("(v) v[0]", "(v) v<:0:>"),
    (" {1, 2}", " <%1, 2%>"),
    ("(a, b) (a && !b || ~a)", "(a, b) (a and not b or compl a)"),
    ("(a, b) (a & b | a ^ b)", "(a, b) (a bitand b bitor a xor b)"),
)


@pytest.mark.parametrize("sides", _SPELLED_TWICE)
def test_an_alternative_token_is_the_token_it_stands_for(sides) -> None:
    written, respelled = (MacroTable({"M": encode(tail)}) for tail in sides)
    assert written.meaning("M") == respelled.meaning("M")
    # The other entries stay different from it, in either spelling.
    for others in _SPELLED_TWICE:
        for tail in others:
            same = MacroTable({"M": encode(tail)}).meaning("M") == written.meaning("M")
            assert same is (others is sides), (sides, tail)


def test_an_alternative_token_keeps_its_spelling_in_a_string() -> None:
    uses = {
        name: MacroTable({"S": encode("(x) #x"), "M": encode(f" S({name})")})
        for name in ("and", "&&", "<:", "[")
    }
    assert {n: t.expansion("M") for n, t in uses.items()} == {
        n: (f'"{n}"',) for n in uses
    }


def test_a_scope_after_an_angle_bracket_is_no_digraph() -> None:
    assert encode(" A<::B>") == "=A < :: B >"
    assert encode(" A<:::B:>") == "=A <: :: B :>"


@pytest.mark.parametrize(
    ("library", "stem", "kind"),
    [
        ("libfoo.so.3", "FOO", VERSION),
        ("/usr/lib/libfoo-2.4.so", "FOO", VERSION),
        ("foo.dll", "LIBFOO", VERSION),
        ("libfoo_bar.dylib", "FOO_BAR", VERSION),
        ("libfoo.so.3", "TLS", VALUE),
        ("libfoo.so.3", "FOO_CONFIG", VALUE),
        ("", "", VALUE),
    ],
)
def test_two_numbers_state_the_release_of_the_library_they_name(
    library: str, stem: str, kind: ChangeKind
) -> None:
    def side(minor: int) -> AbiSnapshot:
        macros = {f"{stem}_VERSION_MAJOR": " 1", f"{stem}_VERSION_MINOR": f" {minor}"}
        snapshot = _snapshot(macros)
        snapshot.library = library
        return snapshot

    assert _found(side(1), side(2)) == [(kind, f"{stem}_VERSION_MINOR")]


def _with_system(own: dict[str, str], system: dict[str, str]) -> AbiSnapshot:
    snapshot = _snapshot(own)
    assert snapshot.public_macro_constants is not None
    snapshot.public_macro_constants.update(
        {f"@system {name}": encode(text) for name, text in system.items()}
    )
    snapshot.from_headers = True
    return snapshot


def test_a_system_header_that_differs_is_no_edit_of_the_library() -> None:
    """The two sides were read on two systems: only what the library's own text
    changed is a finding, and the rest is named as not compared."""
    own = {"CAP": " SYS_MAX", "TWICE": " (SYS_MAX * 2)", "OTHER": " 3"}
    old = _with_system(own, {"SYS_MAX": " __MAX", "__MAX": " 100"})
    new = _with_system(
        {**own, "TWICE": " (SYS_MAX * 3)"}, {"SYS_MAX": " __MAX", "__MAX": " 200"}
    )
    assert _found(old, new) == [(VALUE, "TWICE")]
    (note,) = macro_value_findings(old, new)
    assert "'CAP'" in note.reason and "'OTHER'" not in note.reason


def test_inventories_too_large_to_record_are_compared_only_when_equal() -> None:
    old, new = _snapshot({"CAP": " 1"}), _snapshot({"CAP": " 2"})
    for snapshot, digest in ((old, "a"), (new, "a")):
        assert snapshot.public_macro_constants is not None
        snapshot.public_macro_constants["@unrecorded"] = digest
    assert _found(old, new) == [(VALUE, "CAP")]
    assert new.public_macro_constants is not None
    new.public_macro_constants["@unrecorded"] = "b"
    assert not _found(old, new)
    old.from_headers = new.from_headers = True
    (note,) = macro_value_findings(old, new)
    assert "too large to record" in note.reason
