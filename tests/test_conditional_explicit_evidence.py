# SPDX-License-Identifier: Apache-2.0
"""Dependent explicitness can change without an exported instantiation."""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
from abicheck.dumper import dump
from abicheck.extract.headers.clang.conditional_explicit import (
    conditional_explicit_entries,
    public_conditional_explicit,
)
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Requires Linux, GCC C++20 and both header frontends",
)
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_uninstantiated_conversion(tmp_path: Path, backend: str) -> None:
    snapshots = {}
    for side, param, condition in (
        ("old", "T", "sizeof(T) > 4"),
        ("new", "T", "sizeof(T) > 2"),
        ("control", "Value", "sizeof(/* same */ Value)>4"),
    ):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"namespace api {{ template<class {param}> struct Box {{ "
            f"explicit({condition}) Box({param}) {{}} }}; }}\n"
            'extern "C" int value();\n',
            encoding="utf-8",
        )
        compiler = ["g++", "-std=c++20", "-O2", "-g0", "-x", "c++"]
        lib = root / "libvalue.so"
        subprocess.run(
            [*compiler, "-s", "-shared", "-fPIC", "-", "-o", lib],
            input='#include "api.hpp"\nint value() { return 42; }',
            cwd=root,
            text=True,
            check=True,
            timeout=30,
        )
        client = subprocess.run(
            [*compiler, "-fsyntax-only", "-"],
            input='#include "api.hpp"\nint main() { api::Box<int> b = 1; }',
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if side == "new":
            assert client.returncode != 0 and "Box<int>" in client.stderr
        else:
            assert client.returncode == 0, client.stderr
        snapshot = dump(lib, [header], header_backend=backend, gcc_options="-std=c++20")
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        snapshots[side] = load_snapshot(path)

    result = compare(snapshots["old"], snapshots["new"])
    # The client above compiled against the old header alone.
    assert result.verdict == Verdict.API_BREAK
    changes = result.changes
    assert [(c.kind, c.symbol) for c in changes] == [
        (ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED, "api::Box::Box(type-param-0)")
    ]
    assert not compare(snapshots["old"], snapshots["control"]).changes


_ARGUMENTS = ("char", "short", "int", "long", "Nine", "long double")


def _implicit_conversions(condition: str, wide: str = "int") -> set[str]:
    """The argument types g++ lets convert to ``Box`` implicitly."""
    asks = " ".join(f'ask<{t}>("{t}");' for t in _ARGUMENTS)
    program = f"""
        #include <cstdio>
        #include <type_traits>
        using W = {wide};
        struct Nine {{ char c[9]; }};
        template<class T> struct Box {{ explicit({condition}) Box(T) {{}} }};
        template<class T> void ask(const char *name) {{
          if (std::is_convertible_v<T, Box<T>>) std::puts(name);
        }}
        int main() {{ {asks} }}
    """
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "ask"
        subprocess.run(
            ["g++", "-std=c++20", "-x", "c++", "-", "-o", exe],
            input=program,
            text=True,
            check=True,
            timeout=30,
        )
        run = subprocess.run([exe], capture_output=True, text=True, check=True)
    return set(run.stdout.splitlines())


def _condition_change(old: str, new: str) -> Verdict:
    before, after = (
        AbiSnapshot(
            library="libbox.so",
            version=version,
            from_headers=True,
            castxml_source_contracts={
                "clang:conditional-explicit-only": "1",
                # As both frontends store it: the parameter by its position.
                "clang:explicit Box::Box(type-param-0)": "explicit("
                + re.sub(r"\bT\b", "type-param-0", condition)
                + ")",
            },
        )
        for version, condition in (("1", old), ("2", new))
    )
    result = compare(before, after)
    assert [c.kind for c in result.changes] == [
        ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED
    ]
    return result.verdict


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="Requires GCC C++20")
@pytest.mark.parametrize(
    ("old", "new", "proven"),
    [
        ("sizeof(T)>4", "sizeof(T)>2", False),
        ("sizeof(T)>=4", "sizeof(T)>=2", False),
        ("sizeof(T)>4", "sizeof(T)>=4", False),
        ("sizeof(T)<4", "sizeof(T)<8", False),
        ("sizeof(T)>2", "sizeof(T)<=2", False),
        ("sizeof(T)>2", "!(sizeof(T)>2)", False),
        ("sizeof(T)>4", "alignof(T)>2", False),
        ("sizeof(T)>2&&alignof(T)>4", "sizeof(T)>2", False),
        # Looser only by arithmetic the comparison does not do: not proven.
        ("sizeof(T)>2", "sizeof(T)>2+2", False),
        # An octal bound, below the decimal one it looks above.
        ("sizeof(T)>9", "sizeof(T)>010", False),
        ("sizeof(T)>2", "sizeof(T)>4", True),
        ("sizeof(T)>=4", "sizeof(T)>4", True),
        ("sizeof(T)<8", "sizeof(T)<=4", True),
        ("alignof(T)>1", "alignof(T)>=8", True),
    ],
)
def test_only_a_proven_looser_condition_is_no_source_break(
    old: str, new: str, proven: bool
) -> None:
    lost = _implicit_conversions(old) - _implicit_conversions(new)
    verdict = _condition_change(old, new)
    assert verdict == (Verdict.COMPATIBLE_WITH_RISK if proven else Verdict.API_BREAK), (
        lost
    )
    if lost:
        assert verdict == Verdict.API_BREAK


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="Requires GCC C++20")
def test_a_looser_bound_on_a_retargeted_alias_proves_nothing() -> None:
    old, new = "sizeof(W)>4", "sizeof(W)>6"
    assert _implicit_conversions(old, "int") == set(_ARGUMENTS)
    assert _implicit_conversions(new, "long long") == set()
    assert _condition_change(old, new) == Verdict.API_BREAK


