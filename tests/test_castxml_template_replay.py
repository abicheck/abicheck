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


@pytest.mark.integration
@_tools
def test_replay_concrete_values_overloads_and_warm_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
    from abicheck.serialization import save_snapshot

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(template_instances, "_MAX_ATTEMPTS", 0)
    header = tmp_path / "api.hpp"
    client = tmp_path / "client.cpp"
    client.write_text(
        '#include "api.hpp"\nstatic_assert(Box<91>::value()==1); int use(){Box<91> b; b.f(1); return slot<91>+run<91>(1);}'
    )
    old = None
    for index in range(2):
        header.write_text(
            "template<int N> struct Box {"
            + (
                "int a,b; void f(int){} void f(double){}"
                if index == 0
                else "int b,a; void f(double){} void f(int)=delete;"
            )
            + f"static constexpr int value(){{return {index + 1};}}"
            + "static constexpr int unavailable();"
            + "private: void ignored() "
            + ("{}" if index == 0 else "=delete;")
            + "};\n"
            + "template<int N> inline constexpr int slot=N+"
            + str(index + 1)
            + ";\n"
            + "template<int N> int run(int n) "
            + ("noexcept" if not index else "")
            + " {return n;} template<int N> int run(int*){return 0;}"
        )
        snapshots = []
        for _ in range(2):
            snap = AbiSnapshot(library="lib", version=str(index))
            result = replay_template_uses(
                snap,
                [header],
                compiler="g++",
                flags=("-std=c++20",),
                consumers=[client] if not index else [],
                previous=old,
            )
            assert set(result.confirmed) == {"Box<91>", "slot<91>", "run<91>"}
            assert not result.failed_units and not result.unresolved
            assert not snap.declarations.functions and not snap.declarations.variables
            path = tmp_path / f"{index}.json"
            save_snapshot(snap, path)
            snapshots.append(load_snapshot(path))
        assert (
            snapshots[0].castxml_source_contracts
            == snapshots[1].castxml_source_contracts
        )
        if index == 0:
            old = snapshots[0]
    assert old is not None
    changes = diff_castxml_source_contracts(old, snapshots[0])
    findings = {(c.kind.name, c.symbol): c for c in changes}
    assert set(findings) == {
        ("TYPE_FIELD_OFFSET_CHANGED", "Box<91>::a"),
        ("TYPE_FIELD_OFFSET_CHANGED", "Box<91>::b"),
        ("FUNC_DELETED", "Box<91>::f(int)"),
        ("FUNC_NOEXCEPT_REMOVED", "run<91>"),
        ("CONSTANT_CHANGED", "slot<91>"),
        ("CONSTEXPR_VALUE_CHANGED", "Box<91>::value()"),
    }
    value = findings["CONSTANT_CHANGED", "slot<91>"]
    assert (value.old_value, value.new_value) == ("92", "93")


@pytest.mark.integration
@_tools
def test_replay_does_not_remove_members_on_failed_specialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    header = tmp_path / "api.hpp"
    header.write_text("template<int N> struct Box {int a; void f(){};};")
    old = AbiSnapshot(library="lib", version="1")
    new = AbiSnapshot(library="lib", version="2")
    replay_template_uses(
        old, [header], specializations=["Box<99>"], flags=("-std=c++20",)
    )
    header.write_text("template<int N> requires(N<50) struct Box {int a;};")
    coverage = replay_template_uses(new, [header], previous=old, flags=("-std=c++20",))
    assert "Box<99>" in coverage.unresolved
    assert (new.dump_provenance or {}).get("extraction_limitations")
    assert not any(
        "Box<99>" in change.symbol for change in diff_castxml_source_contracts(old, new)
    )


@pytest.mark.parametrize("missing", [None, "invalid", "[]", '{"record":{"size":null}}'])
def test_unobserved_replay_has_no_removal_semantics(missing: str | None) -> None:
    from abicheck.compare.template_replay import replay_changes

    rows = {"A<int>": '{"record":{"size":"32"},"field n":{"access":"public"}}'}
    other = {"A<int>": missing} if missing is not None else {}
    assert not list(replay_changes(rows, other))
    assert not list(replay_changes(other, rows))


def test_replay_selector_rejects_ambiguous_or_unsafe_signatures() -> None:
    hint = "@call|f<int>|int|int"
    assert template_instances._selectors((hint,)) == {"f<int>": "int (*)(int)"}
    assert not template_instances._selectors((hint, hint + " *"))
    assert not template_instances._selectors((hint + "); #include <x>",))
    assert not template_instances._selectors(("@call|f<int>|int); bad()|int",))
