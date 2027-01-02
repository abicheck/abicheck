# SPDX-License-Identifier: Apache-2.0
"""An absent export and a deleted public method are different L2 evidence."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot

_INT = "_ZN3api4Math3sumEi"
_LONG = "_ZN3api4Math3sumEl"
_CONST = "_ZNK3api4Math5valueEv"


def _capture(
    root: Path, declaration: str, implementation: str = "", *, versioned: bool = False
) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    opening = "inline namespace v1 {" if versioned else ""
    closing = "} namespace v2 { struct Math { int sum(int); }; }" if versioned else ""
    header.write_text(
        "namespace api {"
        + opening
        + "class Math { public: long sum(long);\n"
        + declaration
        + "\n}; "
        + closing
        + "}\n",
        encoding="utf-8",
    )
    library = root / "libmath.so"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            "-g0",
            "-fPIC",
            "-shared",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            str(library),
        ],
        input='#include "api.hpp"\nlong api::Math::sum(long n) {return n;}\n'
        + implementation,
        cwd=root,
        text=True,
        check=True,
    )
    # Match dump -H: a deleted declaration has no export, so public API
    # membership comes from the public header set.
    snapshot = dump(
        library,
        [header],
        public_headers=[header],
        header_backend="castxml",
        gcc_options="-std=c++17",
    )
    path = root / "saved.json"
    save_snapshot(snapshot, path)
    return load_snapshot(path)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Linux Itanium C++ L2 extraction with the optional Clang join",
)
def test_deleted_method_needs_positive_evidence_for_that_overload(
    tmp_path: Path,
) -> None:
    old = _capture(
        tmp_path / "old",
        "int sum(int); int value() const;",
        "int api::Math::sum(int n) {return n;}\nint api::Math::value() const {return 1;}",
    )
    deleted = _capture(
        tmp_path / "deleted",
        "int sum(int) = delete; int value() const = delete; private: void hidden() = delete;",
    )
    removed = _capture(
        tmp_path / "removed",
        "#if 0\nint sum(int) = delete; int value() const = delete;\n#endif\n"
        "int sum(short) = delete;",
    )

    assert {f.mangled for f in deleted.declarations.functions if f.is_deleted} == {
        _INT,
        _CONST,
    }
    for new, kind in (
        (deleted, ChangeKind.FUNC_DELETED),
        (removed, ChangeKind.FUNC_REMOVED),
    ):
        result = compare(old, new)
        assert result.verdict == Verdict.BREAKING
        assert sorted(
            (c.symbol, c.kind)
            for c in result.changes
            if c.symbol in {_INT, _LONG, _CONST}
        ) == [(_INT, kind), (_CONST, kind)]


def test_unavailable_clang_leaves_the_castxml_evidence_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from xml.etree.ElementTree import Element, SubElement

    from abicheck.extract.headers.castxml import clang_semantics_join as join
    from abicheck.extract.headers.castxml.clang_semantics import load_clang_semantics

    header = tmp_path / "calc.hpp"
    header.write_text("struct Calc { void run() = delete; };\n", encoding="utf-8")
    root = Element("CastXML")
    SubElement(root, "File", id="f1", name=str(header))
    SubElement(root, "Struct", id="_1", name="Calc", file="f1")
    attempted = []

    def unavailable(*args: object, **kwargs: object) -> None:
        attempted.append(args[0])
        raise FileNotFoundError("clang++")

    monkeypatch.setattr(join, "clang_header_dump", unavailable)
    result = join.join_clang_semantics(
        root,
        "missing-clang",
        headers=[header],
        extra_includes=[],
        compiler="c++",
        gcc_path=None,
        gcc_prefix=None,
        gcc_options=None,
        gcc_option_tokens=(),
        sysroot=None,
        nostdinc=False,
        lang="c++",
        extra_hash_dirs=(),
    )
    assert attempted == [[header]]
    assert not load_clang_semantics(result).deleted_declarations


@pytest.mark.parametrize(
    "override",
    [
        {"kind": "CXXConstructorDecl"},
        {"kind": "FunctionDecl"},
        {"isImplicit": True},
        {"virtual": True},
        {"loc": {"file": "private.hpp"}},
        {"mangledName": ""},
        {"explicitlyDeleted": False},
        {"explicitlyDeleted": "true"},
        {"explicitlyDeleted": None, "explicitlyDefaulted": "deleted"},
        {"inner": [{"kind": "AsmLabelAttr"}]},
        {"name": "operator="},
    ],
)
def test_cached_deletion_requires_the_same_method_evidence(override: dict) -> None:
    from abicheck.extract.headers.clang.deleted_comparisons import (
        decode_deleted_declaration_rows,
    )

    method = {
        "kind": "CXXMethodDecl",
        "name": "sum",
        "mangledName": _INT,
        "explicitlyDeleted": True,
        "loc": {"file": "api.hpp"},
    }
    row = [["api", "Math"], "api.hpp", method]
    assert decode_deleted_declaration_rows([row])
    assert decode_deleted_declaration_rows([row, row]) is None
    assert decode_deleted_declaration_rows([[*row[:2], {**method, **override}]]) is None


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Linux Itanium C++ L2 extraction with the optional Clang join",
)
def test_inline_namespace_deletion_is_not_an_added_overload(tmp_path: Path) -> None:
    deleted = _capture(tmp_path / "deleted", "int sum(int) = delete;", versioned=True)
    defined = _capture(
        tmp_path / "defined",
        "int sum(int);",
        "int api::Math::sum(int n) {return n;}",
        versioned=True,
    )
    symbol = "_ZN3api2v14Math3sumEi"
    assert {f.mangled for f in deleted.declarations.functions if f.is_deleted} == {
        symbol
    }
    assert compare(deleted, defined).verdict == Verdict.COMPATIBLE
    reverse = compare(defined, deleted)
    assert reverse.verdict == Verdict.BREAKING
    assert any(
        c.kind == ChangeKind.FUNC_DELETED and c.symbol == symbol
        for c in reverse.changes
    )
