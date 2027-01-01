# SPDX-License-Identifier: Apache-2.0
"""SysV §3.2.3 signed int/long RDI payload and complete L1 findings."""

from __future__ import annotations

import json
import os
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.run.c_abi_l2 import native_glibc_version

_TYPES = ("int", "long", "long int")
_CET = {"none": set(), "branch": {"IBT"}, "return": {"SHSTK"}, "full": {"IBT", "SHSTK"}}
_MASK = (1 << 32) - 1
_WORDS = tuple(
    lo + (hi << 32)
    for lo, hi in product(
        (0, 1, 0x7FFFFFFF, 0x80000000, _MASK),
        (0, 1, 0x7FFFFFFF, 0x80000000, 0xDA7A5EED, _MASK),
    )
)
_KEYS = (
    "kind symbol description old_value new_value review_evidence severity operation "
    "entity finding_id canonical_finding_id recommended_action evidence_status impact "
    "remediation reachability_state contract_relevance contract_reason_code "
    "contract_assurance compatibility_evaluation_status compatibility_decision "
    "gate_contribution contract_evidence_refs"
).split()


def _decode(spelling: str, word: int) -> int:
    return int.from_bytes(
        word.to_bytes(8, "little")[: 4 if spelling == "int" else 8],
        "little",
        signed=True,
    )


_Reports = dict[tuple[str, str], tuple[str, ...]]
_Basis = dict[tuple[str, str], list[int]]


def _reports() -> tuple[_Reports, _Basis]:
    table = (
        Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_integer_excess.tsv"
    )
    reports: _Reports = {}
    basis: _Basis = {}
    outcomes = set()
    seen = set()
    for line in table.read_text(encoding="utf-8").splitlines():
        a, b, raw, old, new, role, *fields = line.split("\t")
        word = int(raw)
        assert (a, b, word) not in seen
        seen.add((a, b, word))
        assert (int(old), int(new)) == (_decode(a, word), _decode(b, word))
        assert reports.setdefault((a, b), tuple(fields)) == tuple(fields)
        outcomes.add((tuple(fields), old != new))
        assert role in {"basis", "extra"}
        if role == "basis":
            basis.setdefault((a, b), []).append(word)
    assert seen == set(product(_TYPES, _TYPES, (_MASK, (1 << 64) - 1)))
    assert len(outcomes) == 9
    assert len(set(reports.values())) == 5
    assert sum(map(len, basis.values())) == len(outcomes)
    assert {
        (reports[a, b], _decode(a, w) != _decode(b, w))
        for (a, b), words in basis.items()
        for w in words
    } == outcomes
    return reports, basis


def _assert_decl(path: Path, spelling: str, result: str, cet: str) -> None:
    from elftools.elf.elffile import ELFFile

    from abicheck.extract.elf_notes import (
        decode_gnu_property_desc,
        iter_gnu_property_descs,
    )

    with path.open("rb") as stream:
        elf = ELFFile(stream)
        assert elf.elfclass == 64 and elf.little_endian
        assert elf["e_machine"] == "EM_X86_64" and elf["e_type"] == "ET_DYN"
        properties = {
            feature
            for desc in iter_gnu_property_descs(elf)
            for feature in decode_gnu_property_desc(desc, elf.little_endian)
        }
        assert properties & {"IBT", "SHSTK"} == _CET[cet]
        symbols = elf.get_section_by_name(".dynsym")
        (export,) = symbols.get_symbol_by_name("receive")
        assert export["st_info"]["type"] == "STT_FUNC"
        assert export["st_info"]["bind"] == "STB_GLOBAL"
        assert export["st_other"]["visibility"] == "STV_DEFAULT"
        assert export["st_shndx"] != "SHN_UNDEF"
        (unit,) = elf.get_dwarf_info().iter_CUs()
        (fn,) = (die for die in unit.iter_DIEs() if die.tag == "DW_TAG_subprogram")
        assert fn.attributes["DW_AT_name"].value == b"receive"
        assert fn.attributes["DW_AT_external"].value
        (param,) = (
            die for die in fn.iter_children() if die.tag == "DW_TAG_formal_parameter"
        )
        for die, name in ((fn, result), (param, spelling)):
            base = die.get_DIE_from_attribute("DW_AT_type")
            assert base.tag == "DW_TAG_base_type"
            assert base.attributes["DW_AT_name"].value == name.encode("ascii")
            assert base.attributes["DW_AT_encoding"].value == 5  # DW_ATE_signed
            assert base.attributes["DW_AT_byte_size"].value == (
                4 if name == "int" else 8
            )


