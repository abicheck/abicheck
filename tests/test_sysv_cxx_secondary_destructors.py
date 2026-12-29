# SPDX-License-Identifier: Apache-2.0
"""Independent symbol and released-client checks for secondary destructors."""

from __future__ import annotations

import csv
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.secondary_destructor_slots import check_secondary_destructor_slots
from abicheck.elf_metadata import parse_elf_metadata
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType
from abicheck.model.secondary_destructors import SlotPair
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model import (
    sysv_cxx_secondary_destructors as destructors,
    sysv_cxx_vtt_lifetime as matrix,
)
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

ROOT = Path(__file__).parent
SRC = ROOT / "data/secondary_destructor_thunks"
FIXTURES = ROOT.parent / "formal/fixtures"

_VIRTUAL_SLOTS = (64, *destructors.VIRTUAL_SYMBOLS)


@pytest.mark.parametrize(
    ("old_slots", "new_slots", "new_word", "expected"),
    [
        (_VIRTUAL_SLOTS, _VIRTUAL_SLOTS, -8, None),
        (
            _VIRTUAL_SLOTS,
            _VIRTUAL_SLOTS,
            None,
            "vcall word at byte offset 40 could not be read on both sides",
        ),
        (
            _VIRTUAL_SLOTS,
            None,
            -8,
            "address point for adjustment -8 could not be matched on both sides",
        ),
        (
            _VIRTUAL_SLOTS,
            (72, *destructors.VIRTUAL_SYMBOLS),
            -8,
            "address point for adjustment -8 could not be matched on both sides",
        ),
        ((64, None, None), (64, "another_complete_thunk", None), -8, None),
    ],
)
def test_coverage_requires_a_corroborated_secondary_destructor_address_point(
    old_slots: SlotPair | None,
    new_slots: SlotPair | None,
    new_word: int | None,
    expected: str | None,
) -> None:
    table = "_ZTV1D"
    exports = [
        ElfSymbol(table, sym_type=SymbolType.OBJECT, size=96),
        *(ElfSymbol(name) for name in destructors.VIRTUAL_SYMBOLS),
    ]

    def snapshot(version: str, slots: SlotPair | None, word: int | None) -> AbiSnapshot:
        return AbiSnapshot(
            library="libpilot.so",
            version=version,
            elf=ElfMetadata(
                symbols=exports,
                secondary_destructor_slots={table: {"8": slots}} if slots else None,
                secondary_destructor_vcalls={table: {"40": word}}
                if word is not None
                else None,
            ),
        )

    result = compare(
        snapshot("old", old_slots, -8), snapshot("new", new_slots, new_word)
    )
    assert not result.changes
    detector = next(d for d in result.detector_results if d.name == "elf_layout")
    assert len(detector.declined) == int(expected is not None)
    if expected is not None:
        entity, reason = detector.declined[0]
        assert entity == table and reason.startswith(f"Secondary destructor {expected}")


@pytest.mark.parametrize(
    ("accessors", "expected"),
    [
        ([ElfSymbol("trace", sym_type=SymbolType.FUNC)], True),
        ([], False),
        ([ElfSymbol("trace", sym_type=SymbolType.OBJECT)], False),
        (
            [
                ElfSymbol("trace", sym_type=SymbolType.FUNC, version="V1"),
                ElfSymbol("trace", sym_type=SymbolType.FUNC, version="V2"),
            ],
            False,
        ),
    ],
)
def test_destructor_state_effect_requires_an_unambiguous_retained_accessor(
    accessors: list[ElfSymbol], expected: bool
) -> None:
    table = "_ZTV1D"
    exports = [
        ElfSymbol(table, sym_type=SymbolType.OBJECT),
        *(ElfSymbol(name) for name in destructors.SYMBOLS),
    ]
    complete, deleting = destructors.SYMBOLS
    old = ElfMetadata(
        symbols=[*exports, *accessors],
        secondary_destructor_slots={table: {"8": (48, complete, deleting)}},
        secondary_destructor_prefixes={table: {"48": "plain", "56": "plain"}},
    )
    new = ElfMetadata(
        symbols=[*exports, ElfSymbol("trace", sym_type=SymbolType.FUNC)],
        secondary_destructor_slots={table: {"8": (48, None, deleting)}},
        secondary_destructor_prefixes={table: {"48": "5:trace", "56": "plain"}},
    )
    changes = check_secondary_destructor_slots(old, new, {table})
    assert [change.kind for change in changes] == (
        [ChangeKind.SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED] if expected else []
    )
    if expected:
        assert changes[0].field_name == "D1 slot at byte offset 48"
        assert changes[0].new_value == "10 × state + 5"


