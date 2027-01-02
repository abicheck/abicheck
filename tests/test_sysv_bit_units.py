# SPDX-License-Identifier: Apache-2.0
"""C17 allocation-unit edits, normal forms and old-client reads."""

from __future__ import annotations

import json
import os
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.model.api_variants.core import number
from abiforge.model.api_variants.records import BIT_EDITS, Field, _bits
from abiforge.run.c_abi_l2 import native_glibc_version

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not native_glibc_version(), reason="Linux AMD64 with glibc"),
]
_TABLE = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_bit_units.tsv"


def _rows() -> dict[tuple[str, int], tuple[str, list[int], list[str]]]:
    rows = {}
    for line in _TABLE.read_text(encoding="utf-8").splitlines():
        edit, n, role, *data = line.split("\t")
        key = (edit, int(n))
        assert key not in rows
        rows[key] = role, list(map(int, data[:12])), data[12:]
    assert set(rows) == set(product(BIT_EDITS, (1, 5)))
    all_reports = {tuple(r) for _, _, r in rows.values()}
    chosen = [tuple(r) for role, _, r in rows.values() if role == "basis"]
    assert len(chosen) == len(all_reports) == 11
    assert set(chosen) == all_reports
    return rows


def _build(
    root: Path, cc: str, edit: str, n: int, side: int, *, masked: bool = False
) -> Path:
    root.mkdir()
    body = _bits(edit, Field("m", number("m", 1)))[side]
    fields = " ".join(f.text() for f in body.fields[1:])
    header = f"struct VRec {{ unsigned char m[{n}]; {fields} }};\nint receive(struct VRec x);\n"
    (root / "api.h").write_text(header, encoding="ascii")
    code = "return x.b;" if not side else "volatile int v = x.b; return v;"
    if masked:
        code = "return 0;"
    (root / "api.c").write_text(
        '#include "api.h"\nint receive(struct VRec x) { ' + code + " }\n",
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
            "-Wl,--build-id=none",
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
        timeout=15,
    )
    return root


# Writing one member at a time measures the bits from the C implementation.
# Use an unsigned runtime value so each assignment fills its entire width.
_PROBE = r"""
#include "api.h"
#include <stdio.h>
#include <string.h>
static void show(const struct VRec *v) {
    const unsigned char *p = (const unsigned char *)v;
    for (unsigned i = 0; i < sizeof *v; ++i) printf("%02x", (unsigned)p[i]);
    puts("");
}
int main(void) {
    volatile unsigned mask = ~0u;
    struct VRec x;
    memset(&x, 0, sizeof x); x.a = mask; show(&x);
    memset(&x, 0, sizeof x); x.b = mask; show(&x);
    memset(&x, 0, sizeof x); x.c = mask; show(&x);
    memset(&x, 0, sizeof x);
    x.a = 1; x.b = 65535; x.c = 3;
    printf("%d\n", receive(x));
}
"""


def _observe(client: Path, provider: Path) -> tuple[list[int], int]:
    result = run(
        [str(client / "probe")],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env={**os.environ, "LD_LIBRARY_PATH": str(provider), "LD_BIND_NOW": "1"},
    )
    *lines, read = result.stdout.splitlines()
    masks = [int.from_bytes(bytes.fromhex(line), "little") for line in lines]
    return masks, int(read)


def _probe(root: Path, cc: str, layout: list[int]) -> None:
    (root / "probe.c").write_text(_PROBE, encoding="ascii")
    run(
        [
            cc,
            "-std=c17",
            "-march=x86-64",
            "-O2",
            "probe.c",
            "-L.",
            "-l:lib.so",
            "-o",
            "probe",
        ],
        cwd=root,
        check=True,
        timeout=30,
    )
    masks, read = _observe(root, root)
    assert masks == [
        ((1 << w) - 1) << o for o, w in zip(layout[::2], layout[1::2], strict=True)
    ]
    assert read == 65535


def _compare(old: Path, new: Path, expected: list[str]) -> None:
    report = new.parent / "report.json"
    report.unlink(missing_ok=True)
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={report}"]
    )
    assert report.is_file(), (result.output, result.exception)
    raw = json.loads(report.read_text(encoding="utf-8"))
    actual = [raw["verdict"]]
    for c in raw["changes"]:
        actual.extend(
            c[k]
            for k in (
                "kind",
                "symbol",
                "description",
                "old_value",
                "new_value",
                "field_name",
            )
        )
        actual.extend(c["affected_symbols"])
    assert actual == expected, (old, new, actual)
    assert (
        result.exit_code
        == {"BREAKING": 4, "NO_CHANGE": 0, "UNCONFIRMED": 1}[expected[0]]
    )