def _build(root: Path, cc: str, spelling: str, body: str, *, cet: str = "none") -> Path:
    root.mkdir()
    param = "int" if spelling == "int" else "long"
    (root / "api.h").write_text(f"long receive({param});\n", encoding="ascii")
    (root / "api.c").write_text(
        '#include "api.h"\n' + f"long receive({param} x) {{ {body} }}\n",
        encoding="ascii",
    )
    run(
        [
            cc,
            "-std=c17",
            "-march=x86-64",
            "-g",
            "-O2",
            "-fPIC",
            "-shared",
            "-nostdlib",
            "-fno-stack-protector",
            # GCC and Clang may inherit different distribution defaults.
            f"-fcf-protection={cet}",
            "-Wl,--build-id=none,--hash-style=gnu",
            "api.c",
            "-o",
            "lib.so",
        ],
        cwd=root,
        check=True,
        timeout=30,
    )
    run(
        ["strip", "--strip-all", "-o", "bare.so", "lib.so"],
        cwd=root,
        check=True,
        timeout=30,
    )
    _assert_decl(
        root / "lib.so", spelling, "long" if cc == "clang" else "long int", cet
    )
    return root


def _client(old: Path, cc: str, inputs: tuple[int, ...] = _WORDS) -> Path:
    # A legal assembly caller passes all 64 bits unchanged. The target type
    # belongs to the DSO. No C call through an incompatible function pointer.
    (old / "probe.S").write_text(
        ".text\n.globl probe\n.type probe,@function\nprobe:\n jmp receive@PLT\n"
        '.section .note.GNU-stack,"",@progbits\n',
        encoding="ascii",
    )
    words = ", ".join(f"{word}UL" for word in inputs)
    (old / "main.c").write_text(
        "extern int printf(const char *, ...);\nextern long probe(unsigned long);\n"
        f"static const unsigned long words[] = {{ {words} }};\n"
        "int main(void) {\n"
        " for (unsigned i=0; i<sizeof(words)/sizeof(*words); ++i)\n"
        '  printf("%ld\\n", probe(words[i]));\n'
        " return 0;\n}\n",
        encoding="ascii",
    )
    run(
        [
            cc,
            "-std=c17",
            "-march=x86-64",
            "-O2",
            "-fcf-protection=none",
            "main.c",
            "probe.S",
            "-L.",
            "-l:lib.so",
            "-o",
            "client",
        ],
        cwd=old,
        check=True,
        timeout=30,
    )
    return old / "client"


def _observe(
    probe: Path, provider: Path, spelling: str, inputs: tuple[int, ...] = _WORDS
) -> list[int]:
    res = run(
        [str(probe)],
        env={**os.environ, "LD_BIND_NOW": "1", "LD_LIBRARY_PATH": str(provider)},
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    actual = [int(word) for word in res.stdout.splitlines()]
    assert actual == [_decode(spelling, word) for word in inputs]
    return actual


def _compare(old: Path, new: Path, out: Path, verdict: str) -> list[dict[str, Any]]:
    out.unlink(missing_ok=True)
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={out}"]
    )
    assert out.exists(), (result.output, result.exception)
    actual = json.loads(out.read_text(encoding="utf-8"))
    assert actual["verdict"] == verdict, (old, new, actual["changes"])
    assert (
        result.exit_code
        == {
            "COMPATIBLE": 0,
            "BREAKING": 4,
            "NO_CHANGE": 0,
            "UNCONFIRMED": 1,
            "COMPATIBLE_WITH_RISK": 0,
        }[verdict]
    )
    return actual["changes"]


