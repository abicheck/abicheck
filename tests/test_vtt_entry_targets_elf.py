# SPDX-License-Identifier: Apache-2.0
"""A same-size VTT whose entry was retargeted, on real x86-64 ELF.

Reproducer from the standard-space follow-up research (PR #2154): D has a
virtual base; one entry of ``_ZTT1D`` (byte offset 16) is moved from the
construction vtable ``_ZTC1D0_1L + 56`` to ``_ZTV1V + 16``. The VTT keeps its
56 bytes, its exports and the class hierarchy. A client built once against
the original library sees the virtual call made during construction return
20 before and 10 after; on the complete object it returns 30 both times.

Controls move the tables without changing any logical target -- an
unrelated object linked first, ``-Bsymbolic`` (``R_X86_64_64`` becomes
``R_X86_64_RELATIVE``) and ``-z pack-relative-relocs`` (``DT_RELR``) -- and
the old client's results must stay the same with no VTT finding.
"""

from __future__ import annotations

import csv
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.model.elf_facts import VttEntryTarget
from abicheck.workflows.dump.cache.api import _cache_key_for
from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model import (
    sysv_cxx_vtt_lifetime as lifetime,
    sysv_cxx_vtt_nested as nested,
)
from abiforge.model.sysv_cxx_vtt_dispatch import (
    EDITS,
    construction,
    diagnostic_class,
    name as edit_name,
)
from tests._abicheck_subprocess import abicheck_command, abicheck_env
from tests._dump_cache_request import dump_request

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux" or platform.machine() != "x86_64",
        reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
    ),
    pytest.mark.skipif(
        not all(shutil.which(t) for t in ("g++", "readelf", "nm", "strip")),
        reason="needs g++ and binutils",
    ),
]

SRC = Path(__file__).parent / "data" / "vtt_entry_target"
VTT = "_ZTT1D"
ENTRY = 2  # byte offset 16
OLD_TARGET = VttEntryTarget("_ZTC1D0_1L", 56)
NEW_TARGET = VttEntryTarget("_ZTV1V", 16)
FLAGS = ["-std=c++11", "-O0", "-g", "-fPIC"]


def _run(cmd: list[str | Path], **kw) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [str(c) for c in cmd], capture_output=True, text=True, check=False, **kw
    )
    assert proc.returncode == 0, f"{cmd}\n{proc.stdout}\n{proc.stderr}"
    return proc


def _retarget_asm(asm: Path) -> None:
    """Retarget one VTT entry in the assembly, checking the fixture first."""
    text = asm.read_text()
    prefix, table = text.split(f"\n{VTT}:\n")
    entries = table.splitlines()
    assert entries[ENTRY].split() == [".quad", "_ZTC1D0_1L+56"], entries[:8]
    vtable_v = text.split("\n_ZTV1V:\n")[1].splitlines()
    # _ZTV1V + 16 is V's address point: its first slot is V::phase.
    assert vtable_v[2].split() == [".quad", "_ZN1V5phaseEv"], vtable_v[:4]
    table = table.replace(entries[ENTRY], "\t.quad\t_ZTV1V+16", 1)
    asm.write_text(prefix + f"\n{VTT}:\n" + table)


def _build(out: Path, variant: str) -> Path:
    out.mkdir()
    lib = out / "libp.so"
    if variant in {"vtt-entry", "vtt-entry-bsymbolic"}:
        asm = out / "provider.s"
        _run(["g++", *FLAGS, "-S", SRC / "provider.cc", "-o", asm])
        _retarget_asm(asm)
        link = ["-Wl,-Bsymbolic"] if variant == "vtt-entry-bsymbolic" else []
        _run(["g++", "-shared", asm, *link, "-o", lib])
        return lib
    sources = [SRC / "provider.cc"]
    extra: list[str] = []
    if variant == "relink":
        sources = [SRC / "pad.cc", *sources]
    elif variant == "bsymbolic":
        extra = ["-Wl,-Bsymbolic"]
    elif variant == "relr":
        extra = ["-Wl,-z,pack-relative-relocs"]
    proc = subprocess.run(
        ["g++", *FLAGS, "-shared", *map(str, sources), *extra, "-o", str(lib)],
        capture_output=True,
        text=True,
        check=False,
    )
    if (
        proc.returncode != 0
        and variant == "relr"
        and "pack-relative-relocs" in proc.stderr
    ):
        pytest.skip("linker does not support -z pack-relative-relocs")
    assert proc.returncode == 0, proc.stderr
    return lib


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("vtt")
    libs = {v: _build(root / v, v) for v in ("old", "vtt-entry", "relink", "bsymbolic")}
    client = root / "client"
    _run(
        [
            "g++",
            "-std=c++11",
            "-O0",
            SRC / "client.cc",
            "-L",
            libs["old"].parent,
            "-lp",
            "-o",
            client,
        ]
    )
    libs["client"] = client
    return libs


def _client(client: Path, lib: Path) -> tuple[int, int]:
    a, b = _run_client(client, lib).split(",")
    return int(a), int(b)


def _run_client(client: Path, lib: Path, *args: str) -> str:
    env = {**os.environ, "LD_LIBRARY_PATH": str(lib.parent)}
    # The loader resolves libp.so to exactly the library under test.
    trace = _run([client], env={**env, "LD_TRACE_LOADED_OBJECTS": "1"}).stdout
    assert f"libp.so => {lib}" in trace, trace
    return _run([client, *args], env=env).stdout.strip()


