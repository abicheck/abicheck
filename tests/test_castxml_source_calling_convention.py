"""CastXML-extracted functions keep calling conventions CastXML drops.

Regression for the GCC/Clang catalog audit (case64): CastXML 0.7 omits GNU
x86-64 ``ms_abi``/``sysv_abi`` from a function's ``attributes`` and GCC emits
no ``DW_AT_calling_convention``, so a header comparison of GCC artifacts read
``NO_CHANGE`` for a real calling-convention switch.

The invariant is exercised over every convention spelling and placement
(leading GNU attribute, trailing GNU attribute, C++11 ``[[gnu::...]]``,
MSVC keyword) and against the negative controls the extraction must not
confuse with the function's own convention: a callback *parameter* carrying
the attribute, a comment, and the neighbouring declaration.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract.headers.castxml.calling_convention import (
    calling_conventions_in,
    source_calling_conventions,
)
from abicheck.extract.headers.castxml.preprocessed_text import (
    PreprocessedText,
    attach_preprocessed_text,
    declaration_windows,
    file_key,
    parse_preprocessed,
    preprocess_command,
    read_preprocessed_text,
    target_default_convention,
)
from abicheck.model.cc_attributes import CC_ATTRIBUTE_BASES


def _ctx(
    path: Path,
    table: PreprocessedText | None = None,
    *,
    target_triple: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id_map={"f1": Element("File", {"id": "f1", "name": str(path)})},
        source_lines_cache={},
        preprocessed=table,
        target_triple=target_triple,
    )


def _el(line: int) -> Element:
    return Element("Function", {"file": "f1", "line": str(line)})


_GNU_CC = sorted(b for b in CC_ATTRIBUTE_BASES if b != "regparm")


@pytest.mark.parametrize("cc", _GNU_CC)
@pytest.mark.parametrize(
    "template",
    [
        "__attribute__(({cc}))\nint target(int a, int b);\n",
        "int target(int a, int b) __attribute__(({cc}));\n",
        "__attribute__((__{cc}__)) int target(int a,\n    int b);\n",
        "[[gnu::{cc}]] int target(int a, int b);\n",
    ],
)
def test_function_convention_is_recovered(
    tmp_path: Path, cc: str, template: str
) -> None:
    hdr = tmp_path / "h.h"
    text = "int before(int);\n" + template.format(cc=cc)
    hdr.write_text(text)
    line = next(i for i, ln in enumerate(text.splitlines(), 1) if "target" in ln)
    assert source_calling_conventions(_ctx(hdr), _el(line), "target") == {cc}


@pytest.mark.parametrize(
    "kw", ["cdecl", "stdcall", "fastcall", "vectorcall", "thiscall"]
)
def test_msvc_keyword_is_recovered(tmp_path: Path, kw: str) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text(f"int __{kw} target(int a);\n")
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == {kw}


@pytest.mark.parametrize(
    "text",
    [
        # The attribute belongs to the callback parameter's type.
        "void target(void (__attribute__((ms_abi)) *cb)(int), int x);\n",
        # Only mentioned in a comment.
        "/* __attribute__((ms_abi)) */ int target(int x);\n",
        "int target(int x); // __attribute__((sysv_abi))\n",
        # The previous declaration's attribute.
        "__attribute__((ms_abi)) int other(int);\nint target(int x);\n",
        # No convention at all.
        "int target(int x);\n",
    ],
)
def test_no_false_convention(tmp_path: Path, text: str) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text(text)
    line = next(i for i, ln in enumerate(text.splitlines(), 1) if "target" in ln)
    assert source_calling_conventions(_ctx(hdr), _el(line), "target") == set()


def test_unreadable_or_unlocated_declaration_yields_nothing(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path / "missing.h")
    assert source_calling_conventions(ctx, _el(1), "target") == set()
    assert source_calling_conventions(ctx, Element("Function", {}), "target") == set()


def test_regparm_keeps_its_argument() -> None:
    assert calling_conventions_in("__attribute__((regparm(3))) int f(int);") == {
        "regparm(3)"
    }


@pytest.mark.parametrize("cc", ["ms_abi", "sysv_abi"])
@pytest.mark.parametrize(
    "decoy",
    [
        # A string literal spelling the name and an open paren (Codex
        # security review, PR #1519): a first-match search stopped there.
        'static const char *k = "target(";',
        "static const char k = '(';  static const char *n = \"target (x)\";",
        # A comment that opens a paren after the name.
        "/* target( */",
        # An expression calling a same-named macro-like token first.
        "enum { E = sizeof(int) }; int target_count(int);",
        # Another, attribute-free declaration of the name earlier on the line.
        "int target(int);",
    ],
)
def test_earlier_decoy_on_the_line_cannot_shadow_the_declaration(
    tmp_path: Path, cc: str, decoy: str
) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text(f"{decoy} int target(int a) __attribute__(({cc}));\n")
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == {cc}


def test_attribute_inside_a_string_is_not_a_convention(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text(
        'int target(const char *s); const char *d = "__attribute__((ms_abi))";\n'
    )
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == set()


def test_neighbouring_declaration_attribute_is_not_borrowed(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text("int target(int); int other(int) __attribute__((ms_abi));\n")
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == set()


@pytest.mark.parametrize(
    "text",
    [
        # Name never followed by a parameter list on the reported line.
        "int target;\n",
        # Unterminated parameter list: nothing past it can be attributed.
        "int target(int a,\n",
    ],
)
def test_malformed_or_non_function_line_yields_nothing(
    tmp_path: Path, text: str
) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text(text)
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == set()


def test_location_edge_cases_yield_nothing(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text("int target(int) __attribute__((ms_abi));\n")
    ctx = _ctx(hdr)
    # Line past the end of the file, line 0, a non-numeric line, no name.
    for line in ("9", "0", "x"):
        el = Element("Function", {"file": "f1", "line": line})
        assert source_calling_conventions(ctx, el, "target") == set()
    assert source_calling_conventions(ctx, _el(1), "") == set()
    # Unknown file id, and a File element without a name.
    assert (
        source_calling_conventions(
            ctx, Element("Function", {"file": "f9", "line": "1"}), "target"
        )
        == set()
    )
    ctx.id_map["f2"] = Element("File", {"id": "f2"})
    assert (
        source_calling_conventions(
            ctx, Element("Function", {"file": "f2", "line": "1"}), "target"
        )
        == set()
    )
    # A non-UTF-8 file is unreadable, not a crash.
    bad = tmp_path / "bad.h"
    bad.write_bytes(b"\xff\xfe int target(int);\n")
    assert source_calling_conventions(_ctx(bad), _el(1), "target") == set()


def test_cached_lines_are_reused(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text("int target(int) __attribute__((ms_abi));\n")
    ctx = _ctx(hdr)
    assert source_calling_conventions(ctx, _el(1), "target") == {"ms_abi"}
    hdr.unlink()  # a second lookup must not re-read the file
    assert source_calling_conventions(ctx, _el(1), "target") == {"ms_abi"}


def test_castxml_reported_convention_is_not_second_guessed(tmp_path: Path) -> None:
    from abicheck.extract.headers.castxml.functions import (
        _contract_attributes_with_source_cc,
    )

    hdr = tmp_path / "h.h"
    hdr.write_text("int __stdcall target(int) __attribute__((ms_abi));\n")
    table = PreprocessedText({str(hdr): {1: hdr.read_text().strip()}}, "sysv_abi")
    ctx = _ctx(hdr, table, target_triple="x86_64-pc-linux-gnu")
    # CastXML reported __stdcall__: kept as is, the source is not read.
    el = Element("Function", {"file": "f1", "line": "1", "attributes": "__stdcall__"})
    reported = _contract_attributes_with_source_cc(ctx, el, "target")
    assert "ms_abi" not in reported and any("stdcall" in a for a in reported)
    # CastXML reported nothing: the declaration's own convention is added.
    el = Element("Function", {"file": "f1", "line": "1", "attributes": ""})
    assert "ms_abi" in _contract_attributes_with_source_cc(ctx, el, "target")
    # Nothing in the source either: attributes unchanged.
    plain = tmp_path / "p.h"
    plain.write_text("int target(int);\n")
    assert _contract_attributes_with_source_cc(_ctx(plain), el, "target") == []


# --- macros: the preprocessed text at the declaration decides ------------
# (2026-10-08 re-audit introduced a final ``-dM`` table; the 2026-10-11
# re-audit showed it wrong for ``#undef``/later redefinition and blind to
# function-like macros, so the declaration's own preprocessed line is read.)

_PP = """# 1 "/inc/api.h"
# 1 "<built-in>" 1
#define __x86_64__ 1
#define unix 1
# 1 "<command line>" 1
# 1 "<built-in>" 2
# 1 "/inc/api.h" 2
#define CALL __attribute__((ms_abi))

