"""Compare pack-selected method returns and deliberate ELF symbol replacement."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pack_index_method_replacements import (
    KINDS,
    TARGETS,
    State,
    check_consumer,
    compile_release,
    concrete_return,
    expected_findings,
    replay,
)
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import (
    require_modern_clang,
    require_pack_index_standard,
)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_pack_index_method_replacement_schedule(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_pack_index_standard(tmp_path, backend, monkeypatch)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend)
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_pack_index_method_replacements_live_and_saved(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialect = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={dialect}"
    states = {
        "old": State(0, 0),
        "return": State(1, 0),
        "qualifier": State(0, 1),
        "both": State(1, 1),
        "spelling": State(0, 0, 1),
    }
    roots = {label: tmp_path / label for label in states}
    symbols = {}
    for label, state in states.items():
        root = roots[label]
        snapshot, exports, imported = compile_release(
            root, "clang++", flag, backend, state
        )
        symbols[label] = exports, imported
        save_snapshot(snapshot, root / "snapshot.json")

    old = roots["old"]
    old_exports, old_import = symbols["old"]
    for label in ("return", "qualifier", "both", "spelling"):
        state = states[label]
        new = roots[label]
        new_exports, _ = symbols[label]
        # Relink the exact frozen consumer object against the replacement.
        # The test observes symbol resolution without calling through a changed return type.
        linked = subprocess.run(
            [
                "clang++",
                "-shared",
                "-Wl,--no-undefined",
                "-o",
                new / "consumer.so",
                old / "client.o",
                new / "libprobe.so",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert (linked.returncode == 0) == (old_import in new_exports), linked.stderr
        if state.qualified:
            assert (
                old_import in linked.stderr or "api::Target::probe() &" in linked.stderr
            )
        expected = expected_findings(
            states["old"], state, old_exports, new_exports, old_import
        )
        live = [
            old / "libprobe.so",
            new / "libprobe.so",
            "-H",
            f"old={old / 'api.hpp'}",
            "-H",
            f"new={new / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            f"compile.std={dialect}",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [old / "snapshot.json", new / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = tmp_path / f"report-{label}-{route}.json"
            result = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == (4 if expected else 0), result.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert (report["verdict"] == "BREAKING") == bool(expected)
            findings = {
                (row["kind"].upper(), row["symbol"]): row
                for row in report["changes"]
                if row["kind"].upper() in KINDS
            }
            assert findings.keys() == expected
            if state.qualified:
                ref = findings["FUNC_REF_QUAL_CHANGED", old_import]
                cv = findings["FUNC_CV_CHANGED", old_import]
                assert (ref["old_value"], ref["new_value"]) == (
                    TARGETS[0].qualifiers,
                    "&&",
                )
                assert cv["new_value"] == "const=True volatile=False"
            elif state.index:
                changed = findings["FUNC_RETURN_CHANGED", old_import]
                assert changed["old_value"] == concrete_return(states["old"])
                assert changed["new_value"] == concrete_return(state)
                check_consumer(new, "clang++", flag, state, changed["new_value"])


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_qualifier_replacement_distinguishes_template_variadic_and_pure_peers(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old_source = """
struct Variadic { int probe(int, ...) &; };
struct KeepVariadic { int probe(int, ...) &; };
struct Pure { virtual int probe() &; };
template<class T> struct A { int probe() & { return 23; } };
template struct A<int>;
"""
    old_definitions = """
int Variadic::probe(int, ...) & { return 23; }
int KeepVariadic::probe(int, ...) & { return 23; }
int Pure::probe() & { return 23; }
"""
    new_source = """
struct Variadic { int probe(int) const &&; };
struct KeepVariadic { int probe(int, ...) const &&; };
struct Pure { virtual int probe() & = 0; int probe() const &&; };
struct AIiE { int probe() const &&; };
"""
    new_definitions = """
int Variadic::probe(int) const && { return 23; }
int KeepVariadic::probe(int, ...) const && { return 23; }
int Pure::probe() const && { return 23; }
int AIiE::probe() const && { return 23; }
"""
    snapshots = []
    for side, header, definitions in (
        ("old", old_source, old_definitions),
        ("new", new_source, new_definitions),
    ):
        root = tmp_path / side
        root.mkdir()
        api = root / "api.hpp"
        api.write_text(header, encoding="utf-8")
        library = root / "libprobe.so"
        run(
            [
                "clang++",
                "-std=c++17",
                "-shared",
                "-fPIC",
                "-s",
                "-x",
                "c++",
                "-",
                "-o",
                library,
            ],
            root,
            '#include "api.hpp"\n' + definitions,
        )
        snapshots.append(
            inspect(library, api, backend, ["-std=c++17"], castxml_compiler="clang++")
        )
    changes = compare(*snapshots).changes
    assert {
        (change.kind.name, change.symbol)
        for change in changes
        if change.kind.name
        in {"FUNC_CV_CHANGED", "FUNC_REF_QUAL_CHANGED", "FUNC_VIRTUAL_BECAME_PURE"}
    } == {
        ("FUNC_CV_CHANGED", "_ZNR12KeepVariadic5probeEiz"),
        ("FUNC_REF_QUAL_CHANGED", "_ZNR12KeepVariadic5probeEiz"),
        ("FUNC_VIRTUAL_BECAME_PURE", "_ZNR4Pure5probeEv"),
    }