def _nm(lib: Path) -> dict[str, tuple[int, int]]:
    out = _run(["nm", "-S", lib]).stdout
    rows = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 4:
            rows[parts[3]] = (int(parts[0], 16), int(parts[1], 16))
    return rows


def _entry_reloc(lib: Path) -> str:
    """readelf's relocation row for the VTT word at byte offset 16 ('' for RELR)."""
    return _reloc_at(lib, _nm(lib)[VTT][0] + 8 * ENTRY)


def _reloc_at(lib: Path, address: int) -> str:
    for line in _run(["readelf", "-Wr", lib]).stdout.splitlines():
        if line.startswith(f"{address:016x} "):
            return " ".join(line.split()[2:])
    return ""


def _compare(old: Path, new: Path, out: Path, *options: str) -> tuple[int, dict]:
    proc = subprocess.run(
        abicheck_command("compare", old, new, *options, "-o", f"json={out}"),
        env=abicheck_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.exists(), proc.stderr
    return proc.returncode, json.loads(out.read_text())


def _vtt_findings(report: dict) -> list[dict]:
    return [c for c in report["changes"] if c["kind"] == "vtt_entry_target_changed"]


def _check_retargeted_vtt_with_old_companion(
    output: Path,
    *,
    named_old: Path,
    stripped_old: Path,
    control: Path,
    replacement: Path,
    expected: list[tuple[str, str, str, str]],
) -> dict:
    output.mkdir()
    binary = shutil.copy2(stripped_old, output / stripped_old.name)
    companion = output / "released.debug"
    _run(["objcopy", "--only-keep-debug", named_old, companion])
    _run(["objcopy", f"--add-gnu-debuglink={companion}", binary])

    _, without = _compare(
        stripped_old, replacement, output / "bare.json", "--depth", "binary"
    )
    assert not _vtt_findings(without)
    _, stable = _compare(binary, control, output / "control.json", "--depth", "binary")
    assert stable["verdict"] != "BREAKING" and not _vtt_findings(stable)
    code, broken = _compare(
        binary, replacement, output / "replacement.json", "--depth", "binary"
    )
    assert (code, broken["verdict"]) == (4, "BREAKING")
    assert [
        (f["symbol"], f["old_value"], f["new_value"], f["description"])
        for f in _vtt_findings(broken)
    ] == expected
    return {
        "inputs": {"old": ["elf", "verified_debug_companion"], "new": ["elf"]},
        "bare_verdict": without["verdict"],
        "control_verdict": stable["verdict"],
        "replacement_verdict": broken["verdict"],
        "replacement_diagnostics": expected,
    }


def _vtt_declined(report: dict) -> list:
    """The detector's declines; a detector with no finding and no decline
    is not listed in the report."""
    return next(
        (d["declined"] for d in report["detectors"] if d["name"] == "elf_vtt_entries"),
        [],
    )


def test_retargeted_entry_is_breaking_and_named(built, tmp_path):
    old, new = built["old"], built["vtt-entry"]
    # Fixture preconditions: same 56-byte VTT, one different relocation.
    assert _nm(old)[VTT][1] == _nm(new)[VTT][1] == 56
    assert _entry_reloc(old).startswith("R_X86_64_RELATIVE")
    assert _entry_reloc(new).startswith(
        "R_X86_64_64"
    ) and "_ZTV1V + 10" in _entry_reloc(new)
    assert _client(built["client"], old) == (20, 30)
    assert _client(built["client"], new) == (10, 30)

    code, report = _compare(old, new, tmp_path / "r.json")
    (finding,) = _vtt_findings(report)
    assert finding["symbol"] == VTT
    assert "'D'" in finding["description"]
    assert "entry 2 (byte offset 16)" in finding["description"]
    ev = finding["review_evidence"]
    assert (ev["old_table"], ev["old_address_point_offset"]) == (
        OLD_TARGET.table,
        OLD_TARGET.offset,
    )
    assert (ev["new_table"], ev["new_address_point_offset"]) == (
        NEW_TARGET.table,
        NEW_TARGET.offset,
    )
    # It is the run's only finding, so nothing else can make the verdict.
    assert [c["kind"] for c in report["changes"]] == ["vtt_entry_target_changed"]
    assert report["verdict"] == "BREAKING" and code == 4
    assert report["analysis_assurance"]["status"] == "complete"


@pytest.mark.parametrize("variant", ["relink", "bsymbolic", "relr"])
def test_relink_that_moves_tables_is_not_a_vtt_change(built, tmp_path, variant):
    old = built["old"]
    new = built[variant] if variant in built else _build(tmp_path / variant, variant)
    o_nm, n_nm = _nm(old), _nm(new)
    if variant == "relink":
        assert (
            _run(["nm", "-D", "--defined-only", "-j", old]).stdout
            == _run(["nm", "-D", "--defined-only", "-j", new]).stdout
        )
        # The tables really moved ...
        assert o_nm[VTT][0] != n_nm[VTT][0]
        assert o_nm["_ZTC1D0_1L"][0] != n_nm["_ZTC1D0_1L"][0]
        assert o_nm["_ZTV1D"][0] != n_nm["_ZTV1D"][0]
    # ... while every logical target, and the old client's results, stayed.
    o_entries = parse_elf_metadata(old).vtt_entries[VTT]
    n_entries = parse_elf_metadata(new).vtt_entries[VTT]
    assert o_entries[ENTRY] == OLD_TARGET and None not in o_entries
    assert n_entries == o_entries
    assert _client(built["client"], new) == (20, 30)
    if variant == "bsymbolic":
        # Entry 0 (_ZTV1D + 24) changes form: R_X86_64_64 -> RELATIVE.
        assert "_ZTV1D + 18" in _reloc_at(old, o_nm[VTT][0])
        assert _reloc_at(new, n_nm[VTT][0]).startswith("R_X86_64_RELATIVE")
    if variant == "relr":
        assert _entry_reloc(new) == ""  # the entry is a DT_RELR word now

    _code, report = _compare(old, new, tmp_path / "r.json")
    assert _vtt_findings(report) == []
    assert _vtt_declined(report) == []


def test_stripped_pair_keeps_the_unknown(built, tmp_path):
    libs = {}
    for name in ("old", "vtt-entry"):
        (tmp_path / name).mkdir()
        libs[name] = shutil.copy2(built[name], tmp_path / name / "libp.so")
        _run(["strip", "--strip-unneeded", libs[name]])
    old, new = Path(libs["old"]), Path(libs["vtt-entry"])
    assert _client(built["client"], new) == (10, 30)
    # Facts actually available: the local _ZTC1D0_1L symbol is gone, so the
    # old entry's RELATIVE address has no covering table; _ZTV1V is exported.
    assert "_ZTC1D0_1L" not in _nm_dynamic(old)
    assert parse_elf_metadata(old).vtt_entries[VTT][ENTRY] is None
    assert parse_elf_metadata(new).vtt_entries[VTT][ENTRY] == NEW_TARGET

    code, report = _compare(old, new, tmp_path / "r.json")
    assert _vtt_findings(report) == []
    ((entity, reason),) = [(d["entity"], d["reason"]) for d in _vtt_declined(report)]
    assert entity == VTT and str(ENTRY) in reason
    assert any("elf_vtt_entries" in n for n in report["analysis_assurance"]["notes"])
    assert report["verdict"] == "UNCONFIRMED" and code == 1


def _nm_dynamic(lib: Path) -> str:
    return subprocess.run(["nm", "-D", str(lib)], capture_output=True, text=True).stdout


def _dump(lib: Path, out: Path) -> Path:
    _run(abicheck_command("dump", lib, "-o", out), env=abicheck_env())
    return out


def test_dump_save_load_compare_keeps_the_finding(built, tmp_path):
    old = _dump(built["old"], tmp_path / "old.json")
    new = _dump(built["vtt-entry"], tmp_path / "new.json")
    _code, report = _compare(old, new, tmp_path / "r.json")
    (finding,) = _vtt_findings(report)
    assert finding["review_evidence"]["entry_index"] == ENTRY
    assert finding["review_evidence"]["new_table"] == NEW_TARGET.table


def test_old_snapshot_without_the_fact_is_unknown(built, tmp_path):
    old = _dump(built["old"], tmp_path / "old.json")
    doc = json.loads(old.read_text())
    extensions = doc["sections"]["binary"]["extensions"]
    assert extensions.pop("abicheck.elf_vtt_entries")[VTT][ENTRY] == [
        OLD_TARGET.table,
        OLD_TARGET.offset,
    ]
    old.write_text(json.dumps(doc))
    _code, report = _compare(old, built["vtt-entry"], tmp_path / "r.json")
    assert _vtt_findings(report) == []
    declined = {d["entity"]: d["reason"] for d in _vtt_declined(report)}
    # Every matched VTT is unknown on the old side, not only the changed one.
    assert set(declined) == {VTT, "_ZTT1L", "_ZTT1R"}
    assert all("old side" in r for r in declined.values())


def test_construction_dispatch_evidence_floors_match_lean(built, tmp_path: Path):
    if not shutil.which("clang"):
        pytest.skip("L2 boundary check needs Clang header extraction")
    fixture = SRC.parents[2] / "formal/fixtures/sysv_cxx_vtt_dispatch.csv"
    with fixture.open(encoding="utf-8") as stream:
        expected = {
            case: (kind, int(before), int(after), int(complete))
            for case, kind, before, after, complete in csv.reader(stream)
        }
    assert len(expected) == len(EDITS) == 12
    libraries = {k: v for k, v in built.items() if k != "client"}
    for variant in ("relr", "vtt-entry-bsymbolic"):
        libraries[variant] = _build(tmp_path / variant, variant)
    named_libraries = {}
    stripped = {}
    for variant, lib in libraries.items():
        named_folder = tmp_path / "named" / variant
        named_folder.mkdir(parents=True)
        named_libraries[variant] = shutil.copy2(lib, named_folder / lib.name)
        _run(["strip", "--strip-debug", named_libraries[variant]])
        folder = tmp_path / "stripped" / variant
        folder.mkdir(parents=True)
        stripped[variant] = shutil.copy2(lib, folder / lib.name)
        _run(["strip", "--strip-unneeded", stripped[variant]])

    config = tmp_path / "strict.yml"
    config.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    headers = (
        "--config",
        str(config),
        "--depth",
        "headers",
        "--header",
        f"old={SRC / 'api.hpp'}",
        "--header",
        f"new={SRC / 'api.hpp'}",
        "--set",
        "compile.lang=c++",
        "--set",
        "compile.frontend=clang",
    )
    rows = {}
    diagnostic_keys = {}
    for before, after in EDITS:
        case = edit_name(before, after)
        kind, old_phase, new_phase, complete = expected[case]
        assert kind == diagnostic_class(before, after)
        assert (old_phase, new_phase) == (construction(before), construction(after))
        old_native = _client(built["client"], named_libraries[before])
        new_native = _client(built["client"], named_libraries[after])
        assert (
            old_native
            == _client(built["client"], stripped[before])
            == (old_phase, complete)
        )
        assert (
            new_native
            == _client(built["client"], stripped[after])
            == (new_phase, complete)
        )

        named_code, named = _compare(
            named_libraries[before],
            named_libraries[after],
            tmp_path / f"{case}-named.json",
            "--depth",
            "binary",
        )
        findings = _vtt_findings(named)
        assert set(named["evidence_tiers"]) == {"elf"}
        if kind == "unchanged":
            assert not findings
            assert not _vtt_declined(named)
        else:
            (finding,) = findings
            assert named_code == 4 and named["verdict"] == "BREAKING"
            evidence = finding["review_evidence"]
            assert evidence["entry_index"] == ENTRY
            old_target, new_target = (
                (OLD_TARGET, NEW_TARGET)
                if kind == "forward"
                else (NEW_TARGET, OLD_TARGET)
            )
            assert (evidence["old_table"], evidence["old_address_point_offset"]) == (
                old_target.table,
                old_target.offset,
            )
            assert (evidence["new_table"], evidence["new_address_point_offset"]) == (
                new_target.table,
                new_target.offset,
            )
        key = [
            (f["symbol"], f["old_value"], f["new_value"], f["description"])
            for f in findings
        ]
        assert diagnostic_keys.setdefault(kind, key) == key

        stripped_code, l2 = _compare(
            stripped[before],
            stripped[after],
            tmp_path / f"{case}-stripped-l2.json",
            *headers,
        )
        assert report_has_l2_header_evidence(l2)
        assert not _vtt_findings(l2)
        assurance = l2["analysis_assurance"]
        if before == after:
            assert stripped_code == 0 and assurance["status"] == "complete"
        else:
            assert stripped_code == 1 and assurance["status"] == "partial"
            assert any(
                "VTT entry targets remain unverified" in note
                for note in assurance["notes"]
            )
        if kind != "unchanged":
            assert any(
                d["entity"] == VTT and str(ENTRY) in d["reason"]
                for d in _vtt_declined(l2)
            )
        rows[case] = {
            "diagnostic_class": kind,
            "native": [old_native, new_native],
            "named_l0": named["verdict"],
            "named_diagnostics": key,
            "stripped_l2": l2["verdict"],
            "stripped_assurance": assurance["status"],
            "stripped_strict_exit": stripped_code,
            "stripped_declines": _vtt_declined(l2),
        }
    assert len({json.dumps(k) for k in diagnostic_keys.values()}) == 3
    if shutil.which("objcopy"):
        changed = rows["old-to-vtt-entry"]
        changed["verified_old_companion"] = _check_retargeted_vtt_with_old_companion(
            tmp_path / "released-companion",
            named_old=libraries["old"],
            stripped_old=stripped["old"],
            control=stripped["relink"],
            replacement=stripped["vtt-entry"],
            expected=changed["named_diagnostics"],
        )
    (tmp_path / "construction-dispatch-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )


def test_lifetime_dispatch_evidence_floors_match_lean(tmp_path: Path):
    if not shutil.which("clang"):
        pytest.skip("L2 boundary check needs Clang header extraction")
    src = SRC.with_name("vtt_lifetime_targets")
    fixture = SRC.parents[2] / "formal/fixtures/sysv_cxx_vtt_lifetime.csv"
    with fixture.open(encoding="utf-8") as stream:
        expected = {
            (old, new): (constructor, destructor, tuple(map(int, phases)))
            for old, new, constructor, destructor, *phases in csv.reader(stream)
        }
    assert len(expected) == len(lifetime.EDITS) == 16
    slots = (2, 4)
    original_targets = (OLD_TARGET, VttEntryTarget("_ZTC1D8_1R", 56))
    original_asm = tmp_path / "provider.s"
    _run(["g++", *FLAGS, "-S", src / "provider.cc", "-o", original_asm])
    prefix, vtt = original_asm.read_text().split(f"\n{VTT}:\n")
    assert vtt.splitlines()[slots[0]].split() == [".quad", "_ZTC1D0_1L+56"]
    assert vtt.splitlines()[slots[1]].split() == [".quad", "_ZTC1D8_1R+56"]
    assert vtt.split("\n_ZTV1V:\n")[1].splitlines()[2].split() == [
        ".quad",
        "_ZN1V5phaseEv",
    ]

    named = {}
    stripped = {}
    symbolic = {}
    for profile in lifetime.PROFILES:
        folder = tmp_path / lifetime.label(profile)
        folder.mkdir()
        assembly = folder / "provider.s"
        entries = vtt.splitlines(keepends=True)
        for slot, retarget in zip(slots, profile, strict=True):
            if retarget:
                entries[slot] = "\t.quad\t_ZTV1V+16\n"
        assembly.write_text(prefix + f"\n{VTT}:\n" + "".join(entries))
        lib = folder / "libp.so"
        _run(["g++", "-shared", assembly, "-o", lib])
        _run(["strip", "--strip-debug", lib])
        named[profile] = lib
        clone = folder / "stripped"
        clone.mkdir()
        stripped[profile] = shutil.copy2(lib, clone / lib.name)
        _run(["strip", "--strip-unneeded", stripped[profile]])
        control = folder / "symbolic"
        control.mkdir()
        symbolic[profile] = control / lib.name
        _run(["g++", "-shared", assembly, "-Wl,-Bsymbolic", "-o", symbolic[profile]])

    baseline = (False, False)
    baseline_exports = _run(
        ["nm", "-D", "--defined-only", "-j", named[baseline]]
    ).stdout
    client = tmp_path / "client"
    _run(
        [
            "g++",
            "-std=c++11",
            "-O0",
            src / "client.cc",
            "-L",
            named[baseline].parent,
            "-lp",
            "-o",
            client,
        ]
    )
    native = {}
    for profile in lifetime.PROFILES:
        lib = named[profile]
        assert _nm(lib)[VTT][1] == 56
        assert (
            _run(["nm", "-D", "--defined-only", "-j", lib]).stdout == baseline_exports
        )
        entries = parse_elf_metadata(lib).vtt_entries[VTT]
        assert (
            None not in entries
            and entries == parse_elf_metadata(symbolic[profile]).vtt_entries[VTT]
        )
        stripped_entries = parse_elf_metadata(stripped[profile]).vtt_entries[VTT]
        for slot, target, retarget in zip(
            slots, original_targets, profile, strict=True
        ):
            assert entries[slot] == (NEW_TARGET if retarget else target)
            assert stripped_entries[slot] == (NEW_TARGET if retarget else None)
        native[profile] = tuple(map(int, _run_client(client, lib).split(",")))
        assert native[profile] == lifetime.phases(profile)
        for other in (stripped[profile], symbolic[profile]):
            assert (
                tuple(map(int, _run_client(client, other).split(",")))
                == native[profile]
            )

    rows = {}
    keys = {}
    for old, new in lifetime.EDITS:
        old_label, new_label = lifetime.label(old), lifetime.label(new)
        constructor, destructor, phases = expected[old_label, new_label]
        kind = (
            lifetime.direction(old[0], new[0]),
            lifetime.direction(old[1], new[1]),
        )
        assert kind == (constructor, destructor)
        assert native[old] + native[new] == phases
        case = f"{old_label}-to-{new_label}"
        code, report = _compare(
            named[old], named[new], tmp_path / f"{case}-named.json", "--depth", "binary"
        )
        assert set(report["evidence_tiers"]) == {"elf"}
        assert not _vtt_declined(report)
        findings = _vtt_findings(report)
        changed = [
            slot
            for slot, direction in zip(slots, kind, strict=True)
            if direction != "unchanged"
        ]
        assert [f["review_evidence"]["entry_index"] for f in findings] == changed
        for finding, slot in zip(findings, changed, strict=True):
            index = slots.index(slot)
            target = original_targets[index]
            before = NEW_TARGET if old[index] else target
            after = NEW_TARGET if new[index] else target
            evidence = finding["review_evidence"]
            assert (evidence["old_table"], evidence["old_address_point_offset"]) == (
                before.table,
                before.offset,
            )
            assert (evidence["new_table"], evidence["new_address_point_offset"]) == (
                after.table,
                after.offset,
            )
        if changed:
            assert code == 4 and report["verdict"] == "BREAKING"
        key = [
            (f["symbol"], f["old_value"], f["new_value"], f["description"])
            for f in findings
        ]
        assert keys.setdefault(kind, key) == key
        rows[case] = {
            "native": [native[old], native[new]],
            "named_l0": report["verdict"],
            "named_diagnostics": key,
        }
    assert len({json.dumps(key) for key in keys.values()}) == 9

    config = tmp_path / "strict.yml"
    config.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    for profile in lifetime.PROFILES:
        case = f"00-to-{lifetime.label(profile)}"
        code, report = _compare(
            stripped[baseline],
            stripped[profile],
            tmp_path / f"{case}-stripped.json",
            "--config",
            str(config),
            "--depth",
            "headers",
            "--header",
            f"old={src / 'api.hpp'}",
            "--header",
            f"new={src / 'api.hpp'}",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
        )
        assert report_has_l2_header_evidence(report)
        assert not _vtt_findings(report)
        assurance = report["analysis_assurance"]["status"]
        if profile == baseline:
            assert (code, assurance) == (0, "complete")
        else:
            assert (code, assurance) == (1, "partial")
            assert any(d["entity"] == VTT for d in _vtt_declined(report))
        rows[case]["stripped_assurance"] = assurance
        rows[case]["stripped_l2"] = report["verdict"]
        rows[case]["stripped_strict_exit"] = code
        rows[case]["stripped_declines"] = _vtt_declined(report)
    if shutil.which("objcopy"):
        stripped_control = tmp_path / "stripped-relink"
        stripped_control.mkdir()
        control = shutil.copy2(symbolic[baseline], stripped_control / "libp.so")
        _run(["strip", "--strip-unneeded", control])
        changed = rows["00-to-11"]
        changed["verified_old_companion"] = _check_retargeted_vtt_with_old_companion(
            tmp_path / "released-companion",
            named_old=named[baseline],
            stripped_old=stripped[baseline],
            control=control,
            replacement=stripped[(True, True)],
            expected=changed["named_diagnostics"],
        )
    (tmp_path / "lifetime-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )


def _nested_vtt_providers(
    root: Path, src: Path, compiler: str, *, debug: bool = False
) -> dict[tuple[lifetime.Profile, bool], Path]:
    root.mkdir()
    assembly = root / "original.s"
    _run(
        [
            compiler,
            "-std=c++11",
            "-O0",
            "-fPIC",
            *(["-g"] if debug else []),
            "-S",
            src / "provider.cc",
            "-o",
            assembly,
        ]
    )
    original = assembly.read_text()
    assert original.split("\n_ZTV1V:\n")[1].splitlines()[2].split() == [
        ".quad",
        "_ZN1V5phaseEv",
    ]
    providers = {}
    for profile in lifetime.PROFILES:
        for local in (False, True):
            patched = original
            for retarget, owner, slot in zip(profile, ("D", "M"), (3, 2), strict=True):
                marker = f"\n_ZTT1{owner}:\n"
                before, after = patched.split(marker, 1)
                lines = after.splitlines(keepends=True)
                assert lines[slot].split() == [".quad", f"_ZTC1{owner}0_1L+56"]
                if retarget:
                    lines[slot] = "\t.quad\t_ZTV1V+16\n"
                    patched = before + marker + "".join(lines)
            if local:
                patched += "\n.hidden _ZTT1D\n.hidden _ZTT1M\n"
            folder = (
                root / f"{lifetime.label(profile)}-{'local' if local else 'exported'}"
            )
            folder.mkdir()
            source, lib = folder / "provider.s", folder / "libp.so"
            source.write_text(patched)
            _run([compiler, "-shared", source, "-o", lib])
            providers[profile, local] = lib
    return providers


def test_nested_vtt_routes_match_lean(tmp_path: Path):
    if not shutil.which("clang++"):
        pytest.skip("cross-compiler VTT routes need Clang")
    src = SRC.with_name("vtt_nested_routes")
    fixtures = SRC.parents[2] / "formal/fixtures"
    with (fixtures / "sysv_cxx_vtt_nested.csv").open(encoding="utf-8") as stream:
        oracle = {
            (r[0], r[1]): (tuple(r[2:4]), tuple(map(int, r[4:])))
            for r in csv.reader(stream)
        }
    with (fixtures / "sysv_cxx_vtt_nested_basis.csv").open(encoding="utf-8") as stream:
        basis = {
            (r[0], r[1]): (tuple(r[2:4]), tuple(map(int, r[4:])))
            for r in csv.reader(stream)
        }
    assert len(oracle) == len(lifetime.EDITS) == 16 and len(basis) == 9
    assert basis.items() <= oracle.items()
    assert len({row[0] for row in basis.values()}) == 9

    gcc = _nested_vtt_providers(tmp_path / "gcc", src, "g++")
    clang = _nested_vtt_providers(tmp_path / "clang", src, "clang++")
    base = (False, False)
    client = tmp_path / "released-client"
    _run(
        [
            "g++",
            "-std=c++11",
            "-O0",
            src / "client.cc",
            "-L",
            gcc[base, False].parent,
            "-lp",
            "-o",
            client,
        ]
    )
    slots = (
        ("_ZTT1D", 3, 104, OLD_TARGET),
        ("_ZTT1M", 2, 56, VttEntryTarget("_ZTC1M0_1L", 56)),
    )
    rows = {}
    known_diagnostics = {}
    for compiler, providers, schedule in (
        ("gcc", gcc, oracle),
        ("clang", clang, basis),
    ):
        native = {}
        names: dict[bool, set[str]] = {}
        for (profile, local), lib in providers.items():
            native[profile, local] = tuple(
                map(int, _run_client(client, lib).split(","))
            )
            assert native[profile, local] == nested.trace(profile)
            exports = set(
                _run(["nm", "-D", "--defined-only", "-j", lib]).stdout.splitlines()
            )
            assert names.setdefault(local, exports) == exports
            entries = parse_elf_metadata(lib).vtt_entries
            for (owner, slot, size, original), retarget in zip(
                slots, profile, strict=True
            ):
                assert _nm(lib)[owner][1] == size
                assert entries[owner][slot] == (NEW_TARGET if retarget else original)
        assert names[False] - names[True] == {"_ZTT1D", "_ZTT1M"}
        assert names[True] <= names[False]
        for old, new in lifetime.EDITS:
            labels = lifetime.label(old), lifetime.label(new)
            if labels not in schedule:
                continue
            direction, trace = oracle[labels]
            kind = tuple(
                lifetime.direction(o, n) for o, n in zip(old, new, strict=True)
            )
            assert (
                kind == direction and native[old, False] + native[new, False] == trace
            )
            case = f"{compiler}-{labels[0]}-to-{labels[1]}"
            code, report = _compare(
                providers[old, False],
                providers[new, False],
                tmp_path / f"{case}.json",
                "--depth",
                "binary",
            )
            assert set(report["evidence_tiers"]) == {"elf"}
            assert not _vtt_declined(report)
            findings = _vtt_findings(report)
            changed = []
            for (owner, slot, _, target), o, n in zip(slots, old, new, strict=True):
                if o != n:
                    a, b = (NEW_TARGET, target) if o else (target, NEW_TARGET)
                    changed.append((owner, slot, a.table, a.offset, b.table, b.offset))
            key = []
            for f in findings:
                ev = f["review_evidence"]
                key.append(
                    (
                        f["symbol"],
                        ev["entry_index"],
                        ev["old_table"],
                        ev["old_address_point_offset"],
                        ev["new_table"],
                        ev["new_address_point_offset"],
                    )
                )
            assert sorted(key) == sorted(changed)
            if changed:
                assert code == 4 and report["verdict"] == "BREAKING"
            diagnostic_text = sorted(f["description"] for f in findings)
            assert (
                known_diagnostics.setdefault(kind, diagnostic_text) == diagnostic_text
            )
            rows[case] = {
                "native": [native[old, False], native[new, False]],
                "named_l0": report["verdict"],
                "named_diagnostics": diagnostic_text,
            }
    assert len({tuple(key) for key in known_diagnostics.values()}) == 9

    baseline = gcc[base, True]
    relink = tmp_path / "local-relink"
    relink.mkdir()
    control = relink / baseline.name
    _run(
        [
            "g++",
            "-shared",
            baseline.with_name("provider.s"),
            "-Wl,-Bsymbolic",
            "-o",
            control,
        ]
    )
    assert control.read_bytes() != baseline.read_bytes()
    assert (
        parse_elf_metadata(baseline).vtt_entries
        == parse_elf_metadata(control).vtt_entries
    )
    assert _run_client(client, baseline) == _run_client(client, control)

    # The same local edit is compatible for a client that only constructs M.
    nested_only = gcc[(True, False), True]
    assert _run_client(client, baseline, "0") == _run_client(client, nested_only, "0")
    assert _run_client(client, baseline, "1") != _run_client(client, nested_only, "1")

    config = tmp_path / "strict.yml"
    config.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    for profile in lifetime.PROFILES:
        case = f"gcc-00-to-{lifetime.label(profile)}"
        code, report = _compare(
            baseline,
            control if profile == base else gcc[profile, True],
            tmp_path / f"{case}-local.json",
            "--config",
            str(config),
            "--depth",
            "headers",
            "--header",
            f"old={src / 'api.hpp'}",
            "--header",
            f"new={src / 'api.hpp'}",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
        )
        assert report_has_l2_header_evidence(report)
        assert not _vtt_findings(report)
        expected_changes = [
            (owner, f"Local VTT entry {slot}")
            for (owner, slot, _, _), changed in zip(slots, profile, strict=True)
            if changed
        ]
        declined = _vtt_declined(report)
        assert len(declined) == len(expected_changes)
        assert {(d["entity"], d["reason"].split(" (")[0]) for d in declined} == set(
            expected_changes
        )
        assurance = report["analysis_assurance"]["status"]
        assert (code, assurance) == (
            (1, "partial") if expected_changes else (0, "complete")
        )
        assert any(
            "Local VTT compatibility remains unverified" in note
            for note in report["analysis_assurance"]["notes"]
        ) == bool(expected_changes)
        rows[case]["local_l2"] = {
            "verdict": report["verdict"],
            "assurance": assurance,
            "exit": code,
            "declined": declined,
        }
        rows[case]["local_native"] = [
            tuple(map(int, _run_client(client, baseline).split(","))),
            tuple(
                map(
                    int,
                    _run_client(
                        client, control if profile == base else gcc[profile, True]
                    ).split(","),
                )
            ),
        ]
    (tmp_path / "nested-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )


def test_stripped_local_vtt_uses_verified_debuglink(tmp_path: Path):
    if not all(shutil.which(tool) for tool in ("objcopy", "clang")):
        pytest.skip("stripped VTT comparison needs objcopy and Clang headers")
    src = SRC.with_name("vtt_nested_routes")
    providers = _nested_vtt_providers(tmp_path / "gcc", src, "g++")
    baseline = providers[(False, False), True]
    changed = providers[(True, False), True]
    relink_dir = tmp_path / "relinked"
    relink_dir.mkdir()
    relink = relink_dir / baseline.name
    _run(
        [
            "g++",
            "-shared",
            baseline.with_name("provider.s"),
            "-Wl,-Bsymbolic",
            "-o",
            relink,
        ]
    )
    client = tmp_path / "released-client"
    _run(
        [
            "g++",
            "-std=c++11",
            "-O0",
            src / "client.cc",
            "-L",
            baseline.parent,
            "-lp",
            "-o",
            client,
        ]
    )

    stripped = {}
    for label, lib in (("old", baseline), ("new", changed), ("relink", relink)):
        directory = tmp_path / label
        directory.mkdir()
        binary = directory / lib.name
        companion = directory / "provider.debug"
        shutil.copy2(lib, binary)
        _run(["objcopy", "--only-keep-debug", binary, companion])
        _run(["strip", "--strip-all", binary])
        _run(["objcopy", f"--add-gnu-debuglink={companion}", binary])
        assert "_ZTT1D" not in _nm(binary)
        assert (
            parse_elf_metadata(binary).vtt_entries
            == parse_elf_metadata(lib).vtt_entries
        )
        assert _run_client(client, binary) == _run_client(client, lib)
        stripped[label] = binary, companion

    old, old_debug = stripped["old"]
    new, new_debug = stripped["new"]
    cache_request = dump_request(path=old, binary_fmt="elf", symbols_only=True)
    present_key = _cache_key_for(cache_request)
    assert present_key
    old_symbols = old_debug.read_bytes()
    old_debug.unlink()
    assert "_ZTT1D" not in parse_elf_metadata(old).vtt_entries
    assert _cache_key_for(cache_request) != present_key
    old_debug.write_bytes(new_debug.read_bytes())
    assert "_ZTT1D" not in parse_elf_metadata(old).vtt_entries  # CRC mismatch
    assert _cache_key_for(cache_request) != present_key
    old_debug.write_bytes(old_symbols)
    assert parse_elf_metadata(old).vtt_entries["_ZTT1D"][3] == OLD_TARGET
    assert _cache_key_for(cache_request) == present_key

    # A link with a valid CRC for the wrong provider still has the wrong build ID.
    wrong = tmp_path / "wrong.so"
    shutil.copy2(old, wrong)
    _run(["objcopy", "--remove-section=.gnu_debuglink", wrong])
    misplaced = wrong.with_name("misplaced.debug")
    shutil.copy2(new_debug, misplaced)
    _run(["objcopy", f"--add-gnu-debuglink={misplaced}", wrong])
    assert "_ZTT1D" not in parse_elf_metadata(wrong).vtt_entries

    config = tmp_path / "strict.yml"
    config.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    for label, candidate, expected in (
        ("retargeted", new, (1, "partial")),
        ("relinked", stripped["relink"][0], (0, "complete")),
    ):
        code, report = _compare(
            old,
            candidate,
            tmp_path / f"companion-{label}.json",
            "--config",
            str(config),
            "--depth",
            "headers",
            "--header",
            f"old={src / 'api.hpp'}",
            "--header",
            f"new={src / 'api.hpp'}",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
        )
        assert report_has_l2_header_evidence(report)
        assert (code, report["analysis_assurance"]["status"]) == expected
        assert not _vtt_findings(report)
        declined = _vtt_declined(report)
        if label == "retargeted":
            (edit,) = declined
            assert edit["entity"] == "_ZTT1D"
            assert "entry 3 (byte offset 24)" in edit["reason"]
            assert "_ZTV1V" in edit["reason"] and "_ZTC1D0_1L" in edit["reason"]
            assert _run_client(client, old, "1") != _run_client(client, candidate, "1")
        else:
            assert not declined
            assert _run_client(client, old) == _run_client(client, candidate)


def test_stripped_local_vtt_uses_resolved_build_id(tmp_path: Path):
    if not all(shutil.which(tool) for tool in ("objcopy", "clang")):
        pytest.skip("stripped VTT comparison needs objcopy and Clang headers")
    src = SRC.with_name("vtt_nested_routes")
    providers = _nested_vtt_providers(tmp_path / "gcc", src, "g++", debug=True)
    files = {}
    for name, profile in (("old", (False, False)), ("new", (True, False))):
        lib = providers[profile, True]
        directory = tmp_path / name
        directory.mkdir()
        binary = directory / lib.name
        companion = directory / "provider.debug"
        shutil.copy2(lib, binary)
        _run(["objcopy", "--only-keep-debug", binary, companion])
        _run(["strip", "--strip-all", binary])
        notes = _run(["readelf", "-n", binary]).stdout
        build_id = next(
            line.split("Build ID: ")[1]
            for line in notes.splitlines()
            if "Build ID: " in line
        )
        tree = directory / ".build-id" / build_id[:2] / f"{build_id[2:]}.debug"
        tree.parent.mkdir(parents=True)
        _run(["objcopy", "--strip-debug", companion, tree])
        assert ".gnu_debuglink" not in _run(["readelf", "-SW", binary]).stdout
        assert "_ZTT1D" not in parse_elf_metadata(binary).vtt_entries
        assert (
            parse_elf_metadata(binary, debug_info_path=companion).vtt_entries
            == parse_elf_metadata(lib).vtt_entries
        )
        files[name] = binary, companion

    old, old_debug = files["old"]
    new, new_debug = files["new"]
    assert (
        "_ZTT1D" not in parse_elf_metadata(old, debug_info_path=new_debug).vtt_entries
    )
    no_id = tmp_path / "missing-id.debug"
    _run(["objcopy", "--remove-section=.note.gnu.build-id", old_debug, no_id])
    assert "_ZTT1D" not in parse_elf_metadata(old, debug_info_path=no_id).vtt_entries
    unidentified = tmp_path / "missing-id.so"
    _run(["objcopy", "--remove-section=.note.gnu.build-id", old, unidentified])
    assert (
        "_ZTT1D"
        not in parse_elf_metadata(unidentified, debug_info_path=old_debug).vtt_entries
    )
    assert (
        parse_elf_metadata(old, debug_info_path=old_debug).vtt_entries["_ZTT1D"][3]
        == OLD_TARGET
    )
    assert "_ZTT1D" not in parse_elf_metadata(old).vtt_entries

    client = tmp_path / "released-client"
    _run(
        [
            "g++",
            "-std=c++11",
            "-O0",
            src / "client.cc",
            "-L",
            providers[(False, False), False].parent,
            "-lp",
            "-o",
            client,
        ]
    )
    assert _run_client(client, old, "0") == _run_client(client, new, "0")
    assert _run_client(client, old, "1") != _run_client(client, new, "1")
    config = tmp_path / "strict.yml"
    config.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    for transport, old_input, new_input in (
        ("files", old_debug, new_debug),
        ("tree", old.parent, new.parent),
    ):
        code, report = _compare(
            old,
            new,
            tmp_path / f"companion-build-id-{transport}.json",
            "--config",
            str(config),
            "--depth",
            "headers",
            "--header",
            f"old={src / 'api.hpp'}",
            "--header",
            f"new={src / 'api.hpp'}",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
            "--debug-info",
            f"old={old_input}",
            "--debug-info",
            f"new={new_input}",
        )
        if transport == "tree":
            assert report_has_l2_header_evidence(report)
        else:
            assert {"elf", "header"} <= set(report["evidence_tiers"])
            assert report["analysis_assurance"]["depth_satisfied"]
        assert (code, report["analysis_assurance"]["status"]) == (1, "partial")
        assert not _vtt_findings(report)
        (edit,) = _vtt_declined(report)
        assert (
            edit["entity"] == "_ZTT1D" and "entry 3 (byte offset 24)" in edit["reason"]
        )