def _rows(suffix: str = "") -> list[list[str]]:
    with (FIXTURES / f"sysv_cxx_secondary_destructors{suffix}.csv").open(
        encoding="utf-8"
    ) as stream:
        return list(csv.reader(stream))


@pytest.mark.parametrize("virtual", [False, True], ids=["fixed", "virtual"])
def test_secondary_destructor_schedule_matches_lean(virtual: bool):
    suffix = "_virtual" if virtual else ""
    full, basis = _rows(suffix), _rows(suffix + "_basis")
    assert len(full) == len(matrix.EDITS) == 16 and len(basis) == 9
    assert {tuple(r) for r in basis} <= {tuple(r) for r in full}
    assert len({tuple(r[2:4]) for r in basis}) == 9
    for row, (old, new) in zip(full, matrix.EDITS, strict=True):
        assert row[:2] == [matrix.label(old), matrix.label(new)]
        assert row[2:4] == [
            matrix.direction(o, n) for o, n in zip(old, new, strict=True)
        ]
        assert tuple(map(int, row[4:])) == destructors.trace(
            old, virtual=virtual
        ) + destructors.trace(new, virtual=virtual)


def _run(*args: str | Path) -> str:
    run = subprocess.run(args, capture_output=True, text=True, check=True, timeout=30)
    return run.stdout


def _exports(library: Path) -> set[str]:
    return set(_run("nm", "-D", "--defined-only", "-j", library).splitlines())


def _check_slots(library: Path, expected: dict[int, str]) -> None:
    symbols = {
        fields[2]: int(fields[0], 16)
        for line in _run("nm", "--defined-only", library).splitlines()
        if len(fields := line.split()) == 3
    }
    relocations = {
        int(fields[0], 16): fields
        for line in _run("readelf", "-Wr", library).splitlines()
        if len(fields := line.split()) >= 4 and fields[2].startswith("R_X86_64_")
    }
    address = symbols["_ZTV1D"]
    for offset, name in expected.items():
        row = relocations[address + offset]
        if row[2] == "R_X86_64_RELATIVE":
            assert int(row[3], 16) == symbols[name]
        else:
            assert row[2] == "R_X86_64_64" and row[4:7] == [name, "+", "0"]


def _build(
    folder: Path,
    compiler: str,
    assembly: str,
    *,
    retarget: matrix.Profile = (False, False),
    hide: matrix.Profile = (False, False),
    symbolic: bool = False,
    equivalent: bool = False,
    retain_symbols: bool = False,
    debuglink: bool = False,
    virtual: bool = False,
    vcall_word: int | None = None,
) -> Path:
    folder.mkdir()
    primary = ("_ZN1DD1Ev", "_ZN1DD0Ev")
    symbol = "_ZTV1D:\n"
    prefix, tail = assembly.split(symbol, 1)
    lines = tail.splitlines(keepends=True)
    symbols = destructors.VIRTUAL_SYMBOLS if virtual else destructors.SYMBOLS
    layout = ("0", "_ZTI1D", *primary, "-8", "_ZTI1D", *symbols)
    if virtual:
        layout = ("8", *layout[:4], "-8", *layout[4:])
    assert [line.split() for line in lines[: len(layout)]] == [
        [".quad", name] for name in layout
    ]
    if vcall_word is not None:
        assert virtual
        lines[5] = f"\t.quad\t{vcall_word}\n"
    targets = tuple(
        replacement if changed else original
        for original, replacement, changed in zip(
            symbols, destructors.ALTERNATES, retarget, strict=True
        )
    )
    if equivalent:
        targets = destructors.EQUIVALENTS
    for index, name in enumerate(targets, len(layout) - 2):
        lines[index] = f"\t.quad\t{name}\n"
    unit, lib = folder / "provider.s", folder / "libpilot.so"
    unit.write_text(prefix + symbol + "".join(lines), encoding="utf-8")
    header = (SRC / "api.hpp").read_text(encoding="utf-8")
    (folder / "api.h").write_text(
        ("#define VIRTUAL_SECONDARY 1\n" if virtual else "")
        + ("#define VCALL_WITNESS 1\n" if vcall_word is not None else "")
        + header,
        encoding="utf-8",
    )
    flags = []
    if symbolic:
        flags.append(
            "-Wl,-Bsymbolic-functions" if vcall_word is not None else "-Wl,-Bsymbolic"
        )
    hidden = [s for s, absent in zip(symbols, hide, strict=True) if absent]
    if hidden:
        script = folder / "exports.map"
        script.write_text("{ local: " + "; ".join(hidden) + "; };\n", encoding="utf-8")
        flags.append(f"-Wl,--version-script={script}")
    _run(compiler, "-shared", unit, *flags, "-o", lib)
    _check_slots(
        lib,
        {
            layout.index(original) * 8: target
            for original, target in zip(
                (*primary, *symbols), (*primary, *targets), strict=True
            )
        },
    )
    if debuglink:
        companion = folder / "provider.debug"
        _run("objcopy", "--only-keep-debug", lib, companion)
    _run("strip", "--strip-debug" if retain_symbols else "--strip-all", lib)
    if debuglink:
        _run("objcopy", f"--add-gnu-debuglink={companion}", lib)
    return folder