def _check(old: Path, new: Path, out: Path, expected: tuple[str, ...]) -> None:
    verdict, *values = expected
    changes = _compare(old / "lib.so", new / "lib.so", out, verdict)
    if not values:
        assert changes == []
        return
    assert changes == [_change(values)]


def _change(values: list[str]) -> dict[str, Any]:
    change: dict[str, Any] = dict(zip(_KEYS, values, strict=True))
    change["gate_contribution"] = int(change["gate_contribution"])
    change["review_evidence"] = json.loads(change["review_evidence"])
    refs = change["contract_evidence_refs"]
    change["contract_evidence_refs"] = [] if refs == "[]" else [refs]
    if not change["evidence_status"]:
        del change["evidence_status"]
    return change


def _hidden(root: Path, cc: str, long_name: str, reports: _Reports) -> None:
    # Ignore the argument deliberately. These DSOs test erasure of a type
    # fact, independently of data flow through the identity providers.
    a, b = (
        _build(root / f"{cc}-masked-{t}", cc, t, "return 0;")
        for t in ("int", long_name)
    )
    assert (a / "bare.so").read_bytes() == (b / "bare.so").read_bytes()
    out = root / "masked.json"
    fixed = _build(root / f"{cc}-fixed", cc, "int", "return x;")
    assert (fixed / "bare.so").read_bytes() != (a / "bare.so").read_bytes()
    assert _compare(a / "bare.so", b / "bare.so", out, "NO_CHANGE") == []
    for masked, spelling in ((a, "int"), (b, long_name)):
        _check(fixed, masked, out, reports["int", spelling])
        _check(masked, fixed, out, reports[spelling, "int"])
        changes = _compare(fixed / "lib.so", masked / "bare.so", out, "UNCONFIRMED")
        assert [c["kind"] for c in changes] == ["dwarf_info_missing"]
        assert _compare(masked / "bare.so", fixed / "lib.so", out, "UNCONFIRMED") == []


def _reduced(root: Path, reports: _Reports, basis: _Basis) -> None:
    producers = {"int": "gcc", "long": "clang", "long int": "gcc"}
    variants = {t: _build(root / t, cc, t, "return x;") for t, cc in producers.items()}
    control = _build(
        root / "control", "gcc", "int", "volatile long keep = x; return keep;"
    )
    assert (control / "bare.so").read_bytes() != (
        variants["int"] / "bare.so"
    ).read_bytes()
    for (a, b), words in basis.items():
        old = variants[a]
        new = control if a == b else variants[b]
        inputs = tuple(words)
        probe = _client(old, producers[a], inputs)
        before = _observe(probe, old, a, inputs)
        after = _observe(probe, new, b, inputs)
        assert (before == after) == (a == b)
        _check(old, new, root / "report.json", reports[a, b])


@pytest.mark.integration
@pytest.mark.skipif(not native_glibc_version(), reason="needs glibc SysV AMD64")
@pytest.mark.parametrize("matrix", ("reduced", "expanded", "erasure"))
def test_integer_excess(tmp_path: Path, matrix: str) -> None:
    if not all(which(tool) for tool in ("gcc", "clang", "strip")):
        pytest.skip("requires GCC, Clang and strip")
    reports, basis = _reports()
    if matrix == "erasure":
        for cc, long_name in (("gcc", "long int"), ("clang", "long")):
            _hidden(tmp_path, cc, long_name, reports)
        return
    if matrix == "reduced":
        _reduced(tmp_path, reports, basis)
        return
    out = tmp_path / "report.json"
    releases = {}
    controls = {}
    for cc, long_name in (("gcc", "long int"), ("clang", "long")):
        for t in ("int", long_name):
            releases[cc, t] = _build(tmp_path / f"{cc}-{t}", cc, t, "return x;")
            controls[cc, t] = _build(
                tmp_path / f"{cc}-control-{t}",
                cc,
                t,
                "volatile long keep = x; return keep;",
            )
            assert (releases[cc, t] / "bare.so").read_bytes() != (
                controls[cc, t] / "bare.so"
            ).read_bytes()

    for (cc, a), old in releases.items():
        probe = _client(old, cc)
        before = _observe(probe, old, a)
        for (other, b), identity in releases.items():
            same = (a == "int") == (b == "int")
            new = controls[other, b] if same else identity
            after = _observe(probe, new, b)
            assert (after == before) == same
            _check(old, new, out, reports[a, b])
        if a == "int":
            other = releases[cc, "long" if cc == "clang" else "long int"]
            assert (
                _compare(old / "bare.so", other / "bare.so", out, "UNCONFIRMED") == []
            )


