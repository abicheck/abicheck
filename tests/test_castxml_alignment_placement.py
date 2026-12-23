# SPDX-License-Identifier: Apache-2.0
"""An ELF address can change independently of a variable's declared alignment."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.dumper import dump
from abicheck.model.fact import FactStatus


def _build(root: Path, case: str, *, before: bool) -> tuple[Path, Path, int]:
    """Force a placement change. Read the compiler's answer from a probe array."""
    root.mkdir()
    header = root / "api.h"
    so = root / "libdata.so"
    address = 0x6000 if before else 0x6004
    spec = ""
    typ = "const int"
    prefix = (
        "#define ALIGN(N) __attribute__((aligned(N)))\n"
        "extern int neighbour ALIGN(64);\n"
    )
    if case == "macro":
        spec = " ALIGN(64)" if before else " ALIGN(4)"
    elif case == "dropped":
        spec = " ALIGN(64)" if before else ""
    elif case == "typedef":
        prefix += f"typedef int aligned_int ALIGN({64 if before else 4});\n"
        typ = "const aligned_int"
    elif case == "bare" and before:
        spec = " __attribute__((aligned))"
    elif case == "volatile":
        typ = "volatile unsigned int"
    header.write_text(prefix + f"extern {typ} subject{spec};\n", encoding="utf-8")
    source = (
        '#include "api.h"\n'
        f'{typ} subject{spec} __attribute__((section(".datum"))) = 1;\n'
        "char oracle[__alignof__(subject)];\n"
    )
    subprocess.run(
        [
            "gcc",
            "-O2",
            "-g0",
            "-fPIC",
            "-shared",
            "-s",
            f"-Wl,--section-start=.datum={address:#x}",
            "-x",
            "c",
            "-",
            "-o",
            str(so),
        ],
        input=source,
        cwd=root,
        check=True,
        text=True,
    )
    rows = subprocess.check_output(
        ["nm", "-D", "-S", "--defined-only", str(so)], text=True
    )
    symbols = {
        name: (int(addr, 16), int(size, 16))
        for addr, size, kind, name in map(str.split, rows.splitlines())
    }
    assert symbols["subject"][0] == address
    return so, header, symbols["oracle"][1]


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("gcc", "nm", "castxml", "clang")),
    reason="Linux ELF section placement, GCC and both header frontends",
)
@pytest.mark.parametrize(
    "case", ["plain", "volatile", "macro", "dropped", "typedef", "bare"]
)
def test_only_an_actual_alignment_drop_survives_placement_noise(
    tmp_path: Path, case: str
) -> None:
    pair = [
        _build(tmp_path / label, case, before=label == "old")
        for label in ("old", "new")
    ]
    sizes = [size for _, _, size in pair]
    assert (sizes[0] > sizes[1]) == (case in {"macro", "dropped", "typedef", "bare"})
    for backend in ("clang", "castxml"):
        old, new = [
            dump(so, [header], header_backend=backend, lang="c")
            for so, header, _ in pair
        ]
        changes = {c.kind for c in compare(old, new).changes if c.symbol == "subject"}
        assert (ChangeKind.EXPORTED_OBJECT_ALIGNMENT_REDUCED in changes) == (
            sizes[0] > sizes[1]
        ), backend
        if case in {"plain", "volatile", "macro", "dropped"} or (
            case == "bare" and backend == "castxml"
        ):
            for snapshot, size in zip((old, new), sizes):
                fact = snapshot.var_by_mangled("subject").alignment_bits_fact
                assert (fact.status, fact.value) == (FactStatus.PRESENT, size * 8)
            assert (ChangeKind.VAR_ALIGNMENT_CHANGED in changes) == (
                sizes[0] != sizes[1]
            )
        elif backend == "castxml":
            assert (
                old.var_by_mangled("subject").alignment_bits_fact.status
                is FactStatus.PARTIAL
            )


@pytest.mark.parametrize(
    "mismatch",
    [
        {"loc": {"file": "other.h", "line": 7}},
        {"loc": {"file": "api.h", "line": 8}},
        {"type": {"qualType": "unsigned int"}},
        {"type": {"qualType": "int", "typeAliasDeclId": "wrapped"}},
        {"type": {"qualType": "alias", "desugaredQualType": "int"}},
        {"mangledName": "_ZN3app7subjectE"},
        {"inner": [{"kind": "AsmLabelAttr"}]},
        {"inner": [{"kind": "AliasAttr"}]},
        {"inner": [{"kind": "AlignedAttr"}]},
    ],
)
def test_natural_alignment_needs_an_unambiguous_declaration(mismatch: dict) -> None:
    from abicheck.extract.headers.clang.var_alignment import (
        NaturalAlignment,
        clang_variable_alignment_map,
    )

    decl = {
        "kind": "VarDecl",
        "name": "subject",
        "mangledName": "subject",
        "loc": {"file": "api.h", "line": 7},
        "type": {"qualType": "int"},
    }

    def read(*decls: dict) -> dict[str, int]:
        return clang_variable_alignment_map(
            {"inner": list(decls)},
            natural={"subject": NaturalAlignment("api.h", 7, "int", 32)},
        )

    assert read(decl) == {"subject": 32}
    other = {**decl, **mismatch}
    assert read(other) == {}
    assert read(other, decl) == read(decl, other) == {}


def test_xml_candidates_exclude_typedefs_and_colliding_declarations() -> None:
    from xml.etree.ElementTree import Element, SubElement

    from abicheck.extract.headers.castxml.variable_alignment import (
        natural_alignment_candidates,
    )

    root = Element("CastXML")
    SubElement(root, "Namespace", id="_1", name="::")
    SubElement(root, "File", id="f1", name="api.h")
    SubElement(root, "FundamentalType", id="_2", name="int", align="32")
    SubElement(root, "Typedef", id="_3", type="_2", name="alias")
    for name, typ in (
        ("plain", "_2"),
        ("alias_user", "_3"),
        ("mixed", "_2"),
        ("mixed", "_3"),
    ):
        SubElement(
            root, "Variable", file="f1", line="9", context="_1", name=name, type=typ
        )
    assert set(natural_alignment_candidates(root, {"f1"})) == {"plain"}
    assert not natural_alignment_candidates(root, {"other"})
