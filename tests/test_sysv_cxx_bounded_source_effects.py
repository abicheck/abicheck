# SPDX-License-Identifier: Apache-2.0
"""Keep unchecked execution paths out of the bounded source facts."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abicheck.buildsource.source_extractors.clang_nested_rethrow import (
    collect_nested_rethrows,
)
from abicheck.buildsource.source_extractors.clang_tls_teardown import (
    collect_tls_teardown,
)
from abiforge.model.sysv_cxx_exceptions import RELEASED_RETHROW
from abiforge.run.sysv_cxx_exceptions import _rethrow_provider
from abiforge.run.sysv_cxx_tls_reentrant import (
    _HEADER as TLS_HEADER,
    _PROVIDER as TLS_PROVIDER,
)


def _ast(root: Path, header: str, source: str) -> dict[str, Any]:
    root.mkdir()
    (root / "api.h").write_text(header, encoding="utf-8")
    (root / "api.cc").write_text(source, encoding="utf-8")
    output = subprocess.check_output(
        [
            "clang++",
            "--target=x86_64-linux-gnu",
            "-std=c++17",
            "-Xclang",
            "-ast-dump=json",
            "-fsyntax-only",
            "api.cc",
        ],
        cwd=root,
        timeout=30,
        text=True,
    )
    return json.loads(output)


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires a Clang C++ AST")
@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            '\nextern "C" void prepare',
            '\nextern "C" void touch(Notify n, void* p) { child(n, p); }\nextern "C" void prepare',
        ),
        (
            '\nextern "C" void prepare',
            '\nextern "C" void configure() { warm_child = true; }\nextern "C" void prepare',
        ),
        ("notify(context, 5);", "static int count; ++count; notify(context, 5);"),
        ("child(notify, context);", "child(notify, nullptr);"),
        ("CONTROL", 'asm volatile("");'),
        ("object{notify, context};", "object{notify, nullptr};"),
    ],
)
def test_tls_teardown_refuses_unchecked_initialization(
    tmp_path: Path, before: str, after: str
) -> None:
    template = TLS_PROVIDER.replace("WARM_CHILD", "true").replace("SPAWN_CHILD", "true")
    supported = template.replace("CONTROL", "")
    rejected = template.replace(before, after, 1).replace("CONTROL", "")
    assert collect_tls_teardown(_ast(tmp_path / "control", TLS_HEADER, supported))
    assert not collect_tls_teardown(_ast(tmp_path / "rejected", TLS_HEADER, rejected))


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires a Clang C++ AST")
@pytest.mark.parametrize(
    "mutate",
    [
        lambda source: source.replace(
            "struct Guard {",
            'extern "C" void configure() { mode = 5; }\nstruct Guard {',
        ),
        lambda source: source.replace("if (hook) hook(token);", "hook(token);"),
        lambda source: source.replace("catch (const Failure&)", "catch (Failure&)"),
        lambda source: source.replace("throw error(17);", "throw 17;"),
        lambda source: source.replace("if (current & 2)", "if (current == 2)"),
        lambda source: source.replace(
            "return result;", "result.payload += 1; return result;"
        ),
        lambda source: source.replace(
            "result.payload = code;", "result.payload = code + 1;"
        ),
        lambda source: source.replace(
            "Guard outer{hook, 2};", "Guard outer{nullptr, 2};"
        ),
        lambda source: source.replace(
            "Guard inner{hook, 1};", "Guard inner{hook, 1}; hook(3);"
        ),
    ],
)
def test_nested_rethrow_refuses_unchecked_execution(
    tmp_path: Path, mutate: Callable[[str], str]
) -> None:
    supported = _rethrow_provider(RELEASED_RETHROW, control=True)
    assert collect_nested_rethrows(
        _ast(tmp_path / "control", supported.header, supported.implementation)
    )
    assert not collect_nested_rethrows(
        _ast(tmp_path / "rejected", supported.header, mutate(supported.implementation))
    )


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires a Clang C++ AST")
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("return state.value++;", "return ++state.value;"),
        ("state.notify = notify;", "state.value = 0;"),
        ("state.context = context;", "state.context = nullptr;"),
        ("return initializer;", "return initializer + 1;"),
        ("return initializer;", "static int value = initializer; return value;"),
        ("return initializer;", "return 17;"),
        ("Notify notify = nullptr;", "Notify notify = select_callback();"),
        ("return state.value++;", 'asm volatile(""); return state.value++;'),
    ],
)
def test_tls_first_return_refuses_unchecked_mutation(
    tmp_path: Path, before: str, after: str
) -> None:
    from abicheck.buildsource.source_extractors.clang_tls_first_return import (
        collect_tls_first_returns,
    )
    from abiforge.run.sysv_cxx_tls_lifecycle import _HEADER, _PROVIDER

    source = (
        _PROVIDER.replace("INITIAL_VALUE", "17")
        .replace("DELIVERS_CALLBACK", "true")
        .replace("SEED", "return initializer;")
    )
    assert collect_tls_first_returns(_ast(tmp_path / "control", _HEADER, source))
    rewritten = source.replace(before, after)
    if "select_callback()" in after:
        rewritten = rewritten.replace(
            "struct State {", "Notify select_callback();\nstruct State {"
        )
    assert not collect_tls_first_returns(
        _ast(tmp_path / "mutation", _HEADER, rewritten)
    )


def _member_pointer_program() -> str:
    return """