@pytest.mark.integration
@pytest.mark.skipif(not native_glibc_version(), reason="needs glibc SysV AMD64")
@pytest.mark.parametrize("reduced", [True, False])
def test_integer_excess_with_cet_delta(tmp_path: Path, reduced: bool) -> None:
    """Replay all CET transitions crossed with the signed RDI reports."""
    if not all(which(tool) for tool in ("gcc", "clang", "strip")):
        pytest.skip("requires GCC, Clang and strip")
    table = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_integer_cet.tsv"
    reports, basis = _reports()
    producers = {"int": "gcc", "long": "clang", "long int": "gcc"}
    releases = {}
    clients = {}
    controls = {}
    words = (_MASK, (1 << 64) - 1)
    for mask, (t, cc) in product(_CET, producers.items()):
        old = _build(tmp_path / f"{mask}-{t}", cc, t, "return x;", cet=mask)
        releases[mask, t] = old
        clients[mask, t] = _client(old, cc, words)
        assert _observe(clients[mask, t], old, t, words) == [
            _decode(t, w) for w in words
        ]
        control = _build(
            tmp_path / f"{mask}-{t}-ctrl",
            cc,
            t,
            "volatile long keep = x; return keep;",
            cet=mask,
        )
        assert (control / "bare.so").read_bytes() != (old / "bare.so").read_bytes()
        controls[mask, t] = control

    out = tmp_path / "report.json"
    seen = set()
    scenarios = 0
    distinct = set()
    for line in table.read_text(encoding="utf-8").splitlines():
        left, right, role, *fields = line.split("\t")
        assert (left, right) not in seen
        seen.add((left, right))
        if reduced and role != "basis":
            continue
        cet = [_change(fields[9:])] if fields[9:] else []
        for (a, b), verdict in zip(product(_TYPES, repeat=2), fields[:9], strict=True):
            if reduced and (a, b) not in basis:
                continue
            old = releases[left, a]
            new = (controls if a == b else releases)[right, b]
            actual = _observe(clients[left, a], new, b, words)
            _, *width = reports[a, b]
            expected = ([_change(width)] if width else []) + cet
            changes = _compare(old / "lib.so", new / "lib.so", out, verdict)
            assert changes == expected
            # Cross-check the exported oracle against the independently
            # inspected ELF bits and DWARF widths, including both swaps.
            kinds = {change["kind"] for change in changes}
            assert ("func_params_changed" in kinds) == ((a == "int") != (b == "int"))
            assert ("cet_protection_weakened" in kinds) == bool(
                _CET[left] - _CET[right]
            )
            assert ("cet_protection_improved" in kinds) == (_CET[left] < _CET[right])
            for w in basis[a, b] if reduced else words:
                scenarios += 1
                changed = actual[words.index(w)] != _decode(a, w)
                distinct.add((verdict, json.dumps(expected, sort_keys=True), changed))
            if not reduced and (a, b) == ("int", "long"):
                assert (
                    _compare(old / "bare.so", new / "lib.so", out, "UNCONFIRMED") == cet
                )
                partial = _compare(old / "lib.so", new / "bare.so", out, "UNCONFIRMED")
                assert [c for c in partial if c["kind"] != "dwarf_info_missing"] == cet
                assert len(partial) == 1 + len(cet)
                assert (
                    _compare(old / "bare.so", new / "bare.so", out, "UNCONFIRMED")
                    == cet
                )
    assert seen == set(product(_CET, repeat=2))
    assert scenarios == (117 if reduced else 288)
    assert len(distinct) == 117
