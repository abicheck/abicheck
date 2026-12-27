# SPDX-License-Identifier: Apache-2.0
"""Record cells of the DWARF catalog, and judge a recorded cell again.

``python -m abiforge.run.dwarf_recorded DIRECTORY [CELL ...]``

A recorded cell is what one producer wrote for one encoding: the old, new and
reference library with their companion files. Judging it needs no compiler, so
every host reads every encoding. The claims still come from
:mod:`abiforge.model.dwarf_catalog`; a recording holds no expected answer.
Record again after a recorded construct changes.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from abiforge.model.dwarf_catalog import (
    CONSTRUCTS,
    ENCODING_BY_NAME,
    Construct,
)
from abiforge.run import dwarf_catalog, toolchains
from abiforge.run.dwarf_catalog import CellResult

#: ``producer/encoding``: at least one per reader, library format and convention.
CELLS = (
    "gcc13/dwarf5",
    "gcc13/dwarf2",
    "gcc13/split5",
    "gcc13/split4-types",
    "gcc13/dwp4",
    "gcc13/dwz5-multi",
    "gcc13/dwz5-sup",
    "gcc13/zstd",
    "gcc13/debuglink",
    "gcc13/m32",
    "gcc13/g1",
    "gcc13/split5-lost",
    "clang18/dwarf5",
    "clang18/simple-names",
    "clang18/llvm-dwp5-types",
    "clang18/dsym-arm645",
    "gcc13-aarch64/dwarf5",
    "gcc13-arm/dwarf5",
    "gcc13-s390x/dwarf5",
    "gcc13-mingw64/mingw5",
    "gcc13-mingw32/mingw5",
)
_MANIFEST = "cell.json"


def _digest(constructs: Sequence[Construct]) -> str:
    text = "\0".join(c.source(side) for c in constructs for side in ("old", "new"))
    switches = [(c.name, c.switches) for c in constructs if any(c.switches)]
    if switches:
        text += repr(switches)
    return hashlib.sha256(text.encode()).hexdigest()


def archive_name(cell: str) -> str:
    return cell.replace("/", "--") + ".tar.xz"


def record(cell: str, directory: Path) -> CellResult:
    """Build *cell*, judge it, and keep its libraries in *directory*."""
    producer, _, name = cell.partition("/")
    every = [
        *toolchains.build_toolchains(),
        *dwarf_catalog.cross_toolchains(),
        *dwarf_catalog.intel_toolchains(),
    ]
    tc = next((t for t in every if t.id == producer), None)
    if tc is None:
        raise dwarf_catalog.Unavailable(f"{producer} is not installed")
    with TemporaryDirectory(prefix="dwarf-recorded-") as tmp:
        work = Path(tmp)
        result = dwarf_catalog.run_cell(tc, ENCODING_BY_NAME[name], CONSTRUCTS, work)
        if not result.passed:
            raise ValueError(f"{cell}: {result.as_dict()}")
        names = [c.name for c in CONSTRUCTS if c.name not in result.unsupported]
        usable = [c for c in CONSTRUCTS if c.name in names]
        manifest = json.dumps(
            {
                "cell": cell,
                "constructs": names,
                "left_out": result.unsupported,
                "sources": _digest(usable),
            },
            indent=1,
        ).encode()
        with tarfile.open(directory / archive_name(cell), "w:xz") as archive:
            _add(archive, _MANIFEST, manifest)
            # Each attempt has a directory of its own; the last one was judged.
            built = max(work.iterdir(), key=lambda attempt: int(attempt.name))
            for path in sorted(built.rglob("*")):
                if path.is_file() and path.suffix not in (".c", ".cpp", ".o"):
                    _add(archive, path.relative_to(built).as_posix(), path.read_bytes())
    return result


def _add(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    archive.addfile(entry, io.BytesIO(data))


def judge(archive: Path, work: Path) -> CellResult:
    """Judge a recorded cell, unpacked into *work*."""
    with tarfile.open(archive) as packed:
        packed.extractall(work, filter="data")
    manifest = json.loads((work / _MANIFEST).read_text(encoding="utf-8"))
    by_name = {c.name: c for c in CONSTRUCTS}
    usable = [by_name[n] for n in manifest["constructs"] if n in by_name]
    producer, _, name = manifest["cell"].partition("/")
    result = CellResult(producer, name)
    result.unsupported = list(manifest.get("left_out", ()))
    if len(usable) != len(manifest["constructs"]) or (
        _digest(usable) != manifest["sources"]
    ):
        result.status = "stale"
        result.reason = "a recorded construct changed: record the cell again"
        return result
    return dwarf_catalog.judge_cell(result, ENCODING_BY_NAME[name], usable, work)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("cell", nargs="*", default=[])
    args = parser.parse_args(argv)
    args.directory.mkdir(parents=True, exist_ok=True)
    for cell in args.cell or CELLS:
        record(cell, args.directory)
        size = (args.directory / archive_name(cell)).stat().st_size
        print(cell, size, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
