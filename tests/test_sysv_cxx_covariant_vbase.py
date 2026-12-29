# SPDX-License-Identifier: Apache-2.0
"""Replay independent receiver and result adjustments of one covariant thunk."""

from __future__ import annotations

import csv
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.elf_metadata import parse_elf_metadata
from abiforge.model import sysv_cxx_covariant_vbase as covariance
from abiforge.model.sysv_cxx_vtt_lifetime import PROFILES, Profile, direction, label
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

SRC = Path(__file__).parent / "data/covariant_virtual_result"
FIXTURES = SRC.parents[2] / "formal/fixtures"


def _native(*args: str | Path) -> str:
    return subprocess.check_output(args, text=True, timeout=30)


def _schedule(name: str) -> list[list[str]]:
    with (FIXTURES / f"sysv_cxx_{name}.csv").open(encoding="utf-8") as stream:
        return list(csv.reader(stream))


def _provider(
    folder: Path,
    compiler: str,
    assembly: str,
    profile: Profile,
    *,
    relink: bool = False,
    local: tuple[str, ...] = (),
    source: Path = SRC,
) -> Path:
    folder.mkdir()
    edits = (
        (
            "_ZTV7Factory",
            (
                "24",
                "0",
                "_ZTI7Factory",
                "_ZN1P6markerEv",
                "_ZN7Factory6selectEb",
                "-24",
                "0",
                "-24",
                "_ZTI7Factory",
                "_ZN4View5otherEv",
                covariance.THUNK,
            ),
            5,
            covariance.vcall_word(profile[0]),
        ),
        (
            "_ZTV6Result",
            (
                "16",
                "0",
                "_ZTI6Result",
                "_ZN1P6markerEv",
                "0",
                "-16",
                "_ZTI6Result",
                "_ZN5Token5tokenEv",
            ),
            0,
            covariance.vbase_word(profile[1]),
        ),
    )
    for table, expected, slot, word in edits:
        marker = f"{table}:\n"
        prefix, tail = assembly.split(marker, 1)
        lines = tail.splitlines(keepends=True)
        assert [line.split() for line in lines[: len(expected)]] == [
            [".quad", value] for value in expected
        ]
        lines[slot] = f"\t.quad\t{word}\n"
        assembly = prefix + marker + "".join(lines)
    unit, library = folder / "provider.s", folder / "libpilot.so"
    unit.write_text(assembly, encoding="utf-8")
    flags = ["-Wl,-Bsymbolic-functions"] if relink else []
    companion = folder / "provider.debug"
    if local:
        version_script = folder / "local.map"
        names = "; ".join(local)
        version_script.write_text(f"{{ local: {names}; }};\n", encoding="utf-8")
        flags.extend((f"-Wl,--version-script={version_script}", "-Wl,--build-id=sha1"))
    _native(compiler, "-shared", unit, *flags, "-o", library)
    if local:
        _native("objcopy", "--only-keep-debug", library, companion)
    _native("strip", "--strip-all", library)
    if local:
        _native("objcopy", f"--add-gnu-debuglink={companion}", library)
    shutil.copyfile(source / "api.h", folder / "api.h")
    return folder


def _declines(report: dict) -> dict[str, str]:
    rows = next(
        (d["declined"] for d in report["detectors"] if d["name"] == "elf_layout"), []
    )
    reasons = {row["entity"]: row["reason"] for row in rows}
    assert len(reasons) == len(rows)
    return reasons


