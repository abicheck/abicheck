# SPDX-License-Identifier: Apache-2.0
"""Check two-build diagnostics against the Lean signedness quotient."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.run.c_abi_l2 import native_glibc_version

_SIGNS = ("signed", "unsigned")


def _reports() -> dict[tuple[str, str], list[str]]:
    path = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_bit_sign.tsv"
    reports = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        old, new, *fields = line.split("\t")
        assert (old, new) not in reports
        reports[old, new] = fields
    assert set(reports) == set(product(_SIGNS, repeat=2))
    assert len({tuple(v) for v in reports.values()}) == 3
    return reports


def _build(
    root: Path, sign: str, body: str, explicit: str = "", *, width: int = 5
) -> Path:
    root.mkdir()
    (root / "api.h").write_text(
        f"struct Datum {{ {explicit}int value:{width}; }};\nint receive(struct Datum);\n",
        encoding="utf-8",
    )
    (root / "api.c").write_text(
        '#include "api.h"\n' + f"int receive(struct Datum x) {{ {body} }}\n",
        encoding="utf-8",
    )
    run(
        [
            "gcc",
            "-std=c17",
            "-march=x86-64",
            "-g",
            "-O2",
            "-fPIC",
            "-shared",
            f"-f{sign}-bitfields",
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
        timeout=30,
    )
    return root


def _check(
    old: Path,
    new: Path,
    expected: list[str],
    headers: bool,
    bare: bool = False,
    *,
    old_stripped: bool = False,
) -> None:
    filename = "bare.so" if bare else "lib.so"
    output = new / "report.json"
    output.unlink(missing_ok=True)
    args = [
        "compare",
        str(old / ("bare.so" if old_stripped else filename)),
        str(new / filename),
        "-o",
        f"json={output}",
    ]
    if headers:
        args += ["--header", f"old={old / 'api.h'}", "--header", f"new={new / 'api.h'}"]
    result = CliRunner().invoke(main, args)
    assert output.exists(), (result.output, result.exception)
    report = json.loads(output.read_text(encoding="utf-8"))
    actual = [report["verdict"]]
    for change in report["changes"]:
        actual.extend(
            change[key]
            for key in (
                "kind",
                "symbol",
                "description",
                "old_value",
                "new_value",
                "field_name",
            )
        )
        actual.extend(change["affected_symbols"])
    assert actual == expected, (old, new, headers, bare)
    assert (
        result.exit_code
        == {"NO_CHANGE": 0, "BREAKING": 4, "UNCONFIRMED": 1}[expected[0]]
    )


@pytest.mark.integration
@pytest.mark.skipif(not native_glibc_version(), reason="needs glibc SysV AMD64")
def test_bitfield_sign_two_builds(tmp_path: Path) -> None:
    if not (which("gcc") and which("strip") and which("castxml")):
        pytest.skip("requires GCC, strip and CastXML")
    reports = _reports()
    # Equal code and headers, different DW_AT_encoding. Fix either side,
    # and erasing just the opposite sign collapses two different answers.
    masked = {
        s: _build(tmp_path / f"masked-{s}", s, "return x.value & 31;") for s in _SIGNS
    }
    for name in ("bare.so", "api.h"):
        assert (masked["signed"] / name).read_bytes() == (
            masked["unsigned"] / name
        ).read_bytes()
    _check(masked["signed"], masked["unsigned"], ["NO_CHANGE"], False, True)
    _check(masked["signed"], masked["unsigned"], ["NO_CHANGE"], True, True)
    for a, b in product(_SIGNS, repeat=2):
        _check(masked[a], masked[b], reports[a, b], False)

    # Here a freshly compiled caller can observe the mismatch directly.
    released = {s: _build(tmp_path / s, s, "return x.value;") for s in _SIGNS}
    controls = {
        s: _build(
            tmp_path / f"control-{s}",
            "unsigned",
            "volatile int keep = x.value; return keep;",
            f"{s} ",
        )
        for s in _SIGNS
    }
    for a in _SIGNS:
        old = released[a]
        assert (old / "bare.so").read_bytes() != (controls[a] / "bare.so").read_bytes()
        value = -1 if a == "signed" else 31
        (old / "probe.c").write_text(
            '#include "api.h"\n'
            + f"int main(void) {{ struct Datum x = {{{value}}}; return receive(x) != x.value; }}\n",
            encoding="utf-8",
        )
        run(
            [
                "gcc",
                "-std=c17",
                f"-f{a}-bitfields",
                "probe.c",
                "./lib.so",
                "-o",
                "probe",
            ],
            cwd=old,
            check=True,
            timeout=30,
        )
        for b in _SIGNS:
            new = controls[b] if a == b else released[b]
            assert run([old / "probe"], cwd=new, timeout=10).returncode == int(a != b)
            _check(old, new, reports[a, b], True)

    # Equivalent concrete types under different spellings must also agree
    # in the resolved field slot. Keep the old header when removing its DWARF.
    _check(controls["unsigned"], released["unsigned"], ["NO_CHANGE"], True)
    _check(
        released["signed"],
        released["unsigned"],
        reports["signed", "unsigned"],
        True,
        old_stripped=True,
    )


@pytest.mark.integration
@pytest.mark.skipif(not native_glibc_version(), reason="needs glibc SysV AMD64")
@pytest.mark.parametrize("reduced", [True, False], ids=["basis", "full"])
def test_bitfield_report_matrix(tmp_path: Path, reduced: bool) -> None:
    """Time the same build, extraction and comparison path for both matrices."""
    from abicheck.checker import compare
    from abicheck.dumper import dump

    if not (which("gcc") and which("strip")):
        pytest.skip("requires GCC and strip")
    reports = _reports()
    observed = set()
    count = 0
    for width in [5] if reduced else range(1, 32):
        snapshots = {}
        for sign in _SIGNS:
            for side, body in (
                ("old", "return x.value;"),
                ("new", "volatile int keep=x.value; return keep;"),
            ):
                dso = _build(
                    tmp_path / f"{width}-{sign}-{side}", sign, body, width=width
                )
                snapshots[side, sign] = dump(
                    dso / "lib.so", [], version=side, compiler="gcc", lang="c"
                )
            assert (tmp_path / f"{width}-{sign}-old/bare.so").read_bytes() != (
                tmp_path / f"{width}-{sign}-new/bare.so"
            ).read_bytes()
        for a, b in product(_SIGNS, repeat=2):
            if reduced and a == b == "unsigned":
                continue
            result = compare(snapshots["old", a], snapshots["new", b])
            data = [result.verdict.value]
            for change in result.changes:
                data.extend(
                    [
                        change.kind.value,
                        change.symbol,
                        change.description,
                        change.old_value,
                        change.new_value,
                        change.field_name,
                    ]
                )
                data.extend(change.affected_symbols or ())
            assert data == reports[a, b], (width, a, b)
            observed.add(tuple(data))
            count += 1
    assert len(observed) == 3 and count == (3 if reduced else 124)