@pytest.mark.parametrize(
    ("old", "new", "verdict"),
    [
        (
            "explicit",
            "explicit(sizeof(type-param-0) > 4)",
            Verdict.COMPATIBLE_WITH_RISK,
        ),
        (
            "explicit(sizeof(type-param-0) > 4)",
            "implicit",
            Verdict.COMPATIBLE_WITH_RISK,
        ),
        (
            "explicit(sizeof(type-param-0) > 2)",
            "explicit(sizeof(type-param-0) > 4)",
            Verdict.COMPATIBLE_WITH_RISK,
        ),
        ("implicit", "explicit(sizeof(type-param-0) > 4)", Verdict.API_BREAK),
        ("explicit(sizeof(type-param-0) > 4)", "explicit", Verdict.API_BREAK),
        (
            "explicit(is_wide<type-param-0>)",
            "explicit(is_large<type-param-0>)",
            Verdict.API_BREAK,
        ),
        # One name, two types: `W` can be int in one version and long in the
        # next, and `type-param-0` is another argument than `type-param-1`.
        ("explicit(sizeof(W) > 4)", "explicit(sizeof(W) > 6)", Verdict.API_BREAK),
        (
            "explicit(sizeof(type-param-0) > 4)",
            "explicit(sizeof(type-param-1) > 8)",
            Verdict.API_BREAK,
        ),
        (
            "explicit(sizeof(type-param-0::type) > 4)",
            "explicit(sizeof(type-param-0::type) > 8)",
            Verdict.API_BREAK,
        ),
    ],
)
def test_native_conditions(old: str, new: str, verdict: Verdict) -> None:
    """``explicit`` for every argument, and for none, are the two ends."""
    before, after = (
        AbiSnapshot(
            library="libbox.so",
            version=value,
            castxml_source_contracts={"explicit Box::Box(type-param-0)": value},
        )
        for value in (old, new)
    )
    assert compare(before, after).verdict == verdict


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="Requires Clang JSON AST")
def test_only_unambiguous_public_constructors(tmp_path: Path) -> None:
    header = tmp_path / "exposed.hpp"
    header.write_text(
        """
        #define CONVERSION explicit(sizeof(int) > 2)
        namespace api {
        struct Plain {
            CONVERSION Plain(short);
            explicit(alignof(long) >= 16) Plain(long);
            explicit(sizeof(int) == 1) Plain(int) = delete;
            explicit(false) Plain(float);
            private: explicit(sizeof(char) != 2) Plain(char);
        };
        template<class T> class Choice {
            public:
            explicit(sizeof(T) > 1) Choice(T) requires (sizeof(T) < 8);
            explicit(sizeof(T) > 2) Choice(T) requires (sizeof(T) >= 8);
            explicit(sizeof(T) > 3) Choice(T*);
        };
        template class Choice<int>;
        namespace { struct Local { explicit(sizeof(int) > 1) Local(int); }; }
        }
        """,
        encoding="utf-8",
    )
    ast = subprocess.run(
        ["clang++", "-std=c++20", "-Xclang", "-ast-dump=json", "-fsyntax-only", header],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    entries = conditional_explicit_entries(json.loads(ast.stdout))
    assert [(key, expression) for key, expression, _ in entries] == [
        ("api::Plain::Plain(long)", "explicit(alignof(long)>=16)"),
        ("api::Choice::Choice(type-param-0 *)", "explicit(sizeof(type-param-0)>3)"),
    ]
    assert public_conditional_explicit(entries, [("other.hpp",)], []) is None
    # An unavailable source range cannot stand in for a known expression.
    header.write_text("", encoding="utf-8")
    assert not conditional_explicit_entries(json.loads(ast.stdout))


def test_partial_table_never_substitutes_for_native_inventory() -> None:
    native = AbiSnapshot(
        library="libtest.so",
        version="1",
        castxml_source_contracts={
            "explicit Box::Box(int)": "explicit(sizeof(int) > 4)",
            "specialization size<int>": '["value", 4]',
        },
    )
    partial = AbiSnapshot(
        library="libtest.so",
        version="2",
        castxml_source_contracts={
            "clang:conditional-explicit-only": "1",
            "clang:explicit Box::Box(int)": "explicit(sizeof(int)>2)",
        },
    )
    assert not diff_castxml_source_contracts(native, partial)
    assert not diff_castxml_source_contracts(partial, native)
    mixed = AbiSnapshot(
        library="libtest.so",
        version="3",
        castxml_source_contracts={
            **(partial.castxml_source_contracts or {}),
            **(native.castxml_source_contracts or {}),
        },
    )
    assert not diff_castxml_source_contracts(mixed, partial)
    assert not diff_castxml_source_contracts(partial, mixed)


_CTOR = "template<class T> struct Box {{ {} Box(T, std::size_t = 0) {{}} }};"
_MEMBER = "struct Box {{ template<class T> {} Box(T, std::size_t = 0) {{}} }};"
_NESTED = "struct Out {{ template<class T> struct Box {{ {} Box(T) {{}} }}; }};"
_PARTIAL = (
    "template<class T> struct Box; "
    "template<class T> struct Box<T *> {{ {} Box(T *) {{}} }};"
)
_CONVERSION = (
    "struct Box {{ template<class T> {} operator T() const {{ return T(); }} }};"
)
_TIGHT = "explicit(sizeof(T) > 2)"
_WIDE = "explicit(sizeof(T) > 4)"
_TRAIT = "explicit(!std::is_integral<T>::value)"
_NO_TRAIT = "explicit(std::is_integral<T>::value)"


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Requires Linux, GCC C++20 and both header frontends",
)
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("shape", "use", "old", "new"),
    [
        (_CTOR, "Box<int> b = 1;", _WIDE, _TIGHT),
        (_CTOR, "Box<int> b = 1;", _TRAIT, _NO_TRAIT),
        (_CTOR, "Box<int> b = 1;", "", _TIGHT),
        (_CTOR, "Box<int> b = 1;", "explicit(false)", _TIGHT),
        (_CTOR, "Box<int> b = 1;", _WIDE, "explicit"),
        (_CTOR, "Box<int> b = 1;", "", "explicit"),
        (_MEMBER, "Box b = 1;", _WIDE, _TIGHT),
        (_MEMBER, "Box b = 1;", "", "explicit"),
        (_NESTED, "Out::Box<int> b = 1;", _WIDE, _TIGHT),
        (_NESTED, "Out::Box<int> b = 1;", "", "explicit"),
        (_PARTIAL, "int i = 1; Box<int *> b = &i;", _WIDE, _TIGHT),
        (_CONVERSION, "int i = Box{};", _WIDE, _TIGHT),
        (_CONVERSION, "int i = Box{};", "", "explicit"),
    ],
)
def test_a_lost_conversion_of_a_template_is_a_source_break(
    tmp_path: Path, backend: str, shape: str, use: str, old: str, new: str
) -> None:
    """g++ decides that the client is lost and, with the sides exchanged, kept.

    ``<type_traits>`` and ``std::size_t`` put system names beside the finding,
    which must not make it a finding about a system header.
    """
    snapshots, compiles = [], []
    for side, specifier in (("old", old), ("new", new)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            "#include <cstddef>\n#include <type_traits>\n"
            f'{shape.format(specifier)}\nextern "C" int value();\n',
            encoding="utf-8",
        )
        compiler = ["g++", "-std=c++20", "-x", "c++", "-"]
        lib = root / "libvalue.so"
        subprocess.run(
            [*compiler, "-s", "-shared", "-fPIC", "-o", lib],
            input='#include "api.hpp"\nint value() { return 42; }',
            cwd=root,
            text=True,
            check=True,
            timeout=30,
        )
        client = subprocess.run(
            [*compiler, "-fsyntax-only"],
            input=f'#include "api.hpp"\nint main() {{ {use} }}',
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        compiles.append(client.returncode == 0)
        snapshots.append(
            dump(lib, [header], header_backend=backend, gcc_options="-std=c++20")
        )
    assert compiles == [True, False]
    assert compare(*snapshots).verdict == Verdict.API_BREAK
    if _TRAIT not in (old, new):
        assert compare(*reversed(snapshots)).verdict == Verdict.COMPATIBLE_WITH_RISK
