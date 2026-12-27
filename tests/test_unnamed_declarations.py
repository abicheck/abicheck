# SPDX-License-Identifier: Apache-2.0
"""What an edit of an unnamed record, enum or tag does to existing consumers.

Each row states what the language rules say, for one library holding every row,
and every evidence source has to agree with it.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.service import CompareRequest, InputSpec, run_compare_request

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (
            sys.platform == "linux"
            and all(map(shutil.which, ("gcc", "g++", "castxml", "clang")))
        ),
        reason="needs Linux, gcc, clang and castxml",
    ),
]

SAME, SOURCE, BREAK = "same", "source", "break"
S = "struct S@ {{ int n; {} int z; }}; int f@(struct S@ *);"


def _in_record(before: str, after: str, effect: str, langs: str = "c c++"):
    return S.format(before), S.format(after), effect, langs


#: ``@`` is the row's number. ``source``: old source may stop compiling, and an
#: old binary keeps working.
ROWS = {
    # A typedef of an unnamed type is that type's name; a tag is another one.
    "tag_added": (
        "typedef struct { int a; int b; } T@; int f@(T@ *);",
        "typedef struct T@ { int a; int b; } T@; int f@(T@ *);",
        SAME, "c c++",
    ),
    "tag_added_by_value": (
        "typedef struct { int a; int b; } T@; T@ f@(T@);",
        "typedef struct T@ { int a; int b; } T@; T@ f@(T@);",
        SAME, "c c++",
    ),
    "tag_removed": (
        "typedef union T@ { int a; float b; } T@; int f@(T@ *);",
        "typedef union { int a; float b; } T@; int f@(T@ *);",
        SOURCE, "c c++",  # ``union T@ v;`` no longer compiles: see TAG_ROWS
    ),
    "struct_tag_removed": (
        "typedef struct T@ { int a; int b; } T@; T@ f@(T@);",
        "typedef struct { int a; int b; } T@; T@ f@(T@);",
        SOURCE, "c c++",
    ),
    "enum_tag_removed": (
        "typedef enum T@ { P@, Q@ } T@; int f@(T@ *);",
        "typedef enum\n{ P@, Q@ }\nT@; int f@(T@ *);",
        SOURCE, "c c++",
    ),
    "tag_removed_behind_another_name": (
        "typedef struct A@ { int a; int b; } T@; int f@(T@ *);",
        "typedef struct { int a; int b; } T@; int f@(T@ *);",
        SOURCE, "c",
    ),
    "tag_removed_and_reordered": (
        "typedef struct T@ { int a; int b; } T@; int f@(T@ *);",
        "typedef struct { int b; int a; } T@; int f@(T@ *);",
        BREAK, "c c++",
    ),
    # A tag nothing defines: a client may still have declared it.
    "opaque_tag_renamed": (
        "typedef struct A@ T@; int f@(T@ *);",
        "typedef struct B@ T@; int f@(T@ *);",
        SOURCE, "c",
    ),
    "opaque_handle_tag_renamed": (
        "typedef struct A@ *T@; int f@(T@);",
        "typedef struct B@ *T@; int f@(T@);",
        SOURCE, "c",
    ),
    "opaque_alias_moved_to_another_type": (
        "typedef struct A@ T@; struct S@ { struct A@ *a; struct B@ *b; T@ *t; };"
        " int f@(struct S@ *);",
        "typedef struct B@ T@; struct S@ { struct A@ *a; struct B@ *b; T@ *t; };"
        " int f@(struct S@ *);",
        BREAK, "c",
    ),
    "opaque_handle_moved_to_another_type": (
        "typedef struct A@ *T@; struct S@ { struct A@ *a; struct B@ *b; T@ t; };"
        " int f@(struct S@ *);",
        "typedef struct B@ *T@; struct S@ { struct A@ *a; struct B@ *b; T@ t; };"
        " int f@(struct S@ *);",
        BREAK, "c",
    ),
    "handle_tag_renamed_and_reordered": (
        "typedef struct A@ { int a; int b; } *T@; int f@(T@);",
        "typedef struct B@ { int b; int a; } *T@; int f@(T@);",
        BREAK, "c",
    ),
    "tag_added_and_reordered": (
        "typedef struct { int a; int b; } T@; int f@(T@ *);",
        "typedef struct T@ { int b; int a; } T@; int f@(T@ *);",
        BREAK, "c c++",
    ),
    "tag_renamed": (
        "typedef struct A@ { int a; int b; } T@; int f@(T@ *);",
        "typedef struct B@ { int a; int b; } T@; int f@(T@ *);",
        SOURCE, "c",
    ),
    "tag_renamed_and_reordered": (
        "typedef struct A@ { int a; int b; } T@; int f@(T@ *);",
        "typedef struct B@ { int b; int a; } T@; int f@(T@ *);",
        BREAK, "c",
    ),
    "tag_renamed_and_grown": (
        "typedef struct A@ { int a; } T@; int f@(T@ *);",
        "typedef struct B@ { int a; int b; } T@; int f@(T@ *);",
        BREAK, "c",
    ),
    "enum_tag_added": (
        "typedef enum { P@, Q@ } T@; int f@(T@ *);",
        "typedef enum T@ { P@, Q@ } T@; int f@(T@ *);",
        SAME, "c c++",
    ),
    "enum_tag_added_and_renumbered": (
        "typedef enum { P@, Q@ } T@; int f@(T@ *);",
        "typedef enum T@ { P@ = 1, Q@ } T@; int f@(T@ *);",
        BREAK, "c c++",
    ),
    # A typedef that reaches an unnamed type is the only thing that names it.
    # C only: a C++ function that takes one has internal linkage.
    "pointer_alias_unchanged": (
        "typedef struct { int a; int b; } *T@; int f@(T@);",
        "typedef struct { int a; int b; } *T@; int f@(T@);",
        SAME, "c",
    ),
    "pointer_alias_reordered": (
        "typedef struct { int a; int b; } *T@; int f@(T@);",
        "typedef struct { int b; int a; } *T@; int f@(T@);",
        BREAK, "c",
    ),
    "pointer_alias_member_renamed": (
        "typedef struct { int a; int b; } *T@; int f@(T@);",
        "typedef struct { int a; int c; } *T@; int f@(T@);",
        SOURCE, "c",
    ),
    "pointer_alias_member_respelled": (
        "typedef int I@; typedef struct { int a; int b; } *T@; int f@(T@);",
        "typedef int I@; typedef struct { int a; I@ b; } *T@; int f@(T@);",
        SAME, "c",
    ),
    "enum_pointer_alias_unchanged": (
        "typedef enum { P@, Q@ } *T@; int f@(T@);",
        "typedef enum { P@, Q@ } *T@; int f@(T@);",
        SAME, "c",
    ),
    "variable_unchanged": (
        "extern struct { int a; int b; } v@; int f@(int);",
        "extern struct { int a; int b; } v@; int f@(int);",
        SAME, "c",
    ),
    "variable_reordered": (
        "extern struct { int a; int b; } v@; int f@(int);",
        "extern struct { int b; int a; } v@; int f@(int);",
        BREAK, "c",
    ),
    # An inline member record that is given a name.
    "member_named": _in_record(
        "struct { int a; int b; } m;", "struct M@ { int a; int b; } m;", SAME
    ),
    "member_named_behind_pointer": _in_record(
        "struct { int a; int b; } *m;", "struct M@ { int a; int b; } *m;", SAME
    ),
    "member_named_and_reordered": _in_record(
        "struct { int a; int b; } m;", "struct M@ { int b; int a; } m;", BREAK
    ),
    "member_named_and_packed": _in_record(
        "struct { char a; int b; } m; int y[3];",
        "struct M@ { char a; int b; } __attribute__((packed)) m; int y[3];", BREAK
    ),
    # The members of an unnamed record, whatever stands around it.
    "anonymous_union_holds_struct": _in_record(
        "union { struct { int a; int b; } m; int k; };",
        "union { struct { int b; int a; } m; int k; };", BREAK
    ),
    "anonymous_union_struct_grows_in_slack": _in_record(
        "union { struct { int a; int b; } m; struct { int c; } k; };",
        "union { struct { int a; int b; } m; struct { int c; int d; } k; };", BREAK
    ),
    "array_element": _in_record(
        "struct { int a; float b; } m[4];", "struct { float b; int a; } m[4];", BREAK
    ),
    "matrix_element": _in_record(
        "struct { int a; int b; } m[4][2];", "struct { int b; int a; } m[4][2];", BREAK
    ),
    "pointee": _in_record(
        "struct { int a; int b; } *m;", "struct { int b; int a; } *m;", BREAK
    ),
    "pointee_of_a_nested_member": _in_record(
        "struct { struct { int a; int b; } *p; } m;",
        "struct { struct { int b; int a; } *p; } m;", BREAK
    ),
    "member_becomes_a_pointer": _in_record(
        "struct { void *a; } m;", "struct { void *a; } *m;", BREAK
    ),
    # No member list of the record is kept where only a callback or a pointer
    # to an empty record leads to it: the slot's own type tells.
    "callback_result_reordered": (
        "struct S@ { struct { int a; int b; } *(*get)(int); }; int f@(struct S@ *);",
        "struct S@ { struct { int b; int a; } *(*get)(int); }; int f@(struct S@ *);",
        BREAK, "c",
    ),
    "empty_record_filled": _in_record("struct { } *m;", "struct { int a; } *m;", BREAK, "c"),
    # Another word for the type of a member, and the same words for another type.
    **{
        f"{where}_{edit}": (
            f"typedef int I@; {S.format(text.format('int'))}",
            f"typedef {now} I@; {S.format(text.format('I@'))}",
            effect, "c c++",
        )
        for where, text in {
            "anonymous_struct": "struct {{ int a; {} b; }};",
            "anonymous_union": "union {{ struct {{ int a; {} b; }} m; int k; }};",
            "named_union": "union {{ struct {{ int a; {} b; }} m; int k; }} u;",
            "named_struct": "struct {{ int a; {} b; }} m;",
            "nested_struct": "struct {{ struct {{ int a; {} b; }} n; }} m;",
            "array": "struct {{ int a; {} b; }} m[3];",
            "pointer": "struct {{ int a; {} b; }} *m;",
        }.items()
        for edit, now, effect in (("respelled", "int", SAME), ("retyped", "float", BREAK))
    },
    # What moves the members without another declaration of any of them.
    "padding_widened": _in_record(
        "struct { int a : 3; int : 5; int b : 4; } m;",
        "struct { int a : 3; int : 6; int b : 4; } m;", BREAK
    ),
    "inline_record_packed": _in_record(
        "struct { char a; int b; } m; int y[3];",
        "struct { char a; int b; } __attribute__((packed)) m; int y[3];", BREAK
    ),
    "packed_member_named": _in_record(
        "struct { char a; int b; } __attribute__((packed)) m; int y[3];",
        "struct M@ { char a; int b; } m; int y[3];", BREAK
    ),
    "variant_added": _in_record(
        "union { struct { int a; int b; } m; } u;",
        "union { struct { int a; int b; } m; int k; } u;", SAME
    ),
    # A new name for the same bytes.
    "union_member_renamed": (
        "union U@ { int a; float b; }; int f@(union U@ *);",
        "union U@ { int c; float b; }; int f@(union U@ *);",
        SOURCE, "c c++",
    ),
    "union_member_removed": (
        "union U@ { int a; float b; }; int f@(union U@ *);",
        "union U@ { float b; }; int f@(union U@ *);",
        BREAK, "c c++",
    ),
    "union_member_renamed_and_retyped": (
        "union U@ { int a; float b; }; int f@(union U@ *);",
        "union U@ { short c; float b; }; int f@(union U@ *);",
        BREAK, "c c++",
    ),
    "inline_member_renamed": _in_record(
        "struct { int a; int b; } m;", "struct { int a; int c; } m;", SOURCE
    ),
    # Constants of enums without a name.
    "member_enum_renumbered": _in_record(
        "enum { P@, Q@ } k;", "enum { P@, R@, Q@ } k;", BREAK
    ),
    "member_enum_appended": _in_record(
        "enum { P@, Q@ } k;", "enum { P@, Q@, R@ } k;", SAME
    ),
    "bit_field_enum_renumbered": _in_record(
        "enum { P@, Q@ } k : 4;", "enum { P@, R@, Q@ } k : 4;", BREAK, "c"
    ),
    "nested_member_enum_renumbered": _in_record(
        "struct { enum { P@, Q@ } k; } m;", "struct { enum { P@, R@, Q@ } k; } m;",
        BREAK,
    ),
}  # fmt: skip

#: A constant that no object has leaves nothing in debug information.
CONSTANT_ROWS = {
    "constant_enum_named": (
        "enum { P@, Q@ = 4 }; int f@(int);",
        "enum E@ { P@, Q@ = 4 }; int f@(int);", SAME, "c c++",
    ),
    "constant_enum_given_an_alias": (
        "enum { P@, Q@ = 4 }; int f@(int);",
        "typedef enum { P@, Q@ = 4 } E@; int f@(int);", SAME, "c c++",
    ),
    "constant_enum_named_and_renumbered": (
        "enum { P@, Q@ = 4 }; int f@(int);",
        "enum E@ { P@, Q@ = 5 }; int f@(int);", BREAK, "c c++",
    ),
    "constant_enum_loses_its_name": (
        "enum E@ { P@, Q@ = 4 }; int f@(int);",
        "enum { P@, Q@ = 5 }; int f@(int);", BREAK, "c c++",
    ),
    "constant_becomes_a_macro": (
        "enum { P@ = 4 }; int f@(int);", "#define P@ 4\nint f@(int);", SAME, "c c++",
    ),
    "constant_becomes_another_macro": (
        "enum { P@ = 4 }; int f@(int);", "#define P@ 5\nint f@(int);", BREAK, "c c++",
    ),
    "constant_removed": (
        "enum { P@, Q@ }; int f@(int);",
        "enum E@ { P@ }; int f@(int);", SOURCE, "c c++",
    ),
    "constant_scoped": (
        "enum { P@ = 4 }; int f@(int);",
        "enum class E@ { P@ = 4 }; int f@(int);", SOURCE, "c++",
    ),
}  # fmt: skip


def _library(
    folder: Path, texts: list[str], lang: str, headers: bool, region: bool = False
) -> InputSpec:
    folder.mkdir()
    header = folder / "api.h"
    declared_text = "\n".join(t.replace("@", str(i)) for i, t in enumerate(texts))
    if region:
        declared_text = (
            f"#pragma GCC visibility push(default)\n{declared_text}\n"
            "#pragma GCC visibility pop"
        )
    header.write_text(declared_text + "\n")
    source = folder / ("api.c" if lang == "c" else "api.cpp")
    # Defines every ``f`` from its own declaration, whatever it takes.
    bodies = []
    for i, text in enumerate(texts):
        declared = re.search(r"(\S+ f@\(.*\));$", text.splitlines()[-1])
        assert declared, text
        result, _, taken = declared[1].partition(" ")
        end = "return a;" if result == "T@" else "return 0;"
        bodies.append(f"{result} {taken[:-1]} a) {{ {end} }}".replace("@", str(i)))
        if text.startswith("extern"):
            bodies.append(f"__typeof__(v{i}) v{i};")
    source.write_text('#include "api.h"\n' + "\n".join(bodies) + "\n")
    library = folder / "libapi.so"
    compiler = "gcc" if lang == "c" else "g++"
    subprocess.run(
        [compiler, "-g", "-w", "-shared", "-fPIC", str(source), "-o", str(library)],
        check=True,
    )
    if headers:
        subprocess.run(["strip", "--strip-unneeded", str(library)], check=True)
    return InputSpec(path=library, headers=(header,) if headers else ())


def _effects(
    folder: Path,
    rows: dict[str, tuple[str, str, str, str]],
    lang: str,
    lane: str,
    region: bool = False,
) -> dict[str, str]:
    """Each row's strongest reported effect."""
    names = [name for name, row in rows.items() if lang in row[3].split()]
    headers = lane != "debug"
    old, new = (
        _library(folder / side, [rows[n][at] for n in names], lang, headers, region)
        for at, side in enumerate(("old", "new"))
    )
    request = CompareRequest(old, new, lang=lang, frontend=lane if headers else "auto")
    result = run_compare_request(request).diff
    order = (SAME, SOURCE, BREAK)
    level = {"SOURCE_BREAK": SOURCE, "API_BREAK": SOURCE, "BREAKING": BREAK}
    found = dict.fromkeys(names, SAME)
    for change in result.changes:
        decision = change.compatibility_decision
        effect = level.get(decision.value, SAME) if decision else SAME
        for at in {int(n) for n in re.findall(r"[A-Za-z](\d+)\b", change.symbol)}:
            found[names[at]] = max(found[names[at]], effect, key=order.index)
    return found


