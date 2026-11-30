"""Public constexpr is a source contract even without an exported symbol."""

import json
import shutil

import pytest

from abicheck.model import AbiSnapshot, Fact, Function
from abicheck.serialization import snapshot_from_dict, snapshot_to_json
from abiforge.run.single_factors import answer, inspect, run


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
    assert ("FUNC_CONSTEXPR_REMOVED", "_Z1fi") in answer(*snapshots)["findings"]
    assert ("FUNC_CONSTEXPR_REMOVED", "_Z1fd") not in answer(*snapshots)["findings"]
    assert answer(*snapshots)["verdict"] == "API_BREAK"
    assert answer(*reversed(snapshots))["verdict"] == "NO_CHANGE"


@pytest.mark.parametrize("old,new", [(None, False), (True, None)])
def test_missing_constexpr_evidence_survives_storage(old, new):
    def snap(value):
        fn = Function(
            name="f",
            mangled="_Z1fv",
            return_type="int",
            in_public_contract_fact=Fact.present(True),
            constexpr_function_fact=None if value is None else Fact.present(value),
        )
        return snapshot_from_dict(
            json.loads(
                snapshot_to_json(
                    AbiSnapshot(library="probe", version="1", functions=[fn])
                )
            )
        )

    assert not answer(snap(old), snap(new))["findings"]
