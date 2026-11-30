"""Public constexpr is a source contract even without an exported symbol."""

import json
import shutil

import pytest

from abicheck.model import AbiSnapshot, Fact, Function
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.serialization import snapshot_from_dict, snapshot_to_json
from abiforge.run.single_factors import answer, inspect, run


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_constexpr_overloads_roundtrip(tmp_path, backend):
    if not all(shutil.which(tool) for tool in ("clang++", "g++", backend)):
        pytest.skip("requires the selected C++ header toolchain")
    header = tmp_path / "api.hpp"
    library = tmp_path / "lib.so"
    snapshots = []
    for spec in ("constexpr", "inline"):
        header.write_text(
            f"#define SPEC {spec}\nSPEC int f(int x){{return x;}}\n"
            "constexpr int f(double){return 1;}\n"
        )
        run(
            ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", library],
            tmp_path,
            '#include "api.hpp"\nextern "C" int anchor(){return 0;}',
        )
        snap = inspect(library, header, backend, ["-std=c++20"])
        snapshots.append(snapshot_from_dict(json.loads(snapshot_to_json(snap))))
    changed = next(
        fn.mangled
        for fn in snapshots[0].declarations.functions
        if fn.name == "f" and fn.params[0].type == "int"
    )
    assert [
        symbol
        for kind, symbol in answer(*snapshots)["findings"]
        if kind == ChangeKind.FUNC_CONSTEXPR_REMOVED.name
    ] == [changed]
    assert not any(
        kind == ChangeKind.FUNC_CONSTEXPR_REMOVED.name
        for kind, _ in answer(*reversed(snapshots))["findings"]
    )


@pytest.mark.parametrize("old,new", [(None, False), (True, None)])
def test_missing_constexpr_evidence_survives_storage(old, new):
    def snap(value):
        fn = Function(
            name="f",
            mangled="_Z1fv",
            return_type="int",
            source_header="api.hpp",
            in_public_contract_fact=Fact.present(True),
            constexpr_function_fact=None if value is None else Fact.present(value),
        )
        return snapshot_from_dict(
            json.loads(
                snapshot_to_json(
                    AbiSnapshot(
                        library="probe", version="1", from_headers=True, functions=[fn]
                    )
                )
            )
        )

    from abicheck.policy.analysis_assurance._constexpr import constexpr_findings

    before, after = snap(old), snap(new)
    assert not answer(before, after)["findings"]
    assert [gap.side for gap in constexpr_findings(before, after)] == [
        "old" if old is None else "new"
    ]


@pytest.mark.integration
def test_castxml_ordinary_replacement(tmp_path):
    if not all(shutil.which(tool) for tool in ("clang++", "g++", "castxml")):
        pytest.skip("requires the C++ header toolchain")
    header = tmp_path / "api.hpp"
    library = tmp_path / "libprobe.so"
    snapshots = []
    for spec in ("constexpr", ""):
        header.write_text(f"{spec} int f(int x){{return x;}}")
        run(
            ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", library],
            tmp_path,
            '#include "api.hpp"\nextern "C" int anchor(){return 0;}',
        )
        snapshots.append(inspect(library, header, "castxml", ["-std=c++20"]))
    subject = next(
        fn.mangled for fn in snapshots[0].declarations.functions if fn.name == "f"
    )
    assert (ChangeKind.FUNC_CONSTEXPR_REMOVED.name, subject) in answer(*snapshots)[
        "findings"
    ]


def test_constexpr_target_decoration_and_unknown():
    from xml.etree.ElementTree import Element

    from abicheck.extract.headers.castxml.clang_semantics import CastxmlClangSemantics
    from abicheck.extract.headers.castxml.clang_semantics_join import clang_noexcept_map

    values = {}
    clang_noexcept_map(
        {
            "inner": [
                {"kind": "FunctionDecl", "mangledName": "__Z1fv", "constexpr": True},
                {
                    "kind": "FunctionDecl",
                    "mangledName": "__Zfake",
                    "constexpr": True,
                    "inner": [{"kind": "AsmLabelAttr"}],
                },
            ]
        },
        constexpr=values,
    )
    semantics = CastxmlClangSemantics(constexpr=values)

    def read(name, target):
        fact = semantics.function_constexpr(
            Element("Function", mangled=name, inline="1"), target, None
        )
        return fact.value if fact is not None else None

    assert read("_Z1fv", "x86_64-apple-darwin") is True
    assert read("_Z1fv", "x86_64-linux-gnu") is None
    assert read("__Zfake", "x86_64-apple-darwin") is True
    assert read("_Zfake", "x86_64-apple-darwin") is None
