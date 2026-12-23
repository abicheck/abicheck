# SPDX-License-Identifier: Apache-2.0
"""Known template arguments survive failed neighbors, cache hits and snapshot IO."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker import compare
from abicheck.extract.headers.castxml import template_instances
from abicheck.model import AbiSnapshot
from abicheck.model.dwarf_facts import DwarfMetadata, StructLayout
from abicheck.serialization import load_snapshot
from abicheck.workflows.dump.template_replay import replay_template_uses, snapshot_uses


def test_nested_names_and_unsafe_text() -> None:
    assert template_instances.template_names("void f(api::A<B<12>, long> const&)") == {
        "api::A<B<12>, long>",
        "B<12>",
    }
    assert not template_instances._safe('A<int>);\n#include "api.h"\n//')
    assert not template_instances._safe("A<run()>")
    assert template_instances._safe("api::A<B<12>, long *>")


def test_normalized_debug_record_supplies_arguments() -> None:
    debug = DwarfMetadata(structs={"Box<879>": StructLayout("Box<879>", 4)})
    assert snapshot_uses(AbiSnapshot(library="lib", version="1", dwarf=debug)) == {
        "Box<879>"
    }


_tools = pytest.mark.skipif(
    sys.platform != "linux" or not all(shutil.which(t) for t in ("g++", "castxml")),
    reason="Linux, CastXML and g++ required",
)


@pytest.mark.integration
@_tools
def test_all_observed_requests_are_independent_of_sampling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(template_instances, "_MAX_ATTEMPTS", 0)
    header = tmp_path / "api.hpp"
    header.write_text("template<int N> requires(N>0) struct Box {int x;};")
    names = [f"Box<{n}>" for n in range(1, 70)]
    for requests in (names + ["Box<0>"], names + ["Box<0>"], ["Box<77>"]):
        snap = AbiSnapshot(library="lib", version="1")
        result = replay_template_uses(
            snap, [header], specializations=iter(requests), flags=("-std=c++20",)
        )
        assert set(result.confirmed) == set(requests) - {"Box<0>"}
        assert set(result.unresolved) == set(requests) & {"Box<0>"}
        assert bool((snap.dump_provenance or {}).get("extraction_limitations")) == bool(
            result.unresolved
        )


@pytest.mark.integration
@_tools
def test_exported_parameter_and_incomplete_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.extract.headers.castxml.backend import castxml_dump

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(template_instances, "_MAX_ATTEMPTS", 0)
    header = tmp_path / "api.hpp"
    header.write_text("template<int N> struct Box {int x;}; void read(Box<761>);")
    for symbols, expected in [
        (frozenset({"_Z4take3BoxILi872EE"}), {"Box<761>", "Box<872>"}),
        (frozenset(), {"Box<761>"}),
    ]:
        root = castxml_dump(
            [header], [], compiler="g++", lang="c++", exported_symbols=symbols
        )
        assert {
            e.get("name") for e in root.iterfind("AbicheckTemplateInstance")
        } == expected


@pytest.mark.integration
@_tools
def test_cli_replay_compilation_database_and_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.cli import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    header = tmp_path / "api.hpp"
    prefix = "template<int N> requires(N>500) struct Box {"
    header.write_text(prefix + "int n;};")
    client = tmp_path / "client.cpp"
    client.write_text('#include "api.hpp"\nBox<ARG> box{1};')
    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                dict(
                    file="client.cpp",
                    directory=str(tmp_path),
                    arguments=["g++", "-std=c++20", "-DARG=789", "-c", "client.cpp"],
                )
            ]
        )
    )
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", "lib.so"],
        input='extern "C" int api(){return 1;}',
        text=True,
        check=True,
    )
    for option, path, output in [
        ("--template-use", str(db), "a.json"),
        ("--template-baseline", "a.json", "b.json"),
    ]:
        result = CliRunner().invoke(
            main, ["dump", "lib.so", "-H", "api.hpp", "-o", output, option, path]
        )
        assert result.exit_code == 0, (result.output, result.exception)
        assert "1 confirmed, 0 unresolved" in result.output
        header.write_text(prefix + "Box()=default; int n;};")
    for path in ("a.json", "b.json"):
        reasons = (load_snapshot(path).dump_provenance or {}).get(
            "extraction_limitations", []
        )
        assert not any("could not instantiate" in reason for reason in reasons)
    result = compare(load_snapshot("a.json"), load_snapshot("b.json"))
    assert result.verdict.name == "API_BREAK"
    assert any(
        change.symbol == "Box<789>" and change.kind.name == "TYPE_AGGREGATE_LOST"
        for change in result.changes
    )
