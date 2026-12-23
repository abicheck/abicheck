"""GNU CTF (``gcc -gctf``) is read in full, and never called absent when it is not.

The oracle for a real section is the DWARF the same compiler writes for the
same source; for a synthetic one it is binutils' documented byte layout, packed
here by hand.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.ctf_metadata import parse_ctf_from_bytes, parse_ctf_metadata
from abicheck.dwarf_metadata import parse_dwarf_metadata
from abicheck.errors import SnapshotError
from abicheck.extract.ctf_gnu import parse_gnu_ctf
from abicheck.extract.ctf_section import read_ctf_section
from abicheck.extract.debug_dump import _resolve_debug_metadata
from abicheck.model.dwarf_facts import StructLayout

_SHAPES = """
#include <stdint.h>
enum color { RED, GREEN = 5, NEG = -1 };
typedef struct { int x; } anon_t;
typedef enum { P, Q } anon_enum_t;
struct inner { char c; double d; };
typedef int *const cp;
struct rec {
  int a; unsigned b : 3; unsigned c : 5; struct inner in; const char *name;
  int arr[4]; enum color col; struct { int i1; int i2; };
  anon_t an; anon_enum_t ae; void (*cb)(int); int (*va)(const char *, ...);
  int (*tab[3])(void); uint64_t q; _Bool ok; struct rec *next; long double ld;
  volatile int vi; const struct inner *const *pp; cp konst; short tail[];
};
/* Named like a function, so the linker keeps the tag's name in .dynstr. */
struct get { int z; };
struct variant { int only_a; };
union un { int i; double d; };
struct get g_get; struct variant g_a; union un g_un; struct rec *g_rec;
int get(struct rec *r) { return r->a; }
"""

_OTHER_UNIT = """
struct variant { char only_b[9]; };
struct second { short s; };
struct variant g_b; struct second g_second;
"""

_GCC = shutil.which("gcc")


def _build(work: Path, name: str, flag: str, *sources: str) -> Path:
    paths = []
    for index, text in enumerate(sources):
        paths.append(work / f"u{index}.c")
        paths[-1].write_text(text, encoding="utf-8")
    out = work / name
    run = subprocess.run(
        [str(_GCC), flag, "-shared", "-fPIC", *map(str, paths), "-o", str(out)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if flag == "-gctf" and (run.returncode or read_ctf_section(out) is None):
        pytest.skip(f"this toolchain does not write CTF: {run.stderr}")
    assert run.returncode == 0, run.stderr
    return out


def _comparable(layout: StructLayout) -> tuple[object, ...]:
    # type_abi_fact is read from DIE attributes; CTF makes no such claim.
    fields = [dataclasses.replace(f, type_abi_fact=None) for f in layout.fields]
    return layout.name, layout.byte_size, layout.is_union, fields


needs_gcc = pytest.mark.skipif(
    _GCC is None or sys.platform != "linux", reason="builds ELF libraries with gcc"
)


@pytest.mark.integration
@needs_gcc
@pytest.mark.parametrize("units", [(_SHAPES,), (_SHAPES, _OTHER_UNIT)])
def test_ctf_layouts_equal_the_dwarf_ones(
    tmp_path: Path, units: tuple[str, ...]
) -> None:
    ctf = parse_ctf_metadata(_build(tmp_path, "c.so", "-gctf", *units))
    dwarf = parse_dwarf_metadata(_build(tmp_path, "d.so", "-gdwarf-5", *units))
    assert ctf.has_ctf and ctf.failure == ""
    assert {"rec", "inner", "anon_t", "get", "un"} <= set(ctf.structs)
    assert {k: _comparable(v) for k, v in ctf.structs.items()} == {
        k: _comparable(v) for k, v in dwarf.structs.items()
    }
    assert ctf.enums == dwarf.enums
    assert ctf.base_types.items() >= dwarf.base_types.items()
    # The archive keeps each unit's own definition of a conflicting name.
    assert {
        k: [_comparable(x) for x in v] for k, v in ctf.struct_odr_conflicts.items()
    } == {k: [_comparable(x) for x in v] for k, v in dwarf.struct_odr_conflicts.items()}
    assert bool(ctf.struct_odr_conflicts) == (len(units) == 2)


@pytest.mark.integration
@needs_gcc
@pytest.mark.parametrize("units", [(_SHAPES,), (_SHAPES, _OTHER_UNIT)])
def test_a_cut_section_is_refused_never_read_as_fewer_types(
    tmp_path: Path, units: tuple[str, ...]
) -> None:
    raw = read_ctf_section(_build(tmp_path, "c.so", "-gctf", *units))
    assert raw is not None
    whole = parse_gnu_ctf(raw)
    # An archive ends with its member names, which carry no types.
    names = 0
    if len(units) == 2:
        names = len(raw) - struct.unpack_from("<Q", raw, 24)[0]
    for size in range(len(raw) - names):
        cut = parse_ctf_from_bytes(raw[:size])
        assert not cut.has_ctf and cut.failure, size
    assert whole.type_count > 20


@pytest.mark.integration
@needs_gcc
def test_compare_gates_a_ctf_layout_break_and_passes_an_equal_pair(
    tmp_path: Path,
) -> None:
    v1 = "struct rec { int a; int b; };\nint get(struct rec *r) { return r->a; }\n"
    libs = {}
    for side, text in (
        ("old", v1),
        ("same", v1),
        ("new", v1.replace("int a", "long a")),
    ):
        (tmp_path / side).mkdir()
        libs[side] = _build(tmp_path / side, "l.so", "-gctf", text)
    config = tmp_path / "c.yml"
    config.write_text("debug: {format: ctf}\n", encoding="utf-8")

    def run(new: str) -> tuple[int, list[str]]:
        report = tmp_path / f"{new}.json"
        result = CliRunner().invoke(
            main,
            ["compare", str(libs["old"]), str(libs[new]), "--config", str(config)]
            + ["-o", f"json={report}"],
        )
        changes = json.loads(report.read_text(encoding="utf-8"))
        return result.exit_code, [f["symbol"] for f in changes["changes"]]

    code, symbols = run("new")
    assert code == 4 and any(s.startswith("rec") for s in symbols), symbols
    assert run("same")[0] == 0


# -- synthetic sections: byte orders, compression, wide members, bad input -----


def _dictionary(order: str, *, compress: bool = False, version: int = 4) -> bytes:
    """``struct big { int first; int far; }`` of 2^29 bytes, wide member form."""
    strings = b"\x00int\x00big\x00first\x00far\x00"
    at = {
        n: strings.index(n.encode() + b"\x00") for n in ("int", "big", "first", "far")
    }
    size, offset = 1 << 29, ((1 << 29) - 4) * 8
    types = struct.pack(order + "4I", at["int"], 1 << 26 | 1 << 25, 4, 1 << 24 | 32)
    types += struct.pack(order + "3I", at["big"], 6 << 26 | 1 << 25 | 2, size)
    types += struct.pack(order + "4I", at["first"], 0, 1, 0)
    types += struct.pack(order + "4I", at["far"], offset >> 32, 1, offset & 0xFFFFFFFF)
    header = struct.pack(order + "HBB", 0xDFF2, version, 1 if compress else 0)
    header += struct.pack(order + "12I", *[0] * 10, len(types), len(strings))
    body = types + strings
    return header + (zlib.compress(body) if compress else body)


@pytest.mark.parametrize("compress", [False, True])
@pytest.mark.parametrize("order", ["<", ">"])
def test_byte_order_and_compression_do_not_change_what_is_read(
    order: str, compress: bool
) -> None:
    meta = parse_ctf_from_bytes(_dictionary(order, compress=compress))
    assert meta.has_ctf, meta.failure
    big = meta.structs["big"]
    assert big.byte_size == 1 << 29
    assert [(f.name, f.type_name, f.byte_offset) for f in big.fields] == [
        ("first", "int", 0),
        ("far", "int", (1 << 29) - 4),
    ]


def test_array_dimensions_read_outermost_first() -> None:
    """``int grid[2][3]``: an array of 2 whose element is an array of 3.

    Synthetic because GCC before 14 writes the two records in the wrong order
    (GCC PR debug/114186), so its output cannot be the oracle.
    """
    strings = b"\x00int\x00s\x00grid\x00"
    types = struct.pack("<4I", 1, 1 << 26, 4, 32)
    types += struct.pack("<6I", 0, 4 << 26, 0, 1, 1, 3)
    types += struct.pack("<6I", 0, 4 << 26, 0, 2, 1, 2)
    types += struct.pack("<6I", 5, 6 << 26 | 1, 24, 7, 0, 3)
    header = struct.pack("<HBB12I", 0xDFF2, 4, 0, *[0] * 10, len(types), len(strings))
    (field,) = parse_ctf_from_bytes(header + types + strings).structs["s"].fields
    assert (field.name, field.type_name, field.byte_size) == ("grid", "int[2][3]", 24)


def test_decompression_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("abicheck.ctf_metadata._MAX_DECOMPRESS", 16)
    meta = parse_ctf_from_bytes(_dictionary("<", compress=True))
    assert not meta.has_ctf and "limit" in meta.failure


def test_a_format_version_we_do_not_know_is_named() -> None:
    meta = parse_ctf_from_bytes(_dictionary("<", version=5))
    assert not meta.has_ctf and "version byte 5" in meta.failure


@pytest.mark.integration
@needs_gcc
@pytest.mark.parametrize(
    ("section", "debug_format"), [(".ctf", "ctf"), (".BTF", "btf")]
)
@pytest.mark.parametrize(
    "payload", [b"\xde\xad" * 40, b"\xf2\xdf\x09\x00" + b"\0" * 60, b"\x00"]
)
def test_a_present_section_that_cannot_be_read_is_not_called_absent(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    section: str,
    debug_format: str,
    payload: bytes,
) -> None:
    lib = _build(tmp_path, "l.so", "-g0", "int f(void) { return 1; }\n")
    (tmp_path / "payload").write_bytes(payload)
    subprocess.run(
        ["objcopy", f"--add-section={section}={tmp_path / 'payload'}", str(lib)],
        check=True,
        timeout=60,
    )
    with pytest.raises(SnapshotError, match="present but could not be read"):
        _resolve_debug_metadata(lib, debug_format)
    assert f"no {section} section" not in caplog.text


@pytest.mark.integration
@needs_gcc
@pytest.mark.parametrize(
    ("section", "debug_format"), [(".ctf", "ctf"), (".BTF", "btf")]
)
def test_a_section_that_is_not_there_is_called_absent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, section: str, debug_format: str
) -> None:
    lib = _build(tmp_path, "l.so", "-g0", "int f(void) { return 1; }\n")
    meta, _advanced = _resolve_debug_metadata(lib, debug_format)
    assert not meta.has_dwarf
    assert f"no {section} section" in caplog.text
