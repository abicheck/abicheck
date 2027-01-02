# SPDX-License-Identifier: Apache-2.0
"""C++ access affects source use even when the bytes are identical."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run
from time import monotonic

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.run.c_abi_l2 import native_glibc_version

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not native_glibc_version(), reason="Linux AMD64 with glibc"),
]
_TABLE = Path(__file__).resolve().parents[1] / "formal/fixtures/field_access.tsv"
_LEVELS = ("public", "protected", "private")


def _build(folder, cc, key, spec, version):
    folder.mkdir()
    label = f"{spec}:" if spec else ""
    (folder / "api.h").write_text(
        f'{key} Ticket {{ {label} int price; }};\nextern "C" int total(const Ticket*);\n',
        encoding="utf-8",
    )
    (folder / "f.cpp").write_text(
        f'#include "api.h"\nint total(const Ticket*) {{ return {version}; }}\n',
        encoding="utf-8",
    )
    run(
        [
            cc,
            "-Wl,--build-id=none",
            "-shared",
            "-fPIC",
            "-std=c++17",
            "-g",
            "-o",
            "lib.so",
            "f.cpp",
        ],
        cwd=folder,
        check=True,
    )
    run(["strip", "-o", "bare.so", "lib.so"], cwd=folder, check=True)
    # Unrelated users and derived members distinguish the three access levels.
    actual = []
    for probe in (
        "int read(Ticket& t){return t.price;}",
        "struct D: Ticket { int read(){return price;} };",
    ):
        result = run(
            [cc, "-std=c++17", "-fsyntax-only", "-include", "api.h", "-xc++", "-"],
            cwd=folder,
            input=probe,
            text=True,
            capture_output=True,
        )
        actual.append(result.returncode == 0)
    level = spec or ("public" if key == "struct" else "private")
    assert actual == [level == "public", level != "private"]
    return level, folder


def _compare(a, b, levels=(2, 2)):
    output = a / "report.json"
    output.unlink(missing_ok=True)
    args = [
        "compare",
        str(a / ("lib.so" if levels[0] == 1 else "bare.so")),
        str(b / ("lib.so" if levels[1] == 1 else "bare.so")),
        "-o",
        f"json={output}",
    ]
    for side, folder, level in zip(("old", "new"), (a, b), levels, strict=True):
        if level == 2:
            args.extend(["--header", f"{side}={folder / 'api.h'}"])
    result = CliRunner().invoke(main, args)
    assert output.exists(), (result.output, result.exception)
    report = json.loads(output.read_text(encoding="utf-8"))
    verdict = report["verdict"]
    if levels == (2, 2):
        assert (
            result.exit_code
            == {"API_BREAK": 2, "COMPATIBLE": 0, "NO_CHANGE": 0}[verdict]
        )
    return [verdict] + [
        c[k]
        for c in report["changes"]
        for k in ("kind", "symbol", "description", "old_value", "new_value")
    ]


@pytest.mark.parametrize("cc", ["g++", "clang++"])
@pytest.mark.parametrize("reduced", [True, False])
def test_access_reports(tmp_path: Path, cc: str, reduced: bool) -> None:
    if not all(which(t) for t in (cc, "strip", "castxml")):
        pytest.skip("needs C++ compiler, strip and CastXML")
    start = monotonic()
    table = {
        (a, b): report
        for a, b, *report in (
            line.split("\t") for line in _TABLE.read_text(encoding="utf-8").splitlines()
        )
    }
    assert len(set(map(tuple, table.values()))) == len(table) == 7
    count = 0
    for key in ("struct",) if reduced else ("struct", "class"):
        specs = _LEVELS if reduced else (*_LEVELS, "")
        sides = [
            [_build(tmp_path / f"{key}-{s}-{v}", cc, key, s, v) for s in specs]
            for v in (1, 2)
        ]
        for side in sides:
            assert len({(p / "bare.so").read_bytes() for _, p in side}) == 1
        for (x, a), (y, b) in product(*sides):
            if reduced and (x, y) not in table:
                continue
            assert (a / "bare.so").read_bytes() != (b / "bare.so").read_bytes()
            expected = table[x, y] if x != y else table["public", "public"]
            assert _compare(a, b) == expected, (key, x, y)
            count += 1
            if reduced and (x, y) == ("public", "private"):
                for levels in ((0, 0), (1, 1), (1, 2), (2, 1), (0, 2), (2, 0)):
                    weak = _compare(a, b, levels)
                    assert weak[0] not in ("API_BREAK", "BREAKING"), (levels, weak)
    assert count == (7 if reduced else 32)
    print(cc, count, monotonic() - start)


@pytest.mark.parametrize("cc", ["g++", "clang++"])
def test_incomplete_debug_type_hides_either_access(tmp_path: Path, cc: str) -> None:
    """An implementation can use Ticket only as a forward declaration.
    Two installed headers then accompany exactly the same debug DSO.
    """
    if not all(which(t) for t in (cc, "strip", "castxml")):
        pytest.skip("needs C++ compiler, strip and CastXML")
    for version in (1, 2):
        folder = tmp_path / str(version)
        folder.mkdir()
        source = f'struct Ticket; extern "C" int total(const Ticket*) {{ return {version}; }}'
        run(
            [cc, "-std=c++17", "-g", "-shared", "-fPIC", "-xc++", "-", "-o", "lib.so"],
            cwd=folder,
            input=source,
            text=True,
            check=True,
        )
        run(["strip", "-o", "bare.so", "lib.so"], cwd=folder, check=True)
    a, b = tmp_path / "1", tmp_path / "2"
    assert (a / "bare.so").read_bytes() != (b / "bare.so").read_bytes()
    fixed = [(d / "lib.so").read_bytes() for d in (a, b)]
    for x, y, verdict in (
        ("public", "public", "NO_CHANGE"),
        ("public", "private", "API_BREAK"),
        ("private", "private", "NO_CHANGE"),
    ):
        for d, label in ((a, x), (b, y)):
            (d / "api.h").write_text(
                f'struct Ticket {{ {label}: int price; }};\nextern "C" int total(const Ticket*);\n',
                encoding="utf-8",
            )
        assert _compare(a, b)[0] == verdict
        if x != y:
            for levels in ((1, 1), (1, 2), (2, 1)):
                assert _compare(a, b, levels)[0] not in ("BREAKING", "API_BREAK")
        assert [(d / "lib.so").read_bytes() for d in (a, b)] == fixed


def test_target_destructor_export(tmp_path: Path) -> None:
    """An emitted weak destructor makes the same rename visible to ld.so."""
    from abiforge.model.api_variants import record_names, schedule
    from abiforge.model.api_variants.shapes import operand
    from abiforge.run.api_variants import build

    if not all(which(t) for t in ("g++", "nm")):
        pytest.skip("needs GCC and nm")
    inst = next(
        i for i in schedule.instances("struct/pointee_rename") if i.type == "nontrivial"
    )
    t = operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias")
    pair = record_names._renamed(inst, t, exported=True)
    sides = [build(pair, j, tmp_path / str(j), "g++", inst.std) for j in range(2)]
    name = "_ZN7VTargetD1Ev"
    for j, side in enumerate(sides):
        exports = run(
            ["nm", "-D", "--defined-only", side.so],
            check=True,
            text=True,
            capture_output=True,
        ).stdout
        if not j and name not in exports:
            pytest.skip("this GCC did not emit a default-visible complete destructor")
        assert (name in exports) == (j == 0)
        (side.dir / "bare.so").write_bytes(side.so.read_bytes())
    finding = _compare(sides[0].dir, sides[1].dir, (0, 0))
    assert finding[0] == "BREAKING" and name in finding
    # Take the function address without invoking it on an invalid object.
    probe = f'extern "C" void d(void*) asm("{name}");\nvoid (*volatile p)(void*) = d;\nint main(){{return !p;}}'
    exe = tmp_path / "probe"
    run(
        ["g++", "-xc++", "-", "-x", "none", sides[0].so, "-o", exe],
        input=probe,
        text=True,
        check=True,
    )
    for j, side in enumerate(sides):
        run_result = run(
            [exe],
            env={"LD_LIBRARY_PATH": str(side.dir)},
            text=True,
            capture_output=True,
        )
        assert (run_result.returncode == 0) == (j == 0)
        if j:
            assert name in run_result.stderr