@pytest.mark.parametrize("lang", ["c", "c++"])
@pytest.mark.parametrize("lane", ["castxml", "clang", "debug"])
def test_the_edit_decides_and_not_how_the_type_is_spelled(tmp_path, lang, lane):
    expected = {n: row[2] for n, row in ROWS.items() if lang in row[3].split()}
    if (lang, lane) == ("c", "castxml"):
        # CastXML omits the members of a record named inside another one when
        # only a pointer reaches it, so nothing shows that it is the same.
        expected["member_named_behind_pointer"] = BREAK
    if lane == "debug":
        # Without headers a source-only effect is a risk, not a break.
        expected = {n: BREAK if e == BREAK else SAME for n, e in expected.items()}
    assert _effects(tmp_path, ROWS, lang, lane) == expected


@pytest.mark.parametrize("lang", ["c", "c++"])
def test_a_visibility_region_moves_no_member(tmp_path, lang):
    """Clang prints the region on every class in it."""
    expected = {n: row[2] for n, row in ROWS.items() if lang in row[3].split()}
    assert _effects(tmp_path, ROWS, lang, "clang", region=True) == expected


@pytest.mark.parametrize("lang", ["c", "c++"])
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize(
    ("row", "word"),
    [
        ("tag_removed", "union"),
        ("struct_tag_removed", "struct"),
        ("enum_tag_removed", "enum"),
        ("tag_added", "struct"),
        ("enum_tag_added", "enum"),
    ],
)
def test_the_compilers_say_who_loses_a_tag(tmp_path, lang, compiler, row, word):
    """The rows' expectation, from a client that says ``struct T``."""
    accepted = []
    for text in ROWS[row][:2]:
        client = tmp_path / "client.c"
        client.write_text(
            text.replace("@", "0")
            + f"\nint g(void) {{ {word} T0 v; return sizeof v; }}\n"
        )
        run = subprocess.run(
            [compiler, "-x", lang, "-w", "-fsyntax-only", str(client)],
            capture_output=True,
        )
        accepted.append(run.returncode == 0)
    assert accepted == ([True, False] if "removed" in row else [False, True])


