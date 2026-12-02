"""Real compiler and graph observations for ordered conditional arms."""

import json
import platform
import shutil

import pytest

from abicheck.serialization import load_snapshot
from abiforge.model.conditional_branches import ALTERNATE, FIRST, header
from abiforge.run.single_factors import run
from formal.experiments.conditional_branches import replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("standard", ["c++20", "c++23"])
def test_ordered_macro_arms_preserve_the_frozen_client_and_graph(tmp_path, standard):
    if platform.system() != "Linux" or any(
        shutil.which(tool) is None for tool in ("g++", "clang++")
    ):
        pytest.skip("requires Linux with GCC and Clang")
    rows = list(replay(tmp_path, standard, reduced=True))
    assert len(rows) == 12
    assert {
        (row["old"], row["new"], row["alternate"]) for row in rows if row["attributed"]
    } == {(0, 1, 0), (1, 0, 1)}
    assert all(len(row["old_guards"]) == (1 if row["first"] else 2) for row in rows)


@pytest.mark.integration
def test_dump_records_the_failed_preceding_guard_in_the_graph(tmp_path):
    if platform.system() != "Linux" or any(
        shutil.which(tool) is None for tool in ("g++", "clang", "clang++")
    ):
        pytest.skip("requires Linux with GCC and Clang")
    api = tmp_path / "api.hpp"
    # Both macro names are known by the end of preprocessing. These
    # definitions follow the branch whose decision the graph records.
    api.write_text(
        header("c++23", inverted=False)
        + f"\n#undef {FIRST}\n#define {FIRST} 1\n#undef {ALTERNATE}\n#define {ALTERNATE} 1\n"
    )
    provider = tmp_path / "provider.cpp"
    provider.write_text('#include "api.hpp"\nint branch_api() { return arm; }\n')
    flags = [
        "g++",
        "-std=c++23",
        f"-D{ALTERNATE}=1",
        "-fPIC",
        "-c",
        str(provider),
        "-o",
        "provider.o",
    ]
    run(flags, tmp_path)
    run(["g++", "-shared", "provider.o", "-o", "libprobe.so"], tmp_path)
    commands = tmp_path / "compile_commands.json"
    commands.write_text(
        json.dumps(
            [{"directory": str(tmp_path), "file": str(provider), "arguments": flags}]
        )
    )
    report = tmp_path / "snapshot.json"
    run(
        abicheck_command(
            "dump",
            tmp_path / "libprobe.so",
            "-H",
            api,
            "--sources",
            tmp_path,
            "--build-info",
            commands,
            "--depth",
            "source",
            "--set",
            "compile.frontend=clang",
            "-o",
            report,
        ),
        tmp_path,
    )
    pack = load_snapshot(report).build_source
    assert pack is not None and pack.source_graph is not None
    assert {
        (edge.src, edge.attrs["negated"])
        for edge in pack.source_graph.edges
        if edge.kind == "MACRO_CONTROLS_DECL" and edge.dst == "decl://branch_api"
    } == {(f"macro://{FIRST}", True), (f"macro://{ALTERNATE}", False)}