__attribute__((ms_abi)) int target(int a,

    int b);
#undef CALL
# 20 "/inc/api.h"
int other(void);
# 1 "/inc/plain.h" 1
int plain(void);
"""


def _has_cc(text: str) -> bool:
    return bool(calling_conventions_in(text))


def test_parse_preprocessed_maps_lines_back_to_source() -> None:
    files, defined = parse_preprocessed(_PP)
    assert files[file_key("/inc/api.h")] == {
        1: "#define CALL __attribute__((ms_abi))",
        3: "__attribute__((ms_abi)) int target(int a,",
        5: "    int b);",
        6: "#undef CALL",
        20: "int other(void);",
    }
    assert files[file_key("/inc/plain.h")] == {1: "int plain(void);"}
    assert not any(k.startswith("<") for k in files)  # pseudo files dropped
    assert {"__x86_64__", "CALL"} <= defined
    assert target_default_convention(defined) == "sysv_abi"
    assert target_default_convention(defined | {"_WIN32"}) == "ms_abi"
    assert target_default_convention(set()) == ""


def test_line_marker_escapes_and_line_directive_spelling() -> None:
    files, _ = parse_preprocessed('#line 7 "C:\\\\x\\"y.h"\nint f(void);\n')
    assert files == {'C:\\x"y.h': {7: "int f(void);"}}


def _root(*decls: tuple[str, int]) -> Element:
    root = Element("CastXML")
    root.append(Element("File", {"id": "f1", "name": "/inc/api.h"}))
    root.append(Element("File", {"id": "f2", "name": "/inc/plain.h"}))
    for fid, line in decls:
        root.append(Element("Function", {"file": fid, "line": str(line)}))
    return root


def test_only_convention_bearing_files_keep_declaration_windows() -> None:
    files, _ = parse_preprocessed(_PP)
    kept = declaration_windows(_root(("f1", 3), ("f2", 1)), files, _has_cc)
    assert set(kept) == {file_key("/inc/api.h")}  # plain.h spells no convention
    assert set(kept[file_key("/inc/api.h")]) == {1, 3, 5, 6}  # line 20 out of window
    # No convention-bearing file at all: nothing kept.
    assert (
        declaration_windows(_root(("f2", 1)), {"/p.h": {1: "int f();"}}, _has_cc) == {}
    )


def test_a_convention_only_in_a_directive_does_not_mark_the_file() -> None:
    files = {"/inc/api.h": {1: "#define LATE __attribute__((ms_abi))", 2: "int f();"}}
    assert declaration_windows(_root(("f1", 2)), files, _has_cc) == {}


def test_preprocessed_text_round_trips_through_the_document() -> None:
    root = Element("CastXML")
    assert read_preprocessed_text(root) is None  # no table: not "no lines"
    table = PreprocessedText({file_key("/inc/api.h"): {2: "int f()\x01;"}}, "sysv_abi")
    attach_preprocessed_text(root, table)
    got = read_preprocessed_text(root)
    assert got is not None and got.default_cc == "sysv_abi"
    # XML-unsafe char blanked
    assert got.lines == {file_key("/inc/api.h"): {2: "int f() ;"}}
    assert got.source_lines("/inc/./api.h") == ["", "int f() ;"]
    assert got.source_lines("/inc/other.h") is None
    empty = Element("CastXML")
    attach_preprocessed_text(empty, PreprocessedText({}, ""))
    got = read_preprocessed_text(empty)
    assert got is not None and got.lines == {}


@pytest.mark.parametrize("template_options", [[], ["--castxml-templates=1"]])
def test_preprocess_command_shape(tmp_path: Path, template_options: list[str]) -> None:
    out = tmp_path / "m.txt"
    cmd = ["castxml", "--castxml-output=1", *template_options, "--castxml-cc-gnu", "gcc", "-x", "c",
           "-o", "x.xml", "agg.h"]  # fmt: skip
    assert preprocess_command(cmd, out) == [
        "castxml", "--castxml-cc-gnu", "gcc", "-x", "c", "-o", str(out),
        "-E", "-dD", "agg.h",
    ]  # fmt: skip
    assert preprocess_command(["castxml", "agg.h"], out) is None
    assert (
        preprocess_command(["castxml", "--castxml-output=1", "a.h", "-o"], out) is None
    )


@pytest.mark.parametrize(
    ("pp_lines", "want"),
    [
        # What the preprocessor produced at the declaration decides.
        (["__attribute__((ms_abi)) int target(int a);"], {"ms_abi"}),
        (["int __attribute__((ms_abi)) target(int a);"], {"ms_abi"}),
        (["__attribute__((sysv_abi)) int target(int a);"], set()),  # default
        (["     int target(int a);"], set()),  # CALL expanded to nothing
        (["int target(void (__attribute__((ms_abi)) *cb)(int));"], set()),
        # A directive -dD kept in place is not part of the declaration.
        (["#define CALL __attribute__((ms_abi))", "int target(int a);"], set()),
        (["int target(int a);", "#define CALL __attribute__((ms_abi))"], set()),
    ],
)
def test_preprocessed_lines_are_read_instead_of_the_header(
    tmp_path: Path, pp_lines: list[str], want: set[str]
) -> None:
    hdr = tmp_path / "h.h"
    # The raw header says the opposite: it must not be read.
    hdr.write_text("CALL int target(int a) __attribute__((fastcall));\n" * 3)
    table = PreprocessedText(
        {file_key(str(hdr)): dict(enumerate(pp_lines, 1))}, "sysv_abi"
    )
    line = next(i for i, ln in enumerate(pp_lines, 1) if "target" in ln)
    assert source_calling_conventions(_ctx(hdr, table), _el(line), "target") == want


def test_a_file_without_preprocessed_lines_spells_no_convention(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text("int target(int a) __attribute__((ms_abi));\n")
    ctx = _ctx(hdr, PreprocessedText({}, "sysv_abi"))
    assert source_calling_conventions(ctx, _el(1), "target") == set()
    # Past the recorded lines: nothing, not a crash.
    ctx = _ctx(hdr, PreprocessedText({file_key(str(hdr)): {1: "int target(int);"}}, ""))
    assert source_calling_conventions(ctx, _el(5), "target") == set()


def test_preprocessed_lines_are_cached(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    table = PreprocessedText(
        {file_key(str(hdr)): {1: "int target(int) __attribute__((ms_abi));"}}
    )
    ctx = _ctx(hdr, table)
    assert source_calling_conventions(ctx, _el(1), "target") == {"ms_abi"}
    table.lines.clear()  # a second lookup must use the cache
    assert source_calling_conventions(ctx, _el(1), "target") == {"ms_abi"}


def test_without_a_table_text_is_read_literally(tmp_path: Path) -> None:
    hdr = tmp_path / "h.h"
    hdr.write_text("CALL int target(int a);\n")
    assert source_calling_conventions(_ctx(hdr), _el(1), "target") == set()


def _completed(rc: int) -> SimpleNamespace:
    return SimpleNamespace(returncode=rc, stdout="", stderr="")


_CMD = ["castxml", "--castxml-output=1", "-o", "x.xml", "agg.h"]


def test_resolve_preprocessed_text_end_to_end_and_failures(tmp_path: Path) -> None:
    from abicheck.extract.headers.castxml.preprocessed_text import (
        resolve_preprocessed_text,
    )

    root = _root(("f1", 3))

    def ok(cmd: list[str], **_: object) -> SimpleNamespace:
        Path(cmd[cmd.index("-o") + 1]).write_text(_PP)
        return _completed(0)

    got = resolve_preprocessed_text(_CMD, root, tmp_path, ok, _has_cc)
    assert got is not None and got.default_cc == "sysv_abi"
    assert set(got.lines) == {file_key("/inc/api.h")}
    # Unusable command shape, failing run, missing output, raising runner.
    assert (
        resolve_preprocessed_text(["castxml", "a.h"], root, tmp_path, ok, _has_cc)
        is None
    )
    (tmp_path / "preprocessed.txt").unlink()
    assert (
        resolve_preprocessed_text(
            _CMD, root, tmp_path, lambda c, **k: _completed(1), _has_cc
        )
        is None
    )
    assert (
        resolve_preprocessed_text(
            _CMD, root, tmp_path, lambda c, **k: _completed(0), _has_cc
        )
        is None
    )

    def boom(cmd: list[str], **_: object) -> SimpleNamespace:
        raise OSError("no castxml")

    assert resolve_preprocessed_text(_CMD, root, tmp_path, boom, _has_cc) is None