@pytest.mark.parametrize("lang", ["c", "c++"])
@pytest.mark.parametrize("lane", ["castxml", "clang"])
def test_a_constant_keeps_its_value_under_another_declaration(tmp_path, lang, lane):
    expected = {n: row[2] for n, row in CONSTANT_ROWS.items() if lang in row[3].split()}
    assert _effects(tmp_path, CONSTANT_ROWS, lang, lane) == expected


def test_internal_and_private_enums_are_no_contract(tmp_path):
    """Debug information shows them; no consumer can name their constants."""
    text = (
        "class K { enum { P, Q } hidden; public: K(); int f(); };"
        " int f0(K *);"
    )  # fmt: skip
    old, new = (
        _library(
            tmp_path / side,
            [edited.replace("int f0", "int f@")],
            "c++",
            False,
        )
        for side, edited in (("old", text), ("new", text.replace("P, Q", "P, R, Q")))
    )
    changes = run_compare_request(CompareRequest(old, new)).diff.changes
    assert [c for c in changes if "enumerator" in c.symbol] == []


@pytest.mark.known_gap_canary
def test_clang_does_not_state_a_pack_pragma(tmp_path):
    """Its AST prints that there is one, and not the value."""
    text = S.format("struct { char a; int b; } m; int y[3];")
    packed = text.replace(
        "struct { char a; int b; } m;",
        "\n#pragma pack(push, 1)\nstruct { char a; int b; } m;\n#pragma pack(pop)\n",
    )
    old, new = (
        _library(tmp_path / side, [edited], "c", True)
        for side, edited in (("old", text), ("new", packed))
    )
    found = {
        lane: {
            change.kind.value
            for change in run_compare_request(
                CompareRequest(old, new, lang="c", frontend=lane)
            ).diff.changes
        }
        for lane in ("castxml", "clang")
    }
    assert "type_field_type_changed" in found["castxml"]
    assert found["clang"] <= {"declaration_coordinates_shifted"}