@pytest.mark.parametrize("cc", ["gcc", "clang"])
@pytest.mark.parametrize("reduced", [True, False])
def test_bit_unit_reports(tmp_path: Path, cc: str, reduced: bool) -> None:
    if not which(cc) or not which("strip"):
        pytest.skip("needs native compiler and strip")
    rows = _rows()
    count = 0
    for edit, n in product(BIT_EDITS, range(1, 9)):
        representative = 1 if n <= 4 else 5
        role, layout, expected = rows[edit, representative]
        if reduced and (n != representative or role != "basis"):
            continue
        count += 1
        old, new = (
            _build(tmp_path / f"{edit}-{n}-{j}", cc, edit, n, j) for j in range(2)
        )
        assert (old / "bare.so").read_bytes() != (new / "bare.so").read_bytes()
        _probe(old, cc, layout[:6])
        _probe(new, cc, layout[6:])
        _, answer = _observe(old, new)
        assert (answer != 65535) == (expected[0] == "BREAKING"), (edit, n, answer)
        _compare(old / "lib.so", new / "lib.so", expected)
    assert count == (11 if reduced else 48)


def _mixed(
    old: Path,
    new: Path,
    header_side: str,
    *,
    binary: bool = False,
    headers: bool = True,
) -> dict:
    output = old.parent / "mixed.json"
    output.unlink(missing_ok=True)
    left, right = (
        ("bare.so", "lib.so") if header_side == "old" else ("lib.so", "bare.so")
    )
    header = (old if header_side == "old" else new) / "api.h"
    args = [
        "compare",
        str(old / left),
        str(new / right),
        "--header",
        f"{header_side}={header}",
        "-o",
        f"json={output}",
    ]
    if not headers:
        del args[3:5]
    if binary:
        args += ["--depth", "binary"]
    result = CliRunner().invoke(main, args)
    assert output.exists(), (result.output, result.exception)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert (
        result.exit_code
        == {"BREAKING": 4, "UNCONFIRMED": 1, "NO_CHANGE": 0}[report["verdict"]]
    )
    return report


@pytest.mark.parametrize("header_side", ["old", "new"])
@pytest.mark.parametrize("edit", BIT_EDITS)
def test_mixed_unit_reports(tmp_path: Path, header_side: str, edit: str) -> None:
    if not all(which(t) for t in ("gcc", "strip", "castxml")):
        pytest.skip("needs GCC, strip and CastXML")
    old, new = (_build(tmp_path / str(j), "gcc", edit, 1, j) for j in range(2))
    assert (old / "bare.so").read_bytes() != (new / "bare.so").read_bytes()
    expected = _rows()[edit, 1][2]
    report = _mixed(old, new, header_side)
    assert (report["verdict"] == "BREAKING") == (expected[0] == "BREAKING")
    actual = []
    for c in report["changes"]:
        if c["kind"] in ("field_bitfield_changed", "type_field_offset_changed"):
            actual.extend(
                c[k]
                for k in (
                    "kind",
                    "symbol",
                    "description",
                    "old_value",
                    "new_value",
                    "field_name",
                )
            )
            actual.extend(c["affected_symbols"])
    assert actual == expected[1:]
    if edit == "bitfield_width_shifts":
        weak = _mixed(old, new, header_side, headers=False)
        assert weak["verdict"] == "UNCONFIRMED"
        assert all(c["kind"] == "dwarf_info_missing" for c in weak["changes"])
        binary = _mixed(old, new, header_side, binary=True)
        assert binary["verdict"] != "BREAKING"


@pytest.mark.parametrize("cc", ["gcc", "clang"])
def test_erasing_either_unit_layout(tmp_path: Path, cc: str) -> None:
    if not which(cc) or not which("strip"):
        pytest.skip("needs compiler and strip")
    edit = "bitfield_width_shifts"
    a, b = (_build(tmp_path / str(j), cc, edit, 1, j, masked=True) for j in range(2))
    assert (a / "bare.so").read_bytes() == (b / "bare.so").read_bytes()
    expected = _rows()[edit, 1][2]
    # Keep the opposite side fixed and change just the hidden declaration.
    for j, masked in enumerate((a, b)):
        fixed = _build(tmp_path / f"fixed{j}", cc, edit, 1, j)
        assert (fixed / "bare.so").read_bytes() != (masked / "bare.so").read_bytes()
        _compare(fixed / "lib.so", masked / "lib.so", ["NO_CHANGE"])
        _compare(masked / "lib.so", fixed / "lib.so", ["NO_CHANGE"])
        if j == 0:
            _compare(fixed / "lib.so", b / "lib.so", expected)
        else:
            _compare(a / "lib.so", fixed / "lib.so", expected)
    _compare(a / "bare.so", b / "bare.so", ["NO_CHANGE"])
