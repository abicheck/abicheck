"""A header helper that moves into the library, or back out of it.

``static inline int f(int);`` and an exported ``int f(int);`` are one function
to a source and two names to a linker. The verdicts come from the language and
the loader, checked here with a compiled client: a client that carries its own
copy keeps running when the library takes the function over, and one that
imports it does not start when the header takes it back.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.internal_linkage import (
    align_internal_linkage,
    has_internal_linkage,
)
from abicheck.extract.headers.clang.return_type import return_type
from abicheck.model import Function, Param
from abicheck.model.export_entity_name import entity_name_components
from abicheck.model.fact import Fact
from abicheck.model.member_kind import MemberKind


def _fn(mangled: str, *types: str, static: bool = False, kind=MemberKind.FREE, **kw):
    return Function(
        name="f",
        mangled=mangled,
        return_type="int",
        params=[Param(name="", type=t) for t in types],
        is_static=static,
        member_kind_fact=Fact.present(kind),
        **kw,
    )


@pytest.mark.parametrize(
    ("internal", "external"),
    [("_ZL1fi", "_Z1fi"), ("_ZN2nsL1fEi", "_ZN2ns1fEi")],
)
@pytest.mark.parametrize("backwards", [False, True])
def test_the_two_names_of_one_function_share_a_key(
    internal: str, external: str, backwards: bool
) -> None:
    helper = {internal: _fn(internal, "int", static=True)}
    exported = {external: _fn(external, "int")}
    sides = (exported, helper) if backwards else (helper, exported)
    old, new = align_internal_linkage(*sides)
    assert set(old) == set(new) == {external}


@pytest.mark.parametrize(
    "other",
    [
        # Another scope, another overload, and two functions that both fit.
        {"_ZN2ns1fEi": _fn("_ZN2ns1fEi", "int")},
        {"_Z1fl": _fn("_Z1fl", "long")},
        {"_Z1fi": _fn("_Z1fi", "int"), "_Z1fj": _fn("_Z1fj", "int")},
        # A static function of the other side is another file's own.
        {"_ZL1fi.2": _fn("_ZL1fi.2", "int", static=True)},
    ],
)
def test_what_is_not_the_same_function_stays_apart(other: dict[str, Function]) -> None:
    helper = {"_ZL1fi": _fn("_ZL1fi", "int", static=True)}
    old, new = align_internal_linkage(helper, other)
    assert old == helper and new == other


def test_a_static_member_has_no_internal_linkage() -> None:
    assert has_internal_linkage(_fn("_ZL1fi", static=True))
    assert has_internal_linkage(_fn("f", static=True, is_extern_c=True))
    assert not has_internal_linkage(
        _fn("_ZN1C1fEi", static=True, kind=MemberKind.STATIC)
    )


@pytest.mark.parametrize(
    ("symbol", "path"),
    [
        ("_ZL1fi", ("f",)),
        ("_ZN2nsL1fEi", ("ns", "f")),
        ("_ZN2ns5innerL4nameE", ("ns", "inner", "name")),
        ("_ZN2ns1LEi", ("ns", "L")),
    ],
)
def test_an_internal_name_is_parsed(symbol: str, path: tuple[str, ...]) -> None:
    parsed = entity_name_components(symbol)
    assert parsed is not None and parsed.components == path


@pytest.mark.parametrize("sigils", ["*", "**", "*const *", "***", "*&", "C::**"])
@pytest.mark.parametrize("returned", ["(int)", "(double)", "[2]"])
def test_a_function_pointer_result_keeps_its_own_parameters(
    sigils: str, returned: str
) -> None:
    """``int (**f(char))(int)``: only ``(char)`` is not of the result."""
    assert (
        return_type(f"int ({sigils}(char)){returned}") == f"int ({sigils}()){returned}"
    )


# --- through the compilers and the command line ----------------------------------

_SCOPES = {
    "c": ("", "", "f(3)"),
    "global": ("", "", "f(3)"),
    "namespace": ("namespace ns {", "}", "ns::f(3)"),
    "inline_namespace": ("namespace ns { inline namespace v1 {", "} }", "ns::f(3)"),
}


def _run(client: Path, library: Path) -> int:
    return subprocess.run(
        [str(client)], env={"LD_LIBRARY_PATH": str(library)}, capture_output=True
    ).returncode


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="Requires the ELF loader")
@pytest.mark.skipif(not shutil.which("g++"), reason="Requires g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("scope", _SCOPES)
@pytest.mark.parametrize("taken_back", [False, True], ids=["exported", "taken_back"])
def test_the_verdict_is_what_an_old_client_shows(
    tmp_path: Path, scope: str, frontend: str, taken_back: bool
) -> None:
    from tests.test_source_names_integration import report

    is_c = scope == "c"
    opened, closed, call = _SCOPES[scope]
    compiler, ext = ("gcc", "c") if is_c else ("g++", "cpp")
    inline = "static inline int f(int v) { return 2 * v; }"
    declared = "int f(int v);"
    body = "int f(int v) { return 2 * v; }"
    releases = [(inline, ""), (declared, body)]
    if taken_back:
        releases.reverse()
    for side, (header, source) in zip(("old", "new"), releases):
        where = tmp_path / side
        where.mkdir()
        (where / "api.h").write_text(
            f"#pragma once\n{opened}\n{header}\nint g(void);\n{closed}\n"
        )
        (where / f"lib.{ext}").write_text(
            f'#include "api.h"\n{opened}\n{source}\n'
            f"int g(void) {{ return 1; }}\n{closed}\n"
        )
        subprocess.run(
            [compiler, "-shared", "-fPIC", "-s", "-Wl,-soname,liba.so"]
            + [str(where / f"lib.{ext}"), "-o", str(where / "liba.so")],
            check=True,
        )
    (tmp_path / f"client.{ext}").write_text(
        f'#include "api.h"\nint main(void) {{ return {call} != 6; }}\n'
    )
    client = tmp_path / "client"
    subprocess.run(
        [compiler, "-I", str(tmp_path / "old"), str(tmp_path / f"client.{ext}")]
        + ["-L", str(tmp_path / "old"), "-la", "-o", str(client)],
        check=True,
    )
    assert _run(client, tmp_path / "old") == 0
    keeps = _run(client, tmp_path / "new") == 0
    assert keeps is not taken_back

    found = report(tmp_path, frontend=frontend, std="c11" if is_c else "c++17")
    kinds = {c["kind"] for c in found["changes"]}
    if keeps:
        assert found["verdict"] == "COMPATIBLE", kinds
        assert "func_lost_inline" in kinds
    else:
        assert found["verdict"] == "BREAKING", kinds
    assert not kinds & {"func_static_changed", "func_language_linkage_changed"}