def _check_stored(
    old: Path, new: Path, strict: Path, root: Path, *, local_table: bool = False
) -> None:
    snapshots = []
    for side in (old, new):
        path = side / "abi.json"
        _cli(
            "dump",
            side / "libpilot.so",
            "-H",
            side / "api.h",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
            "-o",
            path,
        )
        snapshots.append(path)
    doc = json.loads(snapshots[0].read_text())
    facts = doc["sections"]["binary"]["extensions"]
    assert facts["abicheck.elf_rtti_virtual_base_words"]["_ZTI6Result"] == {
        "_ZTI5Token": [24, 0, 16]
    }
    assert facts["abicheck.elf_secondary_covariant_vcalls"] == {
        "_ZTV7Factory": {"80": [covariance.THUNK, 72, -24]}
    }
    assert not facts["abicheck.elf_secondary_method_vcalls"]
    assert facts["abicheck.elf_rtti_verified_virtual_base_offsets"]["_ZTI6Result"] == {
        "_ZTI5Token": 16
    }
    assert facts["abicheck.elf_secondary_verified_covariant_results"] == {
        "_ZTV7Factory": {"80": 24}
    }
    cases = [(snapshots[0], {})]
    if not local_table:
        assert facts.pop("abicheck.elf_secondary_verified_vcall_tops") == {
            "_ZTV7Factory": {"80": -24}
        }
    legacy = root / "legacy.json"
    if local_table:
        sizes = facts.pop("abicheck.elf_rtti_local_vtable_sizes")
        assert sizes == {"_ZTV6Result": 64}
        cases.append((legacy, {"_ZTV6Result": "could not be matched"}))
    else:
        facts.pop("abicheck.elf_rtti_virtual_base_words")
        facts.pop("abicheck.elf_secondary_covariant_vcalls")
        cases.append(
            (
                legacy,
                {
                    "_ZTV7Factory": "could not be matched",
                    "_ZTV6Result": "could not be matched",
                },
            )
        )
    legacy.write_text(json.dumps(doc), encoding="utf-8")
    if local_table:
        different_span = root / "different-span.json"
        facts["abicheck.elf_rtti_local_vtable_sizes"] = {"_ZTV6Result": 72}
        different_span.write_text(json.dumps(doc), encoding="utf-8")
        cases.append(
            (different_span, {"_ZTV6Result": "local primary vtable size changed"})
        )
    report = root / "stored-report.json"
    for before, details in cases:
        verified = before == snapshots[0]
        _cli(
            "compare",
            before,
            snapshots[1],
            "--depth",
            "headers",
            "--config",
            strict,
            "-o",
            f"json={report}",
            expected=4 if verified else 1,
        )
        result = json.loads(report.read_text())
        assert result["analysis_assurance"]["status"] == (
            "complete" if verified else "partial"
        )
        assert result["verdict"] == ("BREAKING" if verified else "NO_CHANGE")
        if verified:
            expected_symbols = {"_ZN7Factory6selectEb"}
            if not local_table:
                expected_symbols.add(covariance.THUNK)
            assert {(f["kind"], f["symbol"]) for f in result["changes"]} == {
                ("vtable_thunk_offset_changed", symbol) for symbol in expected_symbols
            }
        reasons = _declines(result)
        assert reasons.keys() == details.keys()
        assert all(detail in reasons[table] for table, detail in details.items())


