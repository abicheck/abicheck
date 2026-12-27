# SPDX-License-Identifier: Apache-2.0
"""What a stripped C comparison says about selectors it cannot compare.

Every note here is informational: it must appear when a protocol fact was
not compared, stay away when nothing was left out, and never move the
verdict, the exit code or the assurance status.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Param, Variable
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.entities import EnumMember, EnumType, RecordType
from abicheck.model.fact import Fact
from abicheck.model.public_macro_values import ALL_NAMES, NAMES_KEY
from abicheck.policy.analysis_assurance._macro_values import macro_value_findings
from abicheck.policy.analysis_assurance._variadic import variadic_findings

_SCOPE = {
    "@format": "2",
    "@producer": "clang",
    "@header": "api.h",
}


def _macros(table: dict[str, str] | None, **kw) -> AbiSnapshot:
    return AbiSnapshot(
        library="l",
        version="1",
        from_headers=kw.pop("from_headers", True),
        elf=kw.pop("elf", ElfMetadata()),
        language_profile=kw.pop("language", "c"),
        public_macro_constants=None if table is None else {**_SCOPE, **table},
    )


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ({"A": "1"}, {"A": "1"}, None),
        ({"A": "1"}, {"A": "2"}, None),  # compared, and reported as a change
        ({"A": "1"}, {}, None),
        ({}, {"A": "?"}, None),  # nothing an old client could have used
        ({"API_H": "?guard"}, {"API_H": "?guard"}, None),
        ({"API_1_H": "?guard"}, {"API_2_H": "?guard"}, None),
        ({"A": "?"}, {"A": "?"}, "'A'"),
        ({"A": "?"}, {"A": "1"}, "'A'"),
        ({"A": "1"}, {"A": "?"}, "'A'"),
        ({"A": "?"}, {}, "'A'"),
        ({"A": "?self"}, {"A": "?self"}, None),  # it names a function, say
        ({"A": "1"}, {"A": "?self"}, "'A'"),
        ({"A": "?self"}, {"A": "1"}, "'A'"),  # the function is hidden now
        ({"A": "?self"}, {}, None),
        ({"A": "1"}, {"A": "1", "@producer": "castxml"}, "frontend"),
        ({"A": "1"}, {"A": "1", "@header": "b.h"}, "public header"),
        ({"A": "1"}, {"A": "1", "@format": "1"}, "layout version"),
        # Only a macro that depends on the differing outside macro is named.
        (
            {"A": "1", "@deps:A": "N", "@env:N": "-", "B": "1"},
            {"A": "2", "@deps:A": "N", "@env:N": "d", "B": "2"},
            "1 macro or declared name(s) of the old header ('A')",
        ),
        # Inventories that do not say which macro depends on what.
        (
            {"A": "1", "@format": "", "@environment": "e"},
            {"A": "1", "@format": "", "@environment": "f"},
            "defined before the headers",
        ),
        (None, {"A": "1"}, "one side"),
        (None, None, "both sides"),
    ],
)
def test_macro_note_names_exactly_what_was_not_compared(
    old: dict[str, str] | None, new: dict[str, str] | None, said: str | None
) -> None:
    findings = macro_value_findings(_macros(old), _macros(new))
    if said is None:
        assert not findings
        return
    (note,) = findings
    assert said in note.reason and not note.lowers_status


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ({}, {}, False),
        ({}, {"A": "1"}, False),
        ({}, {"A": "5"}, False),  # compared, and reported as a change
        ({}, {"A": "?"}, True),
        ({}, {"A": "?guard"}, True),
        ({}, {"A": "?self"}, False),
        ({"A": "?self"}, {"A": "?self"}, False),
        ({"A": "?self"}, {"A": "?"}, True),
        ({"A": "?self"}, {}, False),
        ({"A": "1"}, {"A": "?self"}, False),
        ({"A": "?"}, {"A": "?self"}, True),
    ],
)
def test_macro_note_covers_a_hidden_enumerator(
    old: dict[str, str], new: dict[str, str], said: bool
) -> None:
    sides = _macros(old), _macros(new)
    for side in sides:
        side.declarations.enums.append(EnumType("", [EnumMember("A", 1)]))
    assert bool(macro_value_findings(*sides)) is said


def test_a_full_inventory_leaves_only_unrecorded_definitions() -> None:
    """An inventory of every name compares expressions, calls and absences."""
    full = {NAMES_KEY: ALL_NAMES}
    for old, new, said in (
        ({"A": "=( 1 << 2 )"}, {"A": "=( 1 << 3 )"}, False),
        ({"A": "(x)=x"}, {}, False),
        ({"A": "1"}, {"A": "=B"}, False),
        ({"A": "?"}, {"A": "1"}, True),
        ({"A": "1"}, {"A": "?"}, True),
        ({}, {"A": "?"}, False),
    ):
        found = macro_value_findings(_macros({**full, **old}), _macros({**full, **new}))
        assert bool(found) is said, (old, new)


def _declare(side: AbiSnapshot, what: str, scope: str = "") -> None:
    d = side.declarations
    if what in ("function", "export"):
        d.functions.append(Function(f"{scope}A", f"{scope}A", "int"))
        header = Fact.present(what == "function")
        d.functions[-1].declared_in_headers_fact = header
    elif what == "variable":
        d.variables.append(Variable(f"{scope}A", f"{scope}A", "int"))
        d.variables[-1].declared_in_headers_fact = Fact.present(True)
    elif what == "typedef":
        d.typedefs[f"{scope}A"] = "int"
    elif what == "record":
        d.types.append(RecordType(f"{scope}A", "struct"))
    elif what == "enum":
        d.enums.append(EnumType(f"{scope}A", []))


@pytest.mark.parametrize("what", ["function", "variable", "typedef", "record", "enum"])
@pytest.mark.parametrize("value", ["1", "?", "?guard"])
def test_macro_note_covers_a_hidden_declaration(what: str, value: str) -> None:
    """Every later use of the declared name is replaced by the new macro."""
    old, new = _macros({}), _macros({"A": value})
    for side in (old, new):
        _declare(side, what)
    (note,) = macro_value_findings(old, new)
    assert "'A'" in note.reason and not note.lowers_status
    # The macro names it, was there before, or is gone.
    for before, after in (({}, {"A": "?self"}), ({}, {}), ({"A": "1"}, {"A": "1"})):
        old.public_macro_constants = {**_SCOPE, **before}
        new.public_macro_constants = {**_SCOPE, **after}
        assert not macro_value_findings(old, new)


@pytest.mark.parametrize(("what", "scope"), [("export", ""), ("typedef", "n::")])
def test_macro_note_ignores_a_name_no_c_client_wrote(what: str, scope: str) -> None:
    old = _macros({})
    _declare(old, what, scope)
    assert not macro_value_findings(old, _macros({"A": "1"}))


def test_macro_note_needs_two_header_views() -> None:
    table = {"A": "?"}
    assert not macro_value_findings(None, _macros(table))
    assert not macro_value_findings(_macros(table, from_headers=False), _macros(table))
    cpp = _macros(None, language="cpp")
    assert not macro_value_findings(cpp, cpp)
    # The headers decide what was compared, not the binary format.
    for table in ({"A": "?"}, None):
        side = _macros(table, elf=None)
        assert macro_value_findings(side, side)


@pytest.mark.parametrize(
    ("ellipsis", "fact", "noted"),
    [
        (True, Fact.present(False), True),
        (False, Fact.present(True), True),
        (False, Fact.partial(True), True),
        (False, Fact.partial(False), False),
        (False, Fact.not_collected(), False),
    ],
)
def test_a_va_list_hides_the_same_sequence_as_an_ellipsis(
    ellipsis: bool, fact: Fact[bool], noted: bool
) -> None:
    f = Function(
        "log",
        "log",
        "int",
        params=[Param("ap", "va_list", is_va_list_fact=fact)],
        is_extern_c=True,
        is_variadic=ellipsis,
    )
    f.declared_in_headers_fact = Fact.present(True)
    f.in_public_contract_fact = Fact.present(True)
    f.binary_exported_fact = Fact.present(True)
    side = AbiSnapshot(
        library="l",
        version="1",
        functions=[f],
        elf=ElfMetadata(),
        from_headers=True,
    )
    assert bool(variadic_findings(side, side)) is noted


_MACRO, _VARIADIC = "Public macro values", "C variadic argument protocols"
_GUARDED = "#ifndef API_H\n#define API_H\n{}int px_set(int option);\n#endif\n"
_VA = "#include <stdarg.h>\nint px_set(int option, va_list ap);\n"
_ENUM = _GUARDED.replace("{}", "enum {{ PX_A = 1 }};\n{}")
_DEFAULT = "#ifndef PX_A\n#define PX_A {}\n#endif\n"
_OPAQUE = "struct px; typedef struct qx qx; int px_set(struct px *p, qx *q);\n"
_RESTORED = '#pragma push_macro("PX_A")\n#undef PX_A\n#pragma pop_macro("PX_A")\n'
_VALUE = ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
#: name -> (old headers, new headers, the expected note's prefix or finding)
_CASES: dict[str, tuple[dict[str, str], dict[str, str], str | ChangeKind | None]] = {
    "guard": ({"api.h": _GUARDED.format("")},) * 2 + (None,),
    "integer": ({"api.h": _GUARDED.format("#define PX_A 4\n")},) * 2 + (None,),
    "expression": (
        {"api.h": _GUARDED.format("#define PX_A (1 << 2)\n")},
        {"api.h": _GUARDED.format("#define PX_A (1 << 3)\n")},
        _VALUE,
    ),
    "included": (
        {
            "api.h": _GUARDED.format('#include "opts.h"\n'),
            "opts.h": "#define PX_A 1\n",
        },
        {
            "api.h": _GUARDED.format('#include "opts.h"\n'),
            "opts.h": "#define PX_A 2\n",
        },
        _VALUE,
    ),
    "two_headers": (
        {"api.h": _GUARDED.format(""), "b.h": "#define PX_A 1\n"},
        {"api.h": _GUARDED.format(""), "b.h": "#define PX_A 2\n"},
        _VALUE,
    ),
    "expression_over_enumerator": (
        {"api.h": _ENUM.format("")},
        {"api.h": _ENUM.format("#define PX_A (1 << 2)\n")},
        _VALUE,
    ),
    "expression_over_typedef": (
        {"api.h": _GUARDED.format("typedef int PX_T;\n")},
        {"api.h": _GUARDED.format("typedef int PX_T;\n#define PX_T (1 << 2)\n")},
        # `PX_T x;` is no declaration any more.
        _VALUE,
    ),
    "enumerator_named_as_macro": (
        {"api.h": _ENUM.format("")},
        {"api.h": _ENUM.format("#define PX_A PX_A\n")},
        None,
    ),
    "enumerator_macro_kept": ({"api.h": _ENUM.format("#define PX_A PX_A\n")},) * 2
    + (None,),
    "library_attribute": (
        {"api.h": _GUARDED.format("#define PX_T __attribute__((cold))\n")},
        {"api.h": _GUARDED.format("#define PX_T __attribute__((hot))\n")},
        # Compared: neither changes what a client declares with it.
        None,
    ),
    "restored_by_a_pragma": (
        {"api.h": _GUARDED.format("#define PX_A 1\n" + _RESTORED)},
        {"api.h": _GUARDED.format("#define PX_A 2\n" + _RESTORED)},
        # The preprocessed text shows no definition, so nothing is claimed.
        _MACRO,
    ),
    "overridable_default": (
        {"api.h": _GUARDED.format(_DEFAULT.format(4))},
        {"api.h": _GUARDED.format(_DEFAULT.format(5))},
        _VALUE,
    ),
    "overridable_first_default": (
        {"api.h": "#pragma once\n" + _DEFAULT.format(1) + "int px_set(int option);\n"},
        {"api.h": "#pragma once\n" + _DEFAULT.format(2) + "int px_set(int option);\n"},
        _VALUE,
    ),
    "va_list": ({"api.h": _VA},) * 2 + (_VARIADIC,),
    "opaque_handles": ({"api.h": _OPAQUE},) * 2 + (None,),
}


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("case", sorted(_CASES))
def test_cli_notes_live_and_stored(tmp_path: Path, backend: str, case: str) -> None:
    from click.testing import CliRunner

    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    *sides, expected = _CASES[case]
    kind = expected if isinstance(expected, ChangeKind) else None
    prefix = None if kind else expected
    config = ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]
    runner = CliRunner()
    live: list[object] = []
    selected: list[object] = []
    stored: list[object] = []
    for side, headers in zip(("old", "new"), sides, strict=True):
        root = tmp_path / side
        root.mkdir()
        for name, text in headers.items():
            assert isinstance(text, str)
            (root / name).write_text(text)
        subprocess.run(
            ["gcc", "-O2", "-g0", "-s", "-shared", "-fPIC", "-xc", "-"]
            + ["-o", root / "libpx.so"],
            input="int px_set(int option){return option;}\n",
            text=True,
            check=True,
        )
        # opts.h is only included; every other header is a declared operand.
        public = [root / name for name in headers if name != "opts.h"]
        live.append(root / "libpx.so")
        selected += [arg for h in public for arg in ("-H", f"{side}={h}")]
        stored.append(root / "snapshot.json")
        dump = ["dump", root / "libpx.so"]
        dump += [arg for h in public for arg in ("-H", h)]
        result = runner.invoke(
            main, [str(a) for a in [*dump, *config, "-o", stored[-1]]]
        )
        assert result.exit_code == 0, result.output
    seen = []
    for operands in ([*live, *selected, *config], stored):
        out = tmp_path / "report.json"
        args = ["compare", *operands, "-o", f"json={out}"]
        result = runner.invoke(main, [str(a) for a in args])
        assert result.exit_code == (2 if kind is _VALUE else 0), result.output
        report = json.loads(out.read_text())
        assurance = report["analysis_assurance"]
        found = [(c["kind"], c["symbol"]) for c in report["changes"]]
        if kind is None:
            assert report["verdict"] == "NO_CHANGE" and not found
        else:
            name = "PX_T" if "typedef" in case else "PX_A"
            assert found == [(kind.value, name)]
        assert assurance["status"] == "complete", assurance["notes"]
        seen.append([n for n in assurance["notes"] if "layout unverified" not in n])
    assert seen[0] == seen[1]
    assert len(seen[0]) == (prefix is not None), seen[0]
    assert all(n.startswith(str(prefix)) for n in seen[0])