def _loader_witnesses(old: Path, symbols: tuple[str, ...]) -> dict[str, Path]:
    return {
        symbol: compile_frozen_client(
            old,
            f"need-{index}",
            f'extern "C" void thunk(void*) asm("{symbol}");\n'
            "int main() { void (*volatile slot)(void*) = &thunk; return slot ? 0 : 1; }\n",
        )
        for index, symbol in enumerate(symbols)
    }


@pytest.mark.integration
@pytest.mark.parametrize("virtual", [False, True], ids=["fixed", "virtual"])
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
)
def test_secondary_destructor_native_replay(tmp_path: Path, virtual: bool):
    if not all(
        shutil.which(tool)
        for tool in ("g++", "clang++", "nm", "objcopy", "readelf", "strip")
    ):
        pytest.skip("secondary destructor replay needs GCC, Clang and binutils")
    assemblies = {}
    defines = ("-DVIRTUAL_SECONDARY",) if virtual else ()
    thunks = destructors.VIRTUAL_SYMBOLS if virtual else destructors.SYMBOLS
    complete_offset = 64 if virtual else 48
    for compiler in ("g++", "clang++"):
        assembly = tmp_path / f"{compiler}.s"
        _run(
            compiler,
            "-std=c++17",
            "-O0",
            "-fPIC",
            "-fvisibility-inlines-hidden",
            *defines,
            "-S",
            SRC / "provider.cc",
            "-o",
            assembly,
        )
        assemblies[compiler] = assembly.read_text(encoding="utf-8")
    base = False, False
    old = _build(tmp_path / "released", "g++", assemblies["g++"], virtual=virtual)
    old_symbols = _exports(old / "libpilot.so")
    assert set(thunks) <= old_symbols
    client = compile_frozen_client(
        old,
        "client",
        (SRC / "client.cc").read_text(encoding="utf-8"),
        extra_flags=("-I", str(SRC), *defines),
    )
    assert "[./libpilot.so]" in _run("readelf", "-d", client)
    witnesses = _loader_witnesses(old, thunks)
    strict = tmp_path / "strict.yml"
    strict.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    baseline_facts = parse_elf_metadata(old / "libpilot.so")
    assert baseline_facts.secondary_destructor_slots == {
        "_ZTV1D": {"8": (complete_offset, *thunks)}
    }
    stored = tmp_path / "released.json"
    save_snapshot(
        AbiSnapshot(library="libpilot.so", version="old", elf=baseline_facts), stored
    )
    assert (
        load_snapshot(stored).elf.secondary_destructor_slots
        == baseline_facts.secondary_destructor_slots
    )

    visibility = {}
    for (label, *flags), profile in zip(
        _rows("_symbols"), matrix.PROFILES, strict=True
    ):
        assert label == matrix.label(profile)
        candidate = _build(
            tmp_path / f"exports-{label}",
            "g++",
            assemblies["g++"],
            hide=profile,
            symbolic=profile == base,
            virtual=virtual,
        )
        symbols = _exports(candidate / "libpilot.so")
        available = tuple(s in symbols for s in thunks)
        assert available == tuple(bool(int(flag)) for flag in flags)
        kept_trace = observe_frozen_client(client, candidate)
        assert kept_trace == destructors.trace(base, virtual=virtual)
        removed = {
            s for s, present in zip(thunks, available, strict=True) if not present
        }
        assert symbols == old_symbols - removed
        exits = {}
        for symbol, witness in witnesses.items():
            loader = subprocess.run(
                [witness], cwd=candidate, capture_output=True, text=True, timeout=10
            )
            if symbol in removed:
                assert loader.returncode == 127
                assert f"undefined symbol: {symbol}" in loader.stderr
            else:
                assert loader.returncode == 0
            exits[symbol] = loader.returncode
        report = compare_stripped_cxx(
            old,
            candidate,
            candidate,
            headers=False,
            expected=4 if removed else 1,
            unconfirmed_kinds=("symbolic_binding_mode_changed",)
            if profile == base
            else (),
        )
        findings = {
            row["symbol"]: row["description"]
            for row in report["changes"]
            if row["kind"] == "vtable_thunk_set_changed"
        }
        assert set(findings) == {
            target
            for symbol, target in zip(thunks, ("_ZN1DD1Ev", "_ZN1DD0Ev"), strict=True)
            if symbol in removed
        }
        assert all("exported thunk removed" in detail for detail in findings.values())
        if profile == base:
            control = compare_stripped_cxx(
                old, candidate, candidate, headers=True, expected=0, config=strict
            )
            assert control["analysis_assurance"]["status"] == "complete"
        visibility[label] = {
            "available": available,
            "trace": kept_trace,
            "l0": report["verdict"],
            "diagnostics": findings,
            "loader_codes": exits,
        }

    hidden = {}
    for compiler, assembly in assemblies.items():
        anchor = (
            old
            if compiler == "g++"
            else _build(
                tmp_path / "clang-released", compiler, assembly, virtual=virtual
            )
        )
        symbols = _exports(anchor / "libpilot.so")
        traces = {}
        for profile in matrix.PROFILES:
            label = matrix.label(profile)
            candidate = _build(
                tmp_path / f"{compiler}-targets-{label}",
                compiler,
                assembly,
                retarget=profile,
                equivalent=profile == base,
                retain_symbols=profile == base,
                debuglink=profile == (True, False),
                virtual=virtual,
            )
            assert _exports(candidate / "libpilot.so") == symbols
            measured = observe_frozen_client(client, candidate)
            assert measured == destructors.trace(profile, virtual=virtual)
            positive = profile != base
            report = compare_stripped_cxx(
                anchor,
                candidate,
                candidate,
                headers=True,
                expected=0 if positive else 1,
                config=strict,
            )
            assurance = report["analysis_assurance"]
            reasons = next(d for d in report["detectors"] if d["name"] == "elf_layout")[
                "declined"
            ]
            assert report["verdict"] == (
                "COMPATIBLE_WITH_RISK" if positive else "NO_CHANGE"
            )
            assert assurance["status"] == ("complete" if positive else "partial")
            assert len(reasons) == (0 if positive else 2)
            expected = [
                {
                    "kind": "secondary_destructor_entry_effect_changed",
                    "symbol": "_ZTV1D",
                    "field_name": f"{kind} slot at byte offset {offset}",
                    "description": f"Secondary destructor {kind} at byte offset {offset} in _ZTV1D "
                    "changed its entry effect on state read by trace from "
                    f"'receiver adjustment only' to '10 × state + {digit}'.",
                    "old_value": "receiver adjustment only",
                    "new_value": f"10 × state + {digit}",
                }
                for enabled, (kind, offset, digit) in zip(
                    profile,
                    (("D1", complete_offset, 5), ("D0", complete_offset + 8, 6)),
                    strict=True,
                )
                if enabled
            ]
            elf_only = candidate / "elf-only"
            elf_only.mkdir()
            # Remove the static table and companion pointer while preserving
            # executable and data sections consumed by the detector.
            _run(
                "objcopy",
                "--strip-all",
                "--remove-section=.gnu_debuglink",
                candidate / "libpilot.so",
                elf_only / "libpilot.so",
            )
            baseline = compare_stripped_cxx(
                anchor,
                elf_only,
                candidate,
                headers=False,
                expected=1,
                unconfirmed_kinds=("secondary_destructor_entry_effect_changed",)
                if positive
                else (),
            )
            fields = (
                "kind",
                "symbol",
                "field_name",
                "description",
                "old_value",
                "new_value",
            )
            for compared in (report, baseline):
                findings = [
                    {key: change[key] for key in fields}
                    for change in compared["changes"]
                ]
                assert findings == expected
                if positive:
                    assert {finding["kind"] for finding in findings} == {
                        ChangeKind.SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED
                    }
            if not positive:
                assert all("equivalent" in reason["reason"] for reason in reasons)
            traces[label] = {
                "native": measured,
                "l2": report["verdict"],
                "assurance": assurance["status"],
                "declined": reasons,
                "findings": expected,
                "l0": baseline["verdict"],
            }
        for old_id, new_id, _, _, *trace in _rows("_virtual" if virtual else ""):
            assert traces[old_id]["native"] + traces[new_id]["native"] == tuple(
                map(int, trace)
            )
        hidden[compiler] = traces
    report_name = "virtual-secondary-destructor" if virtual else "secondary-destructor"
    (tmp_path / f"{report_name}-summary.json").write_text(
        json.dumps({"exports": visibility, "hidden": hidden}, indent=2) + "\n",
        encoding="utf-8",
    )


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
)
def test_secondary_destructor_vcall_native_replay(tmp_path: Path):
    if not all(
        shutil.which(tool)
        for tool in ("g++", "clang++", "nm", "objdump", "readelf", "strip")
    ):
        pytest.skip("secondary destructor vcall replay needs GCC, Clang and binutils")
    strict = tmp_path / "strict.yml"
    strict.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    full, basis = _rows("_vcall"), _rows("_vcall_basis")
    assert {tuple(row[:2]) for row in full} == set(
        (str(a), str(b)) for a in range(2) for b in range(2)
    ) and len(full) == 4
    assert {tuple(row) for row in basis} <= {tuple(row) for row in full}
    assert len(basis) == len({row[2] for row in basis}) == 3
    assert {row[2] for row in basis} == {row[2] for row in full}
    defines = ("-DVIRTUAL_SECONDARY", "-DVCALL_WITNESS")
    summary = {}
    client = None
    for compiler in ("g++", "clang++"):
        assembly = tmp_path / f"{compiler}.s"
        _run(
            compiler,
            "-O0",
            "-fPIC",
            "-fvisibility-inlines-hidden",
            *defines,
            "-S",
            SRC / "provider.cc",
            "-o",
            assembly,
        )
        source = assembly.read_text(encoding="utf-8")
        root = tmp_path / compiler
        root.mkdir()
        old = _build(root / "released", compiler, source, virtual=True, vcall_word=-8)
        if client is None:
            client = compile_frozen_client(
                old,
                "vcall-client",
                (SRC / "vcall_client.cc").read_text(encoding="utf-8"),
                extra_flags=("-I", str(SRC), *defines),
            )
        assert "[./libpilot.so]" in _run("readelf", "-d", client)
        exports = _exports(old / "libpilot.so")
        candidates = [
            _build(
                root / label,
                compiler,
                source,
                virtual=True,
                vcall_word=destructors.vcall_word(bool(profile)),
                symbolic=not profile,
            )
            for profile, label in enumerate(("original", "adjusted"))
        ]
        measured = []
        for profile, provider in enumerate(candidates):
            library = provider / "libpilot.so"
            assert _exports(library) == exports
            address = next(
                int(fields[0], 16)
                for line in _run("nm", "-D", "--defined-only", library).splitlines()
                if (fields := line.split())[-1] == "_ZTV1D"
            )
            raw = _run(
                "objdump",
                "-s",
                f"--start-address={address + 40}",
                f"--stop-address={address + 48}",
                library,
            )
            expected = "08000000 00000000" if profile else "f8ffffff ffffffff"
            assert any(expected in line for line in raw.splitlines())
            facts = parse_elf_metadata(library)
            assert facts.secondary_destructor_slots == {
                "_ZTV1D": {"8": (64, *destructors.VIRTUAL_SYMBOLS)}
            }
            assert facts.secondary_destructor_vcalls == {
                "_ZTV1D": {"40": destructors.vcall_word(bool(profile))}
            }
            snap = provider / "stored.json"
            save_snapshot(
                AbiSnapshot(library="libpilot.so", version="candidate", elf=facts), snap
            )
            roundtrip = load_snapshot(snap).elf
            assert roundtrip is not None
            assert (
                roundtrip.secondary_destructor_vcalls
                == facts.secondary_destructor_vcalls
            )
            measured.append(observe_frozen_client(client, provider))
            assert measured[-1] == destructors.vcall_trace(bool(profile))
        assert observe_frozen_client(client, old) == measured[0]
        checks = []
        for before, after, direction, *trace in full:
            left, right = int(before), int(after)
            verified = (left, right) == (0, 1)
            declined = left != right and not verified
            assert direction == matrix.direction(bool(left), bool(right))
            # Reuse the released binary on the unchanged side so the control
            # compares independent links with different relocation forms.
            report = compare_stripped_cxx(
                old if not left else candidates[left],
                candidates[right],
                root,
                headers=True,
                expected=4 if verified else int(declined),
                config=strict,
            )
            assert measured[left] + measured[right] == tuple(map(int, trace))
            assert report["verdict"] == ("BREAKING" if verified else "NO_CHANGE")
            if verified:
                (finding,) = report["changes"]
                assert finding["kind"] == "vtable_thunk_offset_changed"
                assert finding["symbol"] == "_ZTv0_n24_N1DD1Ev"
                assert finding["old_value"] == "-8" and finding["new_value"] == "8"
            else:
                assert not report["changes"]
            status = report["analysis_assurance"]["status"]
            assert status == ("partial" if declined else "complete")
            reasons = next(
                (
                    d["declined"]
                    for d in report["detectors"]
                    if d["name"] == "elf_layout"
                ),
                [],
            )
            assert len(reasons) == int(declined)
            if reasons:
                assert reasons[0]["entity"] == "_ZTV1D"
                assert (
                    "Secondary destructor vcall word at byte offset 40 changed from "
                    f"{destructors.vcall_word(bool(left)):+d} to "
                    f"{destructors.vcall_word(bool(right)):+d}"
                ) in reasons[0]["reason"]
            checks.append(
                {
                    "profile": before + after,
                    "direction": direction,
                    "trace": measured[left] + measured[right],
                    "l2": report["verdict"],
                    "assurance": status,
                    "declined": reasons,
                    "findings": report["changes"],
                }
            )
        compatible = compare_stripped_cxx(
            old, candidates[0], root, headers=False, expected=1
        )
        assert not compatible["changes"]
        binary = compare_stripped_cxx(
            old, candidates[1], root, headers=False, expected=4
        )
        assert binary["changes"][0]["kind"] == "vtable_thunk_offset_changed"
        if compiler == "g++":
            _check_stored_vcall_evidence(old, candidates[1], strict, root)
        summary[compiler] = checks
    (tmp_path / "secondary-destructor-vcall-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )


def _check_stored_vcall_evidence(
    old: Path, adjusted: Path, strict: Path, root: Path
) -> None:
    snapshots = []
    for folder in (old, adjusted):
        snapshot = folder / "l2-snapshot.json"
        _cli(
            "dump",
            folder / "libpilot.so",
            "-H",
            folder / "api.h",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
            "-o",
            snapshot,
        )
        snapshots.append(snapshot)
    report = root / "stored-report.json"
    _cli(
        "compare",
        *snapshots,
        "--depth",
        "headers",
        "--config",
        strict,
        "-o",
        f"json={report}",
        expected=4,
    )
    doc = json.loads(report.read_text())
    assert doc["verdict"] == "BREAKING"
    assert doc["analysis_assurance"]["status"] == "complete"
    assert doc["changes"][0]["kind"] == "vtable_thunk_offset_changed"

    legacy = json.loads(snapshots[0].read_text())
    extensions = legacy["sections"]["binary"]["extensions"]
    assert extensions.pop("abicheck.elf_secondary_verified_vcall_tops") == {
        "_ZTV1D": {"64": -8}
    }
    assert extensions.pop("abicheck.elf_secondary_destructor_vcalls") == {
        "_ZTV1D": {"40": -8}
    }
    baseline = root / "legacy.json"
    baseline.write_text(json.dumps(legacy), encoding="utf-8")
    assert load_snapshot(baseline).elf.secondary_destructor_vcalls is None
    _cli(
        "compare",
        baseline,
        snapshots[1],
        "--depth",
        "headers",
        "--config",
        strict,
        "-o",
        f"json={report}",
        expected=1,
    )
    doc = json.loads(report.read_text())
    assert doc["verdict"] == "NO_CHANGE"
    assert doc["analysis_assurance"]["status"] == "partial"
    detector = next(d for d in doc["detectors"] if d["name"] == "elf_layout")
    assert (
        "vcall word at byte offset 40 could not be read on both sides"
        in detector["declined"][0]["reason"]
    )
