# SPDX-License-Identifier: Apache-2.0
"""Callback aliases keep the argument type. A different argument does not."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.dumper import dump
from abicheck.extract.headers.castxml.typedef_attributes import (
    _mark,
    stated_vector_size,
)
from abicheck.model.resolved_type import parameter_slot, slot_key


@pytest.mark.parametrize(
    "attr, expected",
    [
        ("__attribute__((vector_size(16)))", 16),
        ("__attribute__((__vector_size__(0x20u)))", 32),
        ("__attribute__((vector_size(16), aligned(32)))", None),
        ("__attribute__((vector_size(16))) __attribute__((may_alias))", None),
        ("__attribute__((vector_size(4 * sizeof(float))))", None),
    ],
)
def test_only_a_sole_explicit_vector_size_is_verifiable(
    attr: str, expected: int | None
) -> None:
    assert stated_vector_size(_mark(f"typedef float V {attr}")) == expected


def _release(cxx: bool, alias: bool, changed: bool) -> tuple[str, str]:
    if cxx:
        first = "double" if changed else "const decltype(nullptr) &"
        hook = f"int (*Callback)({first}, int, int)"
        named = f"typedef {hook};" if alias else ""
        header = f"template<class T> struct Owner {{ {named} }};\n"
        header += 'extern "C" '
        target = "Owner<int>::Callback"
        body = "return h(1.5, 17, 29);" if changed else "return h(nullptr, 17, 29);"
    else:
        size = 32 if changed else 16
        header = (
            f"typedef float V __attribute__((vector_size({size})));\ntypedef V *P;\n"
        )
        hook = "int (*Callback)(P, int, int)"
        target = "Callback"
        if alias:
            header += f"typedef {hook};\n"
        body = "V v[2] = {{1}, {2}}; return h(v, 17, 29);"
    parameter = f"{target} h" if alias else hook.replace("Callback", "h")
    run = f"int run({parameter})"
    # Make sure the compatible build really differs without changing the API.
    marker = f"static volatile int revision __attribute__((used)) = {int(alias)};"
    return header + run + ";", f"{marker}\n{run} {{ {body} }}"


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux AMD64 callback register and ELF loader checks",
)
@pytest.mark.parametrize(
    "backend,cxx", [("clang", True), ("clang", False), ("castxml", False)]
)
def test_callback_typedef_roundtrip_and_changed_argument(
    tmp_path: Path, backend: str, cxx: bool
) -> None:
    cc = "clang++" if cxx else "clang" if backend == "clang" else "gcc"
    std, ext = ("-std=c++17", ".cpp") if cxx else ("-std=c2x", ".c")
    for tool in (cc, backend, "clang"):
        if not shutil.which(tool):
            pytest.skip(f"needs {tool}")

    # Replacing the reference with a double moves the two integers one
    # register to the left. Widening V changes the stride of the array.
    hook = (
        "int check(const decltype(nullptr) &, int a, int b) { return a == 17 && b == 29; }"
        if cxx
        else "int check(P p, int a, int b) { return p[1][0] == 2 && a == 17 && b == 29; }"
    )
    client = tmp_path / ("client" + ext)
    client.write_text(
        '#include "api.h"\n' + hook + "\nint main(void) { return !run(check); }",
        encoding="utf-8",
    )
    exe = tmp_path / "client"
    sides = []
    for name in ("direct", "alias", "changed"):
        d = tmp_path / name
        d.mkdir()
        h, src, so = d / "api.h", d / ("lib" + ext), d / "libcb.so"
        header, body = _release(cxx, name != "direct", name == "changed")
        h.write_text(header, encoding="utf-8")
        src.write_text('#include "api.h"\n' + body, encoding="utf-8")
        subprocess.run(
            [cc, std, "-shared", "-fPIC", str(src), "-o", str(so)], check=True
        )
        if name == "direct":
            subprocess.run(
                [cc, std, f"-I{d}", str(client), f"-L{d}", "-lcb", "-o", str(exe)],
                check=True,
            )
        trial = subprocess.run(
            [str(exe)], env={**os.environ, "LD_LIBRARY_PATH": str(d)}
        )
        assert trial.returncode == int(name == "changed")
        sides.append(
            dump(
                so,
                [h],
                compiler="c++" if cxx else "cc",
                lang="c++" if cxx else "c",
                header_backend=backend,
                gcc_options=std,
            )
        )
    assert (tmp_path / "direct/libcb.so").read_bytes() != (
        tmp_path / "alias/libcb.so"
    ).read_bytes()
    old, alias, changed = sides
    key = slot_key(parameter_slot(0), "run")
    assert old.resolved_slot_types[key] == alias.resolved_slot_types[key]
    if not cxx:
        assert "__vector_size__(4 * sizeof(float))" in old.resolved_slot_types[key]
    assert old.resolved_slot_types[key] != changed.resolved_slot_types[key]
    for a, b, verdict, kind in (
        (old, alias, Verdict.COMPATIBLE, ChangeKind.TYPEDEF_ADDED),
        (alias, old, Verdict.API_BREAK, ChangeKind.TYPEDEF_REMOVED),
        (old, changed, Verdict.BREAKING, ChangeKind.FUNC_PARAMS_CHANGED),
    ):
        result = compare(a, b)
        assert result.verdict == verdict
        assert any(c.kind == kind for c in result.changes)


@pytest.mark.parametrize(
    "count,size,mark,known",
    [
        (4, 128, "vector_size:16", True),
        (4, 128, "vector_size:32", False),
        (3, 128, "vector_size:16", False),
        (4, 128, "other", False),
    ],
)
def test_native_vector_needs_agreeing_storage_and_lane_count(
    tmp_path: Path, count: int, size: int, mark: str, known: bool
) -> None:
    from abicheck.extract.headers.castxml.context import CastxmlParserContext
    from abicheck.extract.headers.castxml.resolved_slots import resolved_slot_types
    from abicheck.extract.headers.castxml.typedef_attributes import attach_marks
    from abicheck.storage.castxml_xml import parse_castxml_text

    path = tmp_path / "lib.h"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="api" name="{path}"/>
        <Namespace id="global" name="::"/>
        <FundamentalType id="i" name="int" size="32" align="32"/>
        <VectorType id="vec" type="i" count="{count}" size="{size}" align="128"/>
        <Typedef id="v" name="V" type="vec" context="global" file="api" line="1"/>
        <Function name="use" returns="i" context="global" file="api" line="2">
          <Argument type="v"/>
        </Function>
      </CastXML>""")
    attach_marks(root, {"v": mark})
    ctx = CastxmlParserContext(root, set(), set(), [str(path)], no_binary_evidence=True)
    ctx.build_id_map()
    slot = resolved_slot_types(ctx).get(slot_key(parameter_slot(0), "use"))
    assert slot == (
        "__attribute__((__vector_size__(4 * sizeof(int)))) int" if known else None
    )


def test_target_specific_vector_is_not_a_gnu_vector() -> None:
    from abicheck.extract.headers.clang.resolved_slots import _Resolver
    from abicheck.model.resolved_type import Unresolved

    # Clang 19, -target aarch64-linux-gnu. The kind, element and count
    # alone coincide with float __attribute__((vector_size(16))).
    resolver = _Resolver({"kind": "TranslationUnitDecl"}, "")
    with pytest.raises(Unresolved):
        resolver.tree(
            {
                "kind": "VectorType",
                "type": {"qualType": "__attribute__((neon_vector_type(4))) float"},
                "numElements": 4,
                "vectorKind": "neon",
                "inner": [{"kind": "BuiltinType", "type": {"qualType": "float"}}],
            }
        )