def _check_words(library: Path, profile: Profile) -> None:
    offsets = {
        "_ZTV7Factory": (40, covariance.vcall_word(profile[0])),
        "_ZTV6Result": (0, covariance.vbase_word(profile[1])),
    }
    symbols = {
        fields[-1]: int(fields[0], 16)
        for line in _native("nm", "-D", "--defined-only", library).splitlines()
        if (fields := line.split())[-1] in offsets
    }
    local_table = "_ZTV6Result" not in symbols
    if local_table:
        debug = library.with_name("provider.debug")
        for line in _native("readelf", "--wide", "--syms", debug).splitlines():
            fields = line.split()
            if len(fields) >= 8 and fields[-1] == "_ZTV6Result":
                assert fields[3:5] == ["OBJECT", "LOCAL"]
                symbols["_ZTV6Result"] = int(fields[1], 16)
    for table, (offset, word) in offsets.items():
        address = symbols[table] + offset
        encoded = word.to_bytes(8, "little", signed=True).hex()
        raw = _native(
            "objdump",
            "-s",
            f"--start-address={address}",
            f"--stop-address={address + 8}",
            library,
        )
        assert f"{encoded[:8]} {encoded[8:]}" in raw

    elf = parse_elf_metadata(library)
    assert elf.rtti_virtual_base_words is not None
    assert elf.rtti_virtual_base_words["_ZTI6Result"] == {
        "_ZTI5Token": (24, 0, offsets["_ZTV6Result"][1])
    }
    assert (elf.rtti_local_vtable_sizes or {}) == (
        {"_ZTV6Result": 64} if local_table else {}
    )
    assert elf.secondary_covariant_vcalls == {
        "_ZTV7Factory": {"80": (covariance.THUNK, 72, offsets["_ZTV7Factory"][1])}
    }
    assert not elf.secondary_method_vcalls


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
)
def test_covariant_vbase_native_replay(tmp_path: Path):
    if not all(
        shutil.which(tool)
        for tool in ("g++", "clang++", "nm", "objdump", "readelf", "strip")
    ):
        pytest.skip("covariant adjustment replay needs GCC, Clang and binutils")
    full = _schedule("covariant_adjustments")
    basis = _schedule("covariant_adjustments_basis")
    declared = {label(profile): profile for profile in PROFILES}
    assert len(full) == 16 and len(basis) == 9
    assert {tuple(row[:2]) for row in full} == {
        (a, b) for a in declared for b in declared
    }
    assert {tuple(row) for row in basis} <= {tuple(row) for row in full}
    assert len({tuple(row[2:4]) for row in basis}) == 9

    strict = tmp_path / "strict.yml"
    strict.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    client = None
    summary = {}
    for compiler in ("g++", "clang++"):
        root = tmp_path / compiler
        root.mkdir()
        unit = root / "provider.s"
        _native(
            compiler,
            "-fPIC",
            "-fvisibility-inlines-hidden",
            "-O0",
            "-S",
            SRC / "provider.cc",
            "-o",
            unit,
        )
        assembly = unit.read_text(encoding="utf-8")
        providers = {
            tag: _provider(root / tag, compiler, assembly, profile)
            for tag, profile in declared.items()
        }
        control = _provider(
            root / "relinked", compiler, assembly, declared["00"], relink=True
        )
        if client is None:
            client = compile_frozen_client(
                providers["00"],
                "client",
                (SRC / "client.cc").read_text(encoding="utf-8"),
                extra_flags=("-I", str(SRC)),
            )
        assert "[./libpilot.so]" in _native("readelf", "-d", client)
        traces = {}
        exports = []
        for tag, side in (*providers.items(), ("00", control)):
            library = side / "libpilot.so"
            exports.append(
                set(_native("nm", "-D", "--defined-only", "-j", library).splitlines())
            )
            _check_words(library, declared[tag])
            trace = observe_frozen_client(client, side)
            assert trace == covariance.observe(declared[tag])
            traces[tag] = trace
        assert all(group == exports[0] for group in exports)
        assert covariance.THUNK in exports[0]

        for before, after, receiver, result, *observed in full:
            assert tuple(
                direction(a, b)
                for a, b in zip(declared[before], declared[after], strict=True)
            ) == (receiver, result)
            assert traces[before] + traces[after] == tuple(map(int, observed))
        for before, after, _, *observed in _schedule("covariant_vbase"):
            assert traces["0" + before] + traces["0" + after] == tuple(
                map(int, observed)
            )

        results = []
        for before, after, receiver, result, *observed in basis:
            verified_receiver = not declared[before][0] and declared[after][0]
            verified_result = not declared[before][1] and declared[after][1]
            verified = verified_receiver or verified_result
            declined = (result != "unchanged" and not verified_result) or (
                receiver != "unchanged" and not verified_receiver
            )
            report = compare_stripped_cxx(
                providers[before],
                control if after == "00" else providers[after],
                root,
                headers=True,
                expected=4 if verified else int(declined),
                config=strict,
            )
            assurance = report["analysis_assurance"]["status"]
            assert assurance == ("partial" if declined else "complete")
            assert report["verdict"] == ("BREAKING" if verified else "NO_CHANGE")
            findings = {
                (f["kind"], f["symbol"], f["old_value"], f["new_value"])
                for f in report["changes"]
            }
            wanted = set()
            if verified_receiver:
                wanted.add(
                    ("vtable_thunk_offset_changed", covariance.THUNK, "-24", "8")
                )
            if verified_result:
                wanted.add(
                    ("vtable_thunk_offset_changed", "_ZN7Factory6selectEb", "16", "48")
                )
            assert findings == wanted
            reasons = _declines(report)
            expected = {
                table
                for table, route in (
                    ("_ZTV7Factory", receiver),
                    ("_ZTV6Result", result),
                )
                if route != "unchanged"
                and not (
                    (table == "_ZTV7Factory" and verified_receiver)
                    or (table == "_ZTV6Result" and verified_result)
                )
            }
            assert reasons.keys() == expected
            for axis, (table, route, word, offset, kind) in enumerate(
                (
                    ("_ZTV7Factory", receiver, covariance.vcall_word, 40, "vcall"),
                    ("_ZTV6Result", result, covariance.vbase_word, 0, "vbase"),
                )
            ):
                if table in expected:
                    assert (
                        f"{kind} word at byte offset {offset} changed from "
                        f"{word(declared[before][axis]):+d} to {word(declared[after][axis]):+d}"
                    ) in reasons[table]
            results.append(
                {
                    "pair": [before, after],
                    "directions": [receiver, result],
                    "trace": list(map(int, observed)),
                    "assurance": assurance,
                    "declined": reasons,
                    "findings": report["changes"],
                }
            )
        binary = compare_stripped_cxx(
            providers["00"], providers["10"], root, headers=False, expected=4
        )
        assert binary["changes"][0]["kind"] == "vtable_thunk_offset_changed"
        if compiler == "g++":
            _check_stored(providers["00"], providers["11"], strict, root)
        summary[compiler] = {"traces": traces, "basis": results}
    (tmp_path / "covariant-vbase-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )


def _rejected_companions(
    old: Path,
    changed: Path,
    root: Path,
    strict: Path,
    profile: Profile,
    *,
    hidden_rtti: bool = False,
) -> dict[str, str]:
    library = changed / "libpilot.so"
    companion = changed / "provider.debug"
    valid = companion.read_bytes()
    foreign = old / "provider.debug"
    assert valid != foreign.read_bytes()
    old_notes, changed_notes = (
        _native("readelf", "-n", p / "libpilot.so") for p in (old, changed)
    )
    assert (
        "Build ID:" in old_notes
        and "Build ID:" in changed_notes
        and old_notes != changed_notes
    )

    def assert_unknown(path: Path) -> None:
        elf = parse_elf_metadata(path)
        if hidden_rtti:
            assert "_ZTI6Result" not in (elf.rtti_virtual_base_words or {})
            assert "_ZTI6Result" not in (elf.rtti_verified_virtual_base_offsets or {})
            assert "_ZTV6Result" not in (elf.rtti_local_vtable_sizes or {})
        else:
            assert elf.secondary_covariant_vcalls == {}

    # Resolve the companion afresh, even with an image already memoized.
    shutil.copyfile(foreign, companion)
    try:
        assert_unknown(library)
    finally:
        companion.write_bytes(valid)
    _check_words(library, profile)

    # Recompute the link CRC for the wrong companion. The valid link CRC must
    # not override the mismatch between its build ID and the live image.
    rejected = root / "foreign"
    rejected.mkdir()
    shutil.copyfile(library, rejected / "libpilot.so")
    shutil.copyfile(foreign, rejected / "provider.debug")
    shutil.copyfile(changed / "api.h", rejected / "api.h")
    _native("objcopy", "--remove-section=.gnu_debuglink", rejected / "libpilot.so")
    _native(
        "objcopy",
        f"--add-gnu-debuglink={rejected / 'provider.debug'}",
        rejected / "libpilot.so",
    )
    assert_unknown(rejected / "libpilot.so")
    report = compare_stripped_cxx(
        old,
        rejected,
        rejected,
        headers=True,
        expected=1,
        config=strict,
    )
    assert report["analysis_assurance"]["status"] == "partial"
    reasons = _declines(report)
    if hidden_rtti:
        assert reasons.keys() == {"_ZTV6Result"}
        assert "direct virtual-base word could not be matched" in reasons["_ZTV6Result"]
    else:
        assert reasons.keys() == {"_ZTV7Factory", "_ZN7Factory6selectEb"}
        assert (
            "thunk or secondary address point could not be matched"
            in reasons["_ZTV7Factory"]
        )
        assert "has no matched covariant thunk" in reasons["_ZN7Factory6selectEb"]
    return reasons


def _replay_without_covariant_anchor(
    providers: tuple[Path, Path, Path],
    client: Path,
    strict: Path,
    root: Path,
    *,
    drop_thunk: bool = False,
    verify_restored: bool = False,
) -> list[dict[str, str | list[int]]]:
    root.mkdir()
    stripped = []
    traces = []
    for number, provider in enumerate(providers):
        path = root / str(number)
        path.mkdir()
        library, debug = path / "libpilot.so", path / "provider.debug"
        shutil.copyfile(provider / "libpilot.so", library)
        shutil.copyfile(provider / "api.h", path / "api.h")
        removed = covariance.THUNK if drop_thunk else "_ZTI6Result"
        _native(
            "objcopy", f"--strip-symbol={removed}", provider / "provider.debug", debug
        )
        _native("objcopy", "--remove-section=.gnu_debuglink", library)
        _native("objcopy", f"--add-gnu-debuglink={debug}", library)
        original = parse_elf_metadata(provider / "libpilot.so")
        missing = parse_elf_metadata(library)
        if drop_thunk:
            assert (
                original.secondary_covariant_vcalls
                and not missing.secondary_covariant_vcalls
            )
            assert missing.rtti_virtual_base_words == original.rtti_virtual_base_words
        else:
            assert "_ZTI6Result" in (original.rtti_virtual_base_words or {})
            assert "_ZTI6Result" not in (missing.rtti_virtual_base_words or {})
            assert (
                missing.secondary_covariant_vcalls
                == original.secondary_covariant_vcalls
            )
        assert missing.vtt_entries == original.vtt_entries
        stripped.append(path)
        traces.append(observe_frozen_client(client, path))

    fixture = "unnamed_covariant_thunk" if drop_thunk else "unanchored_covariant_result"
    full = _schedule(fixture)
    basis = _schedule(fixture + "_basis")
    assert len(full) == 4 and len(basis) == 2
    assert {row[2] for row in full} == {row[2] for row in basis} == {"same", "changed"}
    assert {tuple(row) for row in basis} <= {tuple(row) for row in full}
    for before, after, mode, *expected in full:
        left, right = traces[2 * int(before)], traces[2 * int(after)]
        assert ("same" if left == right else "changed") == mode
        assert left + right == tuple(map(int, expected))
    results = []
    for before, after, mode, *expected in basis:
        report = compare_stripped_cxx(
            stripped[2 * int(before)],
            stripped[int(after) + 1],
            root,
            headers=True,
            expected=1,
            config=strict,
        )
        assert report["verdict"] == "NO_CHANGE" and not report["changes"]
        assert report["analysis_assurance"]["status"] == "partial"
        reasons = _declines(report)
        assert reasons.keys() == {"_ZN7Factory6selectEb"}
        reason = reasons["_ZN7Factory6selectEb"]
        expected_reason = (
            "the declared conversion to virtual base Token* has no matched covariant thunk"
            if drop_thunk
            else "result primary vtable could not be matched"
        )
        assert expected_reason in reason
        assert "replay the affected call with a released client" in reason
        results.append(
            {"mode": mode, "trace": list(map(int, expected)), "reason": reason}
        )
    if verify_restored:
        restored = []
        for index, (unanchored, provider) in enumerate(
            zip(stripped, providers, strict=True)
        ):
            verified = root / f"verified-{index}"
            verified.mkdir()
            binary = verified / "libpilot.so"
            companion = verified / "provider.debug"
            shutil.copyfile(unanchored / binary.name, binary)
            shutil.copyfile(unanchored / "api.h", verified / "api.h")
            shutil.copyfile(provider / companion.name, companion)
            _native("objcopy", "--remove-section=.gnu_debuglink", binary)
            _native("objcopy", f"--add-gnu-debuglink={companion}", binary)
            assert observe_frozen_client(client, verified) == traces[index]
            restored.append(verified)
        compatible = compare_stripped_cxx(
            restored[0], restored[1], root, headers=True, expected=0, config=strict
        )
        assert not compatible["changes"]
        incompatible = compare_stripped_cxx(
            restored[0], restored[2], root, headers=True, expected=4, config=strict
        )
        (change,) = incompatible["changes"]
        assert change["kind"] == "vtable_thunk_offset_changed"
        assert change["symbol"] == "_ZN7Factory6selectEb"
    return results


def _reject_wrong_rtti_name(provider: Path, root: Path) -> None:
    # Keep the descriptor, linked symbol, relocations and verified companion
    # unchanged. The resident type name must independently match the anchor.
    wrong = root / "wrong-rtti-name"
    wrong.mkdir()
    library = wrong / "libpilot.so"
    shutil.copyfile(provider / "libpilot.so", library)
    shutil.copyfile(provider / "provider.debug", wrong / "provider.debug")
    section = wrong / "rodata.bin"
    _native("objcopy", f"--dump-section=.rodata={section}", library)
    data = section.read_bytes()
    assert data.count(b"5Token\0") == 1
    section.write_bytes(data.replace(b"5Token\0", b"5Other\0"))
    _native("objcopy", f"--update-section=.rodata={section}", library)
    assert _native("readelf", "-n", library) == _native(
        "readelf", "-n", provider / "libpilot.so"
    )
    recovered = parse_elf_metadata(library)
    assert "_ZTI6Result" not in (recovered.rtti_virtual_base_words or {})
    assert "_ZTI6Result" not in (recovered.rtti_verified_virtual_base_offsets or {})
    assert "_ZTI7Factory" in (recovered.rtti_virtual_base_words or {})


def _reject_wrong_vmi_count(provider: Path, root: Path) -> None:
    # Keep the ELF identity, companion, name, and relocation targets. Only
    # the live count now disagrees with the descriptor's verified size.
    wrong = root / "wrong-vmi-count"
    wrong.mkdir()
    library = wrong / "libpilot.so"
    debug = wrong / "provider.debug"
    shutil.copyfile(provider / "libpilot.so", library)
    shutil.copyfile(provider / "provider.debug", debug)
    with debug.open("rb") as stream:
        (symbol,) = (
            ELFFile(stream)
            .get_section_by_name(".symtab")
            .get_symbol_by_name("_ZTI5Token")
        )
        address = symbol["st_value"] + 20
    with library.open("r+b") as stream:
        (offset,) = ELFFile(stream).address_offsets(address, 4)
        stream.seek(offset)
        assert stream.read(4) == b"\x01\x00\x00\x00"
        stream.seek(offset)
        stream.write(b"\x02\x00\x00\x00")
    assert _native("readelf", "-n", library) == _native(
        "readelf", "-n", provider / "libpilot.so"
    )
    recovered = parse_elf_metadata(library)
    assert "_ZTI6Result" not in (recovered.rtti_virtual_base_words or {})
    assert "_ZTI6Result" not in (recovered.rtti_verified_virtual_base_offsets or {})
    assert "_ZTI7Factory" in (recovered.rtti_virtual_base_words or {})


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
)
@pytest.mark.parametrize(
    ("axis", "local"),
    [
        ("receiver", ("_ZTc*",)),
        ("result", ("_ZTc*",)),
        ("result-rtti", ("_ZTI6Result",)),
        pytest.param("base-rtti", ("_ZTI5Token",), id="base-rtti"),
        pytest.param("base-rtti", ("_ZTI5Token", "_ZTI6Result"), id="both-rtti"),
        pytest.param(
            "leaf-rtti", ("_ZTI5Token", "_ZTI6Result", "_ZTV5Token"), id="leaf-rtti"
        ),
        pytest.param(
            "leaf-rtti",
            ("_ZTI5Token", "_ZTI6Result", "_ZTV5Token", "_ZTS5Token"),
            id="local-leaf-name",
        ),
        pytest.param(
            "si-rtti", ("_ZTI5Token", "_ZTI6Result", "_ZTV5Token"), id="si-rtti"
        ),
        pytest.param(
            "vmi-rtti",
            ("_ZTI5Token", "_ZTI6Result", "_ZTV5Token", "_ZTS5Token"),
            id="vmi-rtti",
        ),
        pytest.param(
            "table-rtti",
            ("_ZTI5Token", "_ZTI6Result", "_ZTV5Token", "_ZTS5Token", "_ZTV6Result"),
            id="table-rtti",
        ),
    ],
)
def test_covariant_vbase_local_replay(
    tmp_path: Path,
    axis: Literal[
        "receiver",
        "result",
        "result-rtti",
        "base-rtti",
        "leaf-rtti",
        "si-rtti",
        "vmi-rtti",
        "table-rtti",
    ],
    local: tuple[str, ...],
):
    if not all(
        shutil.which(tool)
        for tool in ("g++", "clang++", "nm", "objcopy", "objdump", "readelf", "strip")
    ):
        pytest.skip("local covariant replay needs GCC, Clang and binutils")
    hidden_rtti = axis.endswith("-rtti")
    nonleaf = axis in {"si-rtti", "vmi-rtti", "table-rtti"}
    fixture = (
        "local_covariant_nonleaf_rtti"
        if nonleaf and axis != "table-rtti"
        else f"local_covariant_{axis.replace('-', '_')}"
    )
    source = SRC
    if nonleaf:
        source = tmp_path / "source"
        source.mkdir()
        provider = SRC / "provider.cc"
        shutil.copyfile(provider, source / provider.name)
        base = (
            "struct BaseData { virtual unsigned token() { return 11; } };"
            if axis == "si-rtti"
            else "struct BaseData { unsigned filler; };"
        )
        header = (SRC / "api.h").read_text(encoding="utf-8")
        assert header.count("struct Token {") == 1
        (source / "api.h").write_text(
            header.replace("struct Token {", base + "\nstruct Token : BaseData {"),
            encoding="utf-8",
        )
    full, basis = _schedule(fixture), _schedule(fixture + "_basis")
    changed = (axis == "receiver", axis != "receiver")
    word_for = covariance.vcall_word if axis == "receiver" else covariance.vbase_word
    table = "_ZTV7Factory" if axis == "receiver" else "_ZTV6Result"
    assert len(full) == 4 and len(basis) == 3
    assert len({row[2] for row in basis}) == 3
    assert {tuple(row) for row in basis} <= {tuple(row) for row in full}

    strict = tmp_path / "strict.yml"
    strict.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    client = None
    summary = {}
    for compiler in ("g++", "clang++"):
        root = tmp_path / compiler
        root.mkdir()
        unit = root / "provider.s"
        _native(
            compiler,
            "-fPIC",
            "-fvisibility-inlines-hidden",
            "-O0",
            "-S",
            source / "provider.cc",
            "-o",
            unit,
        )
        assembly = unit.read_text(encoding="utf-8")
        if nonleaf:
            descriptor = assembly.split("_ZTI5Token:\n", 1)[1].splitlines()[0]
            expected_kind = (
                "__si_class_type_infoE"
                if axis == "si-rtti"
                else "__vmi_class_type_infoE"
            )
            assert expected_kind in descriptor
        old = _provider(
            root / "released",
            compiler,
            assembly,
            (False, False),
            local=local,
            source=source,
        )
        control = _provider(
            root / "relinked",
            compiler,
            assembly,
            (False, False),
            local=local,
            relink=True,
            source=source,
        )
        adjusted = _provider(
            root / "adjusted", compiler, assembly, changed, local=local, source=source
        )
        if client is None:
            client = compile_frozen_client(
                old,
                "client",
                (SRC / "client.cc").read_text(encoding="utf-8"),
                extra_flags=("-I", str(source)),
            )
        traces = []
        exports = []
        for provider, bit in ((old, False), (control, False), (adjusted, True)):
            profile = changed if bit else (False, False)
            _check_words(provider / "libpilot.so", profile)
            names = set(
                _native(
                    "nm", "-D", "--defined-only", "-j", provider / "libpilot.so"
                ).splitlines()
            )
            debug_names = _native("nm", "--defined-only", provider / "provider.debug")
            if hidden_rtti:
                assert not names.intersection(local) and covariance.THUNK in names
                debug_rows = _native(
                    "readelf", "--wide", "--syms", provider / "provider.debug"
                )
                local_objects = {
                    fields[-1]
                    for line in debug_rows.splitlines()
                    if len(fields := line.split()) >= 8
                    and fields[3:5] == ["OBJECT", "LOCAL"]
                }
                assert set(local) <= local_objects
                elf = parse_elf_metadata(provider / "libpilot.so")
                assert "_ZTI6Result" not in (elf.rtti_access or {})
                assert "_ZTI6Result" not in (elf.rtti_base_offsets or {})
            else:
                assert not any(name.startswith("_ZTc") for name in names)
                assert f" t {covariance.THUNK}" in debug_names
            exports.append(names)
            trace = observe_frozen_client(client, provider)
            assert trace == covariance.observe(profile)
            traces.append(trace)
        assert exports[0] == exports[1] == exports[2]

        for before, after, kind, *observed in full:
            left, right = int(before), int(after)
            assert direction(bool(left), bool(right)) == kind
            assert traces[2 * left] + traces[2 * right] == tuple(map(int, observed))

        results = []
        for before, after, kind, *observed in basis:
            left, right = int(before), int(after)
            verified = (left, right) == (0, 1)
            declined = left != right and not verified
            report = compare_stripped_cxx(
                (old, adjusted)[left],
                (control, adjusted)[right],
                root,
                headers=True,
                expected=4 if verified else int(declined),
                config=strict,
            )
            assurance = report["analysis_assurance"]["status"]
            assert assurance == ("partial" if declined else "complete")
            assert report["verdict"] == ("BREAKING" if verified else "NO_CHANGE")
            if verified:
                (finding,) = report["changes"]
                assert finding["kind"] == "vtable_thunk_offset_changed"
                assert finding["symbol"] == (
                    covariance.THUNK if axis == "receiver" else "_ZN7Factory6selectEb"
                )
            else:
                assert not report["changes"]
            reasons = _declines(report)
            assert reasons.keys() == ({table} if declined else set())
            if reasons:
                message = (
                    "Covariant receiver slot at byte offset 80: vcall word at byte offset 40"
                    if axis == "receiver"
                    else "vbase word at byte offset 0"
                )
                assert (
                    f"{message} changed from {word_for(bool(left)):+d} to {word_for(bool(right)):+d}"
                ) in reasons[table]
            results.append(
                {
                    "pair": before + after,
                    "direction": kind,
                    "trace": list(map(int, observed)),
                    "assurance": assurance,
                    "declined": reasons,
                    "findings": report["changes"],
                }
            )
        if axis == "receiver":
            binary = compare_stripped_cxx(
                old, adjusted, root, headers=False, expected=4
            )
            assert binary["changes"][0]["kind"] == "vtable_thunk_offset_changed"
        summary[compiler] = {
            "basis": results,
            "foreign_companion": _rejected_companions(
                old, adjusted, root, strict, changed, hidden_rtti=hidden_rtti
            ),
        }
        if axis in {"leaf-rtti", "si-rtti", "vmi-rtti"}:
            _reject_wrong_rtti_name(adjusted, root)
        if axis == "vmi-rtti":
            _reject_wrong_vmi_count(adjusted, root)
        if axis == "table-rtti" and compiler == "g++":
            _check_stored(old, adjusted, strict, root, local_table=True)
        if axis == "table-rtti":
            summary[compiler]["unanchored_result"] = _replay_without_covariant_anchor(
                (old, control, adjusted),
                client,
                strict,
                root / "without-result-rtti",
                verify_restored=True,
            )
        if axis == "result":
            summary[compiler]["unnamed_thunk"] = _replay_without_covariant_anchor(
                (old, control, adjusted),
                client,
                strict,
                root / "without-thunk-name",
                drop_thunk=True,
                verify_restored=True,
            )
    title = "both-rtti" if axis == "base-rtti" and len(local) == 2 else axis
    if axis == "leaf-rtti" and "_ZTS5Token" in local:
        title = "local-leaf-name"
    (tmp_path / f"local-covariant-{title}-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