struct Left { int value; };
struct Right { int value; };
struct Owner : Left, Right {};
using Data = int Owner::*;
extern "C" Data choose();
static volatile unsigned selection = 1;
extern "C" Data choose() {
    const unsigned local = selection;
    if (local == 1) return static_cast<Data>(&Left::value);
    if (local == 2) return static_cast<Data>(&Right::value);
    return nullptr;
}
"""


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires a Clang C++ AST")
@pytest.mark.parametrize(
    "mutate",
    [
        lambda source: source + 'extern "C" void configure() { selection = 2; }\n',
        lambda source: source.replace("unsigned local", "unsigned long local"),
        lambda source: source.replace(
            "const unsigned local", "static const unsigned local"
        ),
        lambda source: source.replace("local = selection;", "local = selection + 1;"),
        lambda source: source.replace("local == 1", "local != 1"),
        lambda source: source.replace(
            "if (local == 1)", 'asm volatile(""); if (local == 1)'
        ),
        lambda source: source.replace(
            "return static_cast<Data>(&Left::value);", "return choose();"
        ),
    ],
)
def test_member_pointer_selection_refuses_an_untracked_control(
    tmp_path: Path, mutate: Callable[[str], str]
) -> None:
    from abicheck.buildsource.source_extractors.clang_member_pointer import (
        collect_member_pointer_targets,
    )

    source = _member_pointer_program()
    assert collect_member_pointer_targets(_ast(tmp_path / "control", "", source))
    assert not collect_member_pointer_targets(
        _ast(tmp_path / "mutation", "", mutate(source))
    )


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires a Clang C++ AST")
def test_tls_private_type_spelling_requires_unique_identity(tmp_path: Path) -> None:
    """Clang 22 may omit the anonymous namespace on both the object and its initializer."""
    from abicheck.buildsource.source_extractors.clang_member_pointer import _nodes

    source = (
        TLS_PROVIDER.replace("WARM_CHILD", "true")
        .replace("SPAWN_CHILD", "true")
        .replace("CONTROL", "")
    )
    tree = _ast(tmp_path / "unique", TLS_HEADER, source)
    names = {"Child", "Base", "Parent"}
    for node, _ in _nodes(tree):
        ty = node.get("type", {})
        if ty.get("qualType") in names:
            ty["desugaredQualType"] = "(anonymous namespace)::" + ty["qualType"]
    expected = collect_tls_teardown(tree)
    assert expected
    for node, _ in _nodes(tree):
        ty = node.get("type", {})
        if ty.get("qualType") in names:
            ty.pop("desugaredQualType", None)
    assert collect_tls_teardown(tree) == expected
    tree["inner"].append(
        {"kind": "CXXRecordDecl", "name": "Parent", "completeDefinition": True}
    )
    assert not collect_tls_teardown(tree)
