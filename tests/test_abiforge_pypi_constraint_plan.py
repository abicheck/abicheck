# SPDX-License-Identifier: Apache-2.0
"""PyPI planning retains wheel variants and distinguishes inventory from scans."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from zipfile import ZipFile

import pytest

from abicheck.model import AbiSnapshot
from abicheck.model.concept_constraint import (
    ASSERTION_KEY_PREFIX,
    NATIVE_TEXT_CONSTRAINTS,
)
from abicheck.serialization import load_snapshot
from abiforge.checkers.abicheck_cli import ABICHECK
from abiforge.checkers.constraint_snapshot import compare_constraint_snapshots
from abiforge.checkers.tools import Step, run_tool
from abiforge.run.pypi_constraint_coverage import coverage_gate_passes
from abiforge.run.pypi_constraint_plan import (
    Wheel,
    constraint_hint,
    cxx_constraint_entries,
    make_plan,
    recorded_pairs,
    wheel_pairs,
)
from abiforge.run.pypi_constraint_probe import (
    _compare_batch,
    _compare_compiled_headers,
    _entry_batches,
    main as probe,
)
from abiforge.run.pypi_constraint_summary import Scope, summarize


def test_module_interfaces_get_standalone_snapshot_batches() -> None:
    entries = ["include/a.h", "include/x.cppm", "include/b.h", "include/y.ixx"]
    assert _entry_batches(entries, None) == [
        ["include/a.h", "include/b.h"],
        ["include/x.cppm"],
        ["include/y.ixx"],
    ]


def test_constraint_scope_retains_cpp_entries_from_mixed_include_tree() -> None:
    entries = [
        "include/oneapi/device_array",
        "include/public.cppm",
        "include/body.inc",
        "include/.clang-format",
        "include/multiarray_api.txt",
        "include/mkl.fi",
        "include/mkl_blas.f90",
        "include/mkl_blas.mod",
    ]
    selected, inventory = cxx_constraint_entries(entries)
    assert selected == entries[:3]
    assert inventory == {
        "include/.clang-format": "format_configuration",
        "include/multiarray_api.txt": "text_document",
        "include/mkl.fi": "fortran_include",
        "include/mkl_blas.f90": "fortran_source",
        "include/mkl_blas.mod": "fortran_module",
    }
    assert coverage_gate_passes(
        {"status": "changed_headers", "probe_status": "no_cxx_entries"},
        {"status": "no_selected_entries", "selection": "all_changed"},
    )


@pytest.mark.integration
def test_split_ast_batches_recovers_conflicting_header_contexts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires Clang")
    artifacts = {}
    for version in (1, 2):
        name = f"contexts-{version}-py3-none-any.whl"
        wheel = tmp_path / name
        with ZipFile(wheel, "w") as archive:
            for letter in ("a", "b"):
                archive.writestr(
                    f"include/{letter}.hpp",
                    "#ifdef SHARED_CONTEXT\n#error conflicting context\n#endif\n"
                    "#define SHARED_CONTEXT\n"
                    f"template<int N> struct {letter} {{ static_assert(N < {version}); }};\n",
                )
                if version == 2:
                    archive.writestr(
                        f"include/new_{letter}.hpp",
                        "#ifdef NEW_CONTEXT\n#error conflicting context\n#endif\n"
                        "#define NEW_CONTEXT\n"
                        f"template<int N> struct new_{letter} {{ static_assert(N > 1); }};\n",
                    )
        artifacts[str(version)] = [
            {
                "filename": name,
                "url": f"https://files.pythonhosted.org/{name}",
                "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
            }
        ]
    pairs = wheel_pairs(
        {"projects": {"contexts": {"tags": {"py3-none-any": artifacts}}}}, set()
    )
    (row,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps(row) + "\n", encoding="utf-8")
    out = tmp_path / "results"
    progress = []
    summaries = []

    def record_prior_progress(argv, log, *, timeout, env=None):
        if log.name.startswith("dump-"):
            (checkpoint,) = out.glob("pairs/*/receipt.json")
            receipt = json.loads(checkpoint.read_bytes())
            if receipt["checkpoint_status"] == "ast_in_progress":
                (summary,) = summarize(
                    plan,
                    [checkpoint],
                    Scope("any", "cpu", "default", "c++", "c++20"),
                    set(),
                )
                assert summary["status"] == "partial"
                assert (
                    summary["covered"]
                    == receipt["constraint_coverage"]["covered_count"]
                )
                progress.append(receipt["constraint_coverage"]["entries"])
                summaries.append(summary)
        return run_tool(argv, log, timeout=timeout, env=env)

    monkeypatch.setattr(
        "abiforge.run.pypi_constraint_probe.run_tool", record_prior_progress
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            str(plan),
            "--wheel-dir",
            str(tmp_path),
            "--out",
            str(out),
            "--platform",
            "any",
            "--frontend",
            "cpu",
            "--compiler",
            clang,
            "--all-changed",
            "--compare-constraints",
            "--constraint-report-only",
            "--capture-one-sided-constraints",
            "--split-failed-batches",
            "--require-complete",
        ],
    )

    assert probe() == 0
    assert {len(entries) for entries in progress} == {1, 2, 3}
    assert {
        "include/a.hpp": "compared",
        "include/b.hpp": "compared",
        "include/new_a.hpp": "captured_new",
    } in progress
    result = json.loads((out / "receipts.jsonl").read_bytes())
    assert result["constraint_coverage"]["entries"] == {
        "include/a.hpp": "compared",
        "include/b.hpp": "compared",
        "include/new_a.hpp": "captured_new",
        "include/new_b.hpp": "captured_new",
    }
    comparisons = result["constraint_comparison"]["batches"]
    assert [[f["kind"] for f in b["constraint_findings"]] for b in comparisons] == [
        ["static_assert_changed"],
        ["static_assert_changed"],
    ]
    (failed_pair,) = out.glob("comparisons/*/batch-0001/receipt.json")
    (failed_capture,) = out.glob("one-sided/*/new/batch-0001/receipt.json")
    assert all(
        json.loads(parent.read_bytes())["status"]
        in {"dump_failed", "constraint_evidence_partial"}
        for parent in (failed_pair, failed_capture)
    )

    summary_path = tmp_path / "partial.jsonl"
    summary_path.write_text(json.dumps(summaries[-1]) + "\n", encoding="utf-8")
    retry = tmp_path / "retry"
    retry_argv = [
        str(retry) if arg == str(out) else arg
        for arg in sys.argv
        if arg != "--all-changed"
    ]
    monkeypatch.setattr(sys, "argv", [*retry_argv, "--retry-from", str(summary_path)])
    assert probe() == 0
    retry_result = json.loads((retry / "receipts.jsonl").read_bytes())
    assert retry_result["constraint_coverage"]["entries"] == {
        "include/new_b.hpp": "captured_new",
    }
    invalid_summary = {
        **summaries[-1],
        "old": {**summaries[-1]["old"], "sha256": "0" * 64},
    }
    summary_path.write_text(json.dumps(invalid_summary) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit) as rejected:
        probe()
    assert rejected.value.code == 2

    (complete,) = summarize(
        plan,
        [out / "receipts.jsonl"],
        Scope("any", "cpu", "default", "c++", "c++20"),
        set(),
    )
    summary_path.write_text(json.dumps(complete) + "\n", encoding="utf-8")
    noop = tmp_path / "noop"
    noop_argv = [str(noop) if arg == str(retry) else arg for arg in sys.argv]
    monkeypatch.setattr(sys, "argv", noop_argv)
    assert probe() == 0
    assert not noop.exists()


@pytest.mark.parametrize(
    ("inventory", "selection", "status", "expected"),
    [
        ("changed_headers", "all_changed", "complete", True),
        ("changed_headers", "all_changed", "no_selected_entries", False),
        ("inventory_unavailable", "all_changed", "no_selected_entries", False),
        ("header_metadata_equal", "all_changed", "no_selected_entries", True),
        ("no_header_members", "all_changed", "no_selected_entries", True),
        ("no_header_members", "explicit", "no_selected_entries", False),
    ],
)
def test_constraint_gate_requires_evidence_for_selected_entries(
    inventory: str, selection: str, status: str, expected: bool
) -> None:
    assert (
        coverage_gate_passes(
            {"status": inventory},
            {
                "selection": selection,
                "status": status,
            },
        )
        is expected
    )


def _wheel(directory: Path, version: str, *, limit: int) -> dict[str, str]:
    stem = f"sdk-{version}"
    wheel = directory / f"{stem}-py2.py3-none-win_amd64.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr(
            f"{stem}.data/data/Library/include/api",
            f"template<int N> requires (N < {limit}) struct X {{}};",
        )
        archive.writestr(f"{stem}.data/data/Library/include/base.h", "// requires docs")
    return {
        "filename": wheel.name,
        "url": f"https://files.pythonhosted.org/{wheel.name}",
        "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
    }


def test_plan_reuses_one_pair_across_tags_and_discloses_scan(tmp_path: Path) -> None:
    old = _wheel(tmp_path, "2", limit=10)
    new = _wheel(tmp_path, "10", limit=20)
    releases = {"10": [new], "2": [old]}
    pairs = wheel_pairs(
        {
            "projects": {
                "sdk": {
                    "tags": {
                        "py2-none-win_amd64": releases,
                        "py3-none-win_amd64": releases,
                    }
                }
            }
        },
        set(),
    )
    (pair,) = pairs
    assert pair.old.filename == old["filename"]
    assert pair.tags == ["py2-none-win_amd64", "py3-none-win_amd64"]
    (row,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    assert row["status"] == "changed_headers"
    assert row["old_headers"] == row["new_headers"] == 2
    assert row["candidate_headers"] == {
        ".data/data/Library/include/api": {
            "old": "constraint_spelling",
            "new": "constraint_spelling",
        }
    }
    archived = json.dumps(
        {
            "project": "sdk",
            "tags": pair.tags,
            "old": old["filename"],
            "new": new["filename"],
            "wheel_urls": {"old": old["url"], "new": new["url"]},
            "wheel_sha256": {"old": old["sha256"], "new": new["sha256"]},
        }
    )
    assert recorded_pairs([archived], {"sdk"}) == pairs
    assert recorded_pairs([archived], {"another-project"}) == []
    # Local content cannot silently replace the archived version in a rerun.
    (tmp_path / old["filename"]).write_bytes(b"changed package")
    (failed,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    assert failed["status"] == "inventory_unavailable"
    assert "hash differs" in failed["errors"]["old"]


def test_comments_and_diagnostics_do_not_create_constraint_candidates() -> None:
    assert not constraint_hint(
        '/* static_assert */ // requires\nconst char *s = "requires";'
    )
    assert constraint_hint('_Static_assert(sizeof(int) >= 2, "width");')
    assert constraint_hint("void fn() requires C<T>;")


def test_compiler_timeout_preserves_partial_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = ["clang++", "api.hpp"]

    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1, stderr=b"error: missing sdk header\n")

    monkeypatch.setattr("abiforge.checkers.tools.run_bounded", time_out)
    log = tmp_path / "compiler.log"
    step = run_tool(argv, log, timeout=1)
    assert step.timed_out and step.exit is None
    assert step.stderr_tail == "error: missing sdk header\n"
    assert log.with_suffix(".log.stderr").read_text() == step.stderr_tail


@pytest.mark.skipif(sys.platform != "linux", reason="checks Linux process state")
@pytest.mark.parametrize("detached", [False, True])
def test_compiler_timeout_terminates_driver_child(
    tmp_path: Path, detached: bool
) -> None:
    pidfile = tmp_path / "child.pid"
    spawn = (
        "from abicheck.deadline import install_sigterm_cleanup, supervised_popen\n"
        "install_sigterm_cleanup()\n"
        "launch = supervised_popen\n"
        if detached
        else "launch = subprocess.Popen\n"
    )
    driver = (
        "import pathlib, subprocess, sys, time\n"
        + spawn
        + "with launch([sys.executable, '-c', 'import time; time.sleep(30)']) as child:\n"
        "    pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n"
        "    time.sleep(30)\n"
    )
    step = run_tool(
        [sys.executable, "-c", driver, str(pidfile)], tmp_path / "driver.log", timeout=8
    )
    assert step.timed_out
    status = Path(f"/proc/{pidfile.read_text()}/stat")
    until = time.monotonic() + 2
    while time.monotonic() < until:
        try:
            if status.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return
        except (FileNotFoundError, ProcessLookupError):
            # Reaped between lookup and read: /proc raises ESRCH, not ENOENT.
            return
        time.sleep(0.01)
    pytest.fail("compiler child survived the driver timeout")


def test_batched_comparison_retains_success_after_failed_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = wheel_pairs(
        {
            "projects": {
                "sdk": {
                    "tags": {
                        "py3-none-win_amd64": {
                            "1": [_wheel(tmp_path, "1", limit=10)],
                            "2": [_wheel(tmp_path, "2", limit=20)],
                        }
                    }
                }
            }
        },
        set(),
    )
    (pair,) = pairs

    def compare_batch(args, sides, locations, entries, out):
        assert out.parent.parent == tmp_path / "comparisons"
        out.mkdir(parents=True)
        return {
            "entries": entries,
            "status": "dump_failed" if entries == ["a.hpp"] else "reported",
        }

    monkeypatch.setattr(
        "abiforge.run.pypi_constraint_probe._compare_batch", compare_batch
    )
    compiled = {"old": {"status": "compiled"}, "new": {"status": "compiled"}}
    result = _compare_compiled_headers(
        argparse.Namespace(out=tmp_path, comparison_batch_size=1),
        {"old": pair.old, "new": pair.new},
        {},
        {
            "a.hpp": compiled,
            "b.hpp": compiled,
            "c.hpp": {"old": {"status": "entry_absent"}},
        },
    )
    assert result["status"] == "partial"
    assert result["excluded_entries"] == ["c.hpp"]
    assert result["batches"] == [
        {"entries": ["a.hpp"], "status": "dump_failed"},
        {"entries": ["b.hpp"], "status": "reported"},
    ]
    assert [
        json.loads(path.read_bytes())
        for path in sorted((tmp_path / "comparisons").glob("*/batch-*/receipt.json"))
    ] == result["batches"]


@pytest.mark.parametrize(
    ("new_table", "status"),
    [
        (None, "constraint_evidence_unavailable"),
        ({NATIVE_TEXT_CONSTRAINTS: "1"}, "constraint_evidence_incomparable"),
    ],
)
def test_compact_report_requires_compatible_constraint_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    new_table: dict[str, str] | None,
    status: str,
) -> None:
    snapshots = {
        "old": AbiSnapshot("sdk", "1", from_headers=True, cxx_concept_constraints={}),
        "new": AbiSnapshot(
            "sdk", "2", from_headers=True, cxx_concept_constraints=new_table
        ),
    }
    monkeypatch.setattr(
        "abiforge.checkers.constraint_snapshot.load_snapshot", snapshots.__getitem__
    )
    report = tmp_path / "constraints.json"
    assert compare_constraint_snapshots("old", "new", report)["status"] == status
    assert not report.exists()


@pytest.mark.parametrize(
    ("old_coverage", "new_coverage", "dropped"),
    [
        ({"header_parse_excluded": '["first.h"]'}, {}, {"old": ["first.h"]}),
        (
            {"header_parse_excluded": '["first.h"]'},
            {"unparseable_headers_excluded": '["second.h"]'},
            {"old": ["first.h"], "new": ["second.h"]},
        ),
        (
            {"header_parse_excluded": '["same.h"]'},
            {"unparseable_headers_excluded": '["same.h"]'},
            {"old": ["same.h"], "new": ["same.h"]},
        ),
    ],
)
def test_compact_report_discloses_headers_dropped_during_ast_capture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    old_coverage: dict[str, str],
    new_coverage: dict[str, str],
    dropped: dict[str, list[str]],
) -> None:
    snapshots = {
        side: AbiSnapshot(
            "sdk",
            side,
            from_headers=True,
            cxx_concept_constraints={},
            ast_toolchain=coverage,
        )
        for side, coverage in (("old", old_coverage), ("new", new_coverage))
    }
    monkeypatch.setattr(
        "abiforge.checkers.constraint_snapshot.load_snapshot", snapshots.__getitem__
    )
    report = tmp_path / "constraints.json"
    assert compare_constraint_snapshots("old", "new", report) == {
        "status": "constraint_evidence_partial",
        "dropped_headers": dropped,
    }
    assert not report.exists()


def test_timed_out_dumps_release_compiler_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sides = {
        side: Wheel(**_wheel(tmp_path, side, limit=limit))
        for side, limit in (("old", 10), ("new", 20))
    }
    locations = {wheel: (tmp_path / side, []) for side, wheel in sides.items()}
    scratch_dirs = []

    def timeout(argv, log, *, timeout, env):
        scratch = Path(env["TMPDIR"])
        (scratch / "abicheck-l2-ast.json").touch()
        scratch_dirs.append(scratch)
        return Step(argv, None, timeout, timed_out=True)

    monkeypatch.setattr("abiforge.run.pypi_constraint_probe.run_tool", timeout)
    args = argparse.Namespace(
        frontend="cpu",
        compiler="clang++",
        compiler_option=[],
        language="c++",
        standard="c++20",
        comparison_timeout=1,
        constraint_report_only=True,
        timeout=1,
        include=[],
    )
    result = _compare_batch(args, sides, locations, ["api.hpp"], tmp_path / "batch")
    assert result["status"] == "dump_failed"
    assert len(set(scratch_dirs)) == 2
    assert not any(path.exists() for path in scratch_dirs)


def test_probe_materializes_selected_header_and_records_both_compilations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = _wheel(tmp_path, "2", limit=10)
    new = _wheel(tmp_path, "10", limit=20)
    pairs = wheel_pairs(
        {
            "projects": {
                "sdk": {"tags": {"py3-none-win_amd64": {"2": [old], "10": [new]}}}
            }
        },
        set(),
    )
    (row,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps(row) + "\n")
    witness = tmp_path / "compiler.py"
    witness.write_text(
        "from pathlib import Path\n"
        "import sys\n"
        "if '--version' in sys.argv:\n"
        "    print('Clang test witness')\n"
        "    raise SystemExit(0)\n"
        "assert '--target=x86_64-pc-windows-msvc' in sys.argv\n"
        "header = Path(sys.argv[sys.argv.index('-include') + 1])\n"
        "assert Path(sys.argv[-1]).read_bytes() == b''\n"
        "assert str(header.parent) in sys.argv\n"
        "raise SystemExit(0 if 'N < 20' in header.read_text() else 1)\n"
    )
    output = tmp_path / "results"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            str(plan),
            "--wheel-dir",
            str(tmp_path),
            "--out",
            str(output),
            "--platform",
            "win_amd64",
            "--frontend",
            "cpu",
            "--compiler",
            sys.executable,
        ],
    )

    def use_witness(argv: list[str], log: Path, *, timeout: float) -> Step:
        return run_tool([argv[0], str(witness), *argv[1:]], log, timeout=timeout)

    monkeypatch.setattr("abiforge.run.pypi_constraint_probe.run_tool", use_witness)
    assert probe() == 0
    receipt = json.loads((output / "receipts.jsonl").read_text())
    old_probe, new_probe = (
        receipt["probes"][".data/data/Library/include/api"][side]
        for side in ("old", "new")
    )
    assert old_probe["status"] == "compiler_rejected"
    assert new_probe["status"] == "compiled"
    assert receipt["probe_compiler"]["version"] == "Clang test witness"

    row["candidate_headers"] = {}
    plan.write_text(json.dumps(row) + "\n")
    assert probe() == 0
    assert json.loads((output / "receipts.jsonl").read_text())["probes"] == {}
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--all-changed"])
    assert probe() == 0
    receipt = json.loads((output / "receipts.jsonl").read_text())
    assert (
        receipt["probes"][".data/data/Library/include/api"]["new"]["status"]
        == "compiled"
    )


@pytest.mark.integration
def test_one_sided_capture_requires_wheel_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires Clang")
    artifacts = {}
    for version, member in (("1", "removed"), ("2", "added")):
        stem = f"example-{version}"
        filename = f"{stem}-py3-none-any.whl"
        path = tmp_path / filename
        with ZipFile(path, "w") as archive:
            archive.writestr(
                f"{stem}.data/data/lib/clang/23/include/stdint.h",
                "#error wheel resource headers must not shadow compiler builtins\n",
            )
            archive.writestr(
                f"include/{member}.hpp",
                f"#pragma once\n"
                f"#include <stdint.h>\n"
                f"#if ABI_TEST_RELEASE != {version}\n#error wrong release config\n#endif\n"
                f"template<int N> struct {member} {{ static_assert(N > 0); }};",
            )
            archive.writestr(
                "include/prelude.hpp",
                '#if __has_include("removed.hpp")\n#include "removed.hpp"\n'
                '#else\n#include "added.hpp"\n#endif\n',
            )
            archive.writestr(
                "include/shared.hpp",
                "#error missing dependency\n" + "#warning trailing diagnostic\n" * 30
                if version == "1"
                else "template<int N> struct Shared { static_assert(N > 1); };",
            )
        artifacts[version] = [
            {
                "filename": filename,
                "url": f"https://files.pythonhosted.org/{filename}",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        ]
    pairs = wheel_pairs(
        {"projects": {"example": {"tags": {"py3-none-any": artifacts}}}}, set()
    )
    (row,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps(row) + "\n", encoding="utf-8")
    out = tmp_path / "results"
    client = tmp_path / "client.cpp"
    client.write_text("static_assert(ABI_TEST_RELEASE == 2);\n", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            str(plan),
            "--out",
            str(out),
            "--wheel-dir",
            str(tmp_path),
            "--platform",
            "any",
            "--frontend",
            "cpu",
            "--compiler",
            clang,
            "--all-changed",
            "--compiler-option=-include",
            "--compiler-option=prelude.hpp",
            "--old-compiler-option=-DABI_TEST_RELEASE=1",
            "--new-compiler-option=-DABI_TEST_RELEASE=2",
            "--consumer",
            str(client),
            "--compare-constraints",
            "--constraint-report-only",
            "--capture-one-sided-constraints",
            "--comparison-batch-size",
            "1",
        ],
    )
    assert probe() == 0
    result = json.loads((out / "receipts.jsonl").read_bytes())
    assert result["consumers"][str(client)]["old"]["status"] == "compiler_rejected"
    assert result["consumers"][str(client)]["new"]["status"] == "compiled"
    assert (
        result["probes"]["include/shared.hpp"]["old"]["status"] == "compiler_rejected"
    )
    assert result["probes"]["include/shared.hpp"]["old"]["primary_diagnostic"] == (
        "error: missing dependency"
    )
    assert (
        "missing dependency"
        not in result["probes"]["include/shared.hpp"]["old"]["stderr_tail"]
    )
    assert result["constraint_comparison"]["status"] == "no_jointly_compiled_headers"
    assert result["constraint_coverage"] == {
        "status": "partial",
        "selection": "all_changed",
        "selected_count": 3,
        "covered_count": 2,
        "entries": {
            "include/added.hpp": "captured_new",
            "include/removed.hpp": "captured_old",
        },
        "pending": ["include/shared.hpp"],
    }
    for side, member in (("old", "removed"), ("new", "added")):
        (captured,) = result["one_sided_constraint_capture"][side]
        assert captured["status"] == "captured"
        assert captured["capture_scope"] == "header_entry_translation_unit"
        assert captured["entries"] == [f"include/{member}.hpp"]
        table = json.loads(Path(captured["report"]).read_bytes())
        assert any(
            key.startswith(ASSERTION_KEY_PREFIX) and member in key for key in table
        )


@pytest.mark.integration
@pytest.mark.parametrize("compact", [False, True])
def test_grouped_comparison_reports_constraints_and_excluded_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compact: bool
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires Clang")
    artifacts = {}
    for version, limit in (("1", 10), ("2", 20)):
        filename = f"example-{version}-py3-none-any.whl"
        wheel = tmp_path / filename
        constrained = "previous" if version == "1" else "introduced"
        with ZipFile(wheel, "w") as archive:
            archive.writestr(
                "include/api.hpp",
                f'#include "included.hpp"\n'
                f"template<int N> struct X {{ static_assert(N < {limit}); }};\n"
                f"template<class T> concept Large = requires {{ requires sizeof(T) > {limit}; }};\n"
                "template<Large T> void consume();\n"
                f"template<Large T> void {constrained}();\n"
                f"template<class T> void unconstrained_{version}();\n",
            )
            archive.writestr("include/included.hpp", "#pragma once\n")
            archive.writestr(
                "include/invalid.hpp", "#error configured dependency missing\n"
            )
        artifacts[version] = [
            {
                "filename": filename,
                "url": f"https://files.pythonhosted.org/{filename}",
                "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
            }
        ]
    pairs = wheel_pairs(
        {"projects": {"example": {"tags": {"py3-none-any": artifacts}}}}, set()
    )
    (row,) = make_plan(pairs, tmp_path, workers=1, scan=True)
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps(row) + "\n", encoding="utf-8")
    client = tmp_path / "client.cpp"
    client.write_text("#include <api.hpp>\nX<15> witness;\n", encoding="utf-8")
    old_client = tmp_path / "old_client.cpp"
    old_client.write_text(
        "#include <api.hpp>\nvoid witness() { consume<char[15]>(); }\n",
        encoding="utf-8",
    )
    control = tmp_path / "control.cpp"
    control.write_text(
        "#include <api.hpp>\nX<1> bounded;\nvoid witness() { consume<char[32]>(); }\n",
        encoding="utf-8",
    )
    output = tmp_path / "results"
    dump_caches = []

    def record_dump_cache(argv, log, *, timeout, env=None):
        if log.name.startswith("dump-"):
            (checkpoint,) = output.glob("pairs/*/receipt.json")
            syntax = json.loads(checkpoint.read_bytes())
            assert syntax["checkpoint_status"] == "syntax_complete"
            assert syntax["probes"]["include/api.hpp"]["old"]["status"] == "compiled"
            assert "constraint_comparison" not in syntax
            if compact:
                assert argv[2] == "abiforge.run._constraint_snapshot"
            else:
                assert tuple(argv[: len(ABICHECK)]) == ABICHECK
            assert env is not None
            assert timeout == 123
            assert float(env["ABICHECK_CLANG_AST_TIMEOUT_SECONDS"]) == timeout
            cache_variable = (
                "LOCALAPPDATA" if sys.platform == "win32" else "XDG_CACHE_HOME"
            )
            cache = Path(env[cache_variable])
            assert cache.is_dir()
            assert all(Path(env[key]) == cache for key in ("TMPDIR", "TEMP", "TMP"))
            (cache / "interrupted-ast.json").touch()
            dump_caches.append(cache)
        return run_tool(argv, log, timeout=timeout, env=env)

    monkeypatch.setattr(
        "abiforge.run.pypi_constraint_probe.run_tool", record_dump_cache
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            str(plan),
            "--wheel-dir",
            str(tmp_path),
            "--out",
            str(output),
            "--platform",
            "any",
            "--frontend",
            "cpu",
            "--compiler",
            clang,
            "--compare-constraints",
            "--record-dependencies",
            *(["--constraint-report-only"] if compact else []),
            *(["--require-complete"] if compact else []),
            "--comparison-timeout",
            "123",
            "--header",
            "include/api.hpp",
            "--header",
            "include/invalid.hpp",
            "--consumer",
            str(client),
            "--consumer",
            str(old_client),
            "--consumer",
            str(control),
        ],
    )
    assert probe() == int(compact)
    receipt = json.loads((output / "receipts.jsonl").read_text(encoding="utf-8"))
    (checkpoint,) = output.glob("pairs/*/receipt.json")
    assert json.loads(checkpoint.read_bytes()) == {
        **receipt,
        "checkpoint_status": "finished",
    }
    comparison = receipt["constraint_comparison"]
    (comparison_checkpoint,) = output.glob("comparisons/*/receipt.json")
    assert json.loads(comparison_checkpoint.read_bytes()) == {
        key: value for key, value in comparison.items() if key != "excluded_entries"
    }
    for source, exits in ((client, [1, 0]), (old_client, [0, 1]), (control, [0, 0])):
        assert [
            receipt["consumers"][str(source)][side]["exit"] for side in ("old", "new")
        ] == exits
    assert comparison["status"] == "reported", comparison
    for side in ("old", "new"):
        dependencies = comparison["dumps"][side]["dependencies"]
        assert dependencies["status"] == "recorded"
        assert dependencies["wheel_entries"] == [
            "include/api.hpp",
            "include/included.hpp",
        ]
    if compact:
        assert comparison["comparison_scope"] == "clang_constraint_tables"
        assert receipt["constraint_coverage"] == {
            "status": "partial",
            "selection": "explicit",
            "selected_count": 2,
            "covered_count": 1,
            "entries": {"include/api.hpp": "compared"},
            "pending": ["include/invalid.hpp"],
        }
        assert "verdict" not in comparison
        report = json.loads(Path(comparison["report"]).read_bytes())
        assert report["constraint_findings"] == comparison["constraint_findings"]
        assert (
            report["constrained_declarations"] == comparison["constrained_declarations"]
        )
        for change, name in (("added", "introduced"), ("removed", "previous")):
            ((key, predicate),) = report["constrained_declarations"][change].items()
            assert key.startswith(f"template {name}(")
            assert predicate.startswith("conj:ref:Large@")
        for side in ("old", "new"):
            (snapshot_path,) = output.glob(f"comparisons/*/{side}.json.zst")
            snapshot = load_snapshot(snapshot_path)
            assert snapshot.cxx_concept_constraints
            assert not snapshot.declarations.functions
            assert not snapshot.declarations.types
    assert comparison["entries"] == ["include/api.hpp"]
    assert comparison["excluded_entries"] == ["include/invalid.hpp"]
    assert (
        "configured dependency missing"
        in receipt["probes"]["include/invalid.hpp"]["old"]["stderr_tail"]
    )
    assert {finding["kind"] for finding in comparison["constraint_findings"]} == {
        "concept_constraint_changed",
        "static_assert_changed",
    }
    assert len(set(dump_caches)) == 2
    assert not any(cache.exists() for cache in dump_caches)
