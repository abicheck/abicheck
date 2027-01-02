# SPDX-License-Identifier: Apache-2.0
"""A changed noexcept query on a destructor with unchanged Itanium entries."""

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
_TABLE = Path(__file__).resolve().parents[1] / "formal/fixtures/dtor_spec.tsv"
_SPEC = ("-", "noexcept", "noexcept(true)", "noexcept(false)")


def _build(folder: Path, cc: str, label: str, version: int) -> Path:
    folder.mkdir()
    # Keep the debug line table's body columns fixed across spellings.
    spec = ("" if label == "-" else label).ljust(len("noexcept(false)"))
    (folder / "api.h").write_text(
        f'struct D {{ int value; ~D() {spec}; }};\nextern "C" int revision();\n',
        encoding="ascii",
    )
    (folder / "lib.cpp").write_text(
        f'#include "api.h"\nD::~D() {spec} {{}}\nint revision() {{ return {version}; }}\n',
        encoding="ascii",
    )
    run(
        [
            cc,
            "-std=c++17",
            "-gdwarf-4",
            f"-fdebug-prefix-map={folder}=/provider",
            "-fPIC",
            "-shared",
            "-Wl,--build-id=none",
            "-o",
            "lib.so",
            "lib.cpp",
        ],
        cwd=folder,
        check=True,
    )
    run(["strip", "-o", "bare.so", "lib.so"], cwd=folder, check=True)
    run(
        [cc, "-std=c++17", "-xc++", "-", "-L.", "-l:bare.so", "-o", "query"],
        input='#include "api.h"\nint main() { D d{7}; return noexcept(d.~D()); }',
        text=True,
        cwd=folder,
        check=True,
    )
    return folder


def _query(client: Path, library: Path) -> bool:
    result = run(
        [client / "query"], env={"LD_LIBRARY_PATH": str(library)}, capture_output=True
    )
    assert result.returncode in (0, 1), result.stderr
    return bool(result.returncode)


def _compare(a: Path, b: Path, levels=(2, 2)):
    path = a / "report.json"
    path.unlink(missing_ok=True)
    args = [
        "compare",
        str(a / ("lib.so" if levels[0] == 1 else "bare.so")),
        str(b / ("lib.so" if levels[1] == 1 else "bare.so")),
        "-o",
        f"json={path}",
    ]
    for folder, side, level in zip((a, b), ("old", "new"), levels, strict=True):
        if level == 2:
            args.extend(["--header", f"{side}={folder / 'api.h'}"])
    result = CliRunner().invoke(main, args)
    assert path.is_file(), (result.output, result.exception)
    report = json.loads(path.read_text(encoding="utf-8"))
    verdict = report["verdict"]
    assert result.exit_code == (1 if verdict == "UNCONFIRMED" else 0)
    changes = report["changes"]
    if levels != (2, 2):
        assert all(c["kind"] == "dwarf_info_missing" for c in changes)
        return [verdict]
    actual = [verdict]
    for c in changes:
        actual.extend(c[k] for k in ("kind", "symbol", "description"))
        assert c.get("old_value") is None and c.get("new_value") is None
        assert not c.get("affected_symbols")
    return actual


@pytest.mark.parametrize("cc", ["g++", "clang++"])
@pytest.mark.parametrize("reduced", [True, False])
def test_destructor_specification(tmp_path: Path, cc: str, reduced: bool) -> None:
    if not all(which(t) for t in (cc, "castxml", "strip")):
        pytest.skip("needs a native C++ compiler, CastXML and strip")
    start = monotonic()
    rows = {
        (x, y): (p, q, a == "true", b == "true", expected)
        for x, y, p, q, a, b, *expected in (
            line.split("\t") for line in _TABLE.read_text(encoding="utf-8").splitlines()
        )
    }
    assert set(rows) == set(product(_SPEC, repeat=2))
    for p, q, _, _, expected in rows.values():
        assert rows[p, q][4] == expected
    cases = {(v[0], v[1]) for v in rows.values()} if reduced else set(rows)
    assert len(cases) == (3 if reduced else 16)
    assert len({tuple(rows[k][4]) for k in cases}) == 3
    images = {}
    for v in (0, 1):
        for s in sorted({k[v] for k in cases}):
            images[v, s] = _build(tmp_path / f"{v}-{_SPEC.index(s)}", cc, s, v)
        # Even the debug image is identical within each version.
        for name in ("lib.so", "bare.so"):
            assert (
                len({(f / name).read_bytes() for (i, _), f in images.items() if i == v})
                == 1
            )
    for x, y in sorted(cases):
        old, new = images[0, x], images[1, y]
        assert (old / "bare.so").read_bytes() != (new / "bare.so").read_bytes()
        _, _, a, b, expected = rows[x, y]
        assert _query(old, old) == _query(old, new) == a
        assert _query(new, new) == b
        assert _compare(old, new) == expected, (x, y)
    print(cc, len(cases), monotonic() - start)
    if reduced:
        old, new = images[0, "noexcept(true)"], images[1, "noexcept(false)"]
        for levels in ((0, 0), (1, 1), (2, 1), (1, 2), (0, 2), (2, 0)):
            assert _compare(old, new, levels) in (["NO_CHANGE"], ["UNCONFIRMED"])
