"""AdaptiveCpp's device code container (HCF) and findings on real ``acpp`` builds.

The parser is checked on a hand-written container; the integration tests
build libraries with ``acpp --acpp-targets=generic`` (skipped without
``acpp``; CI's ``sycl-dpcpp`` job installs it with
``scripts/install_adaptivecpp.sh``).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.sycl_hcf import parse_hcf, read_hcf

_HCF = """object-id=1
generator=hipSYCL SSCP
{.images
{.llvm-ir.global
variant=global-module
format=llvm-ir
{.exported-symbols
{._Z7sy_helpf
}._Z7sy_helpf
}.exported-symbols
{.imported-symbols
}.imported-symbols
}.llvm-ir.global
}.images
{.kernels
{._Z18__acpp_sscp_kernelIZ1fE3$_0EvRKT_
{.parameters
{.0
byte-size=8
}.0
}.parameters
}._Z18__acpp_sscp_kernelIZ1fE3$_0EvRKT_
}.kernels
"""


def test_parse_hcf_reads_the_tree():
    tree = parse_hcf(_HCF)
    image = tree["images"]["llvm-ir.global"]
    assert image["format"] == "llvm-ir"
    assert image["variant"] == "global-module"
    assert list(image["exported-symbols"]) == ["_Z7sy_helpf"]
    assert image["imported-symbols"] == {}
    kernel = tree["kernels"]["_Z18__acpp_sscp_kernelIZ1fE3$_0EvRKT_"]
    assert kernel["parameters"]["0"]["byte-size"] == "8"


def test_parse_hcf_stops_at_an_unbalanced_close():
    assert parse_hcf("a=1\n}.x\nb=2\n") == {"a": "1"}


_acpp = pytest.mark.skipif(
    shutil.which("acpp") is None, reason="needs acpp (AdaptiveCpp)"
)
_LIB = """#include <sycl/sycl.hpp>
{extra}
void f(sycl::queue &q, float *p) {{ q.single_task([=]{{ p[0] = 1; }}).wait(); }}
{more}
"""
_EXPORT = "SYCL_EXTERNAL float sy_help(float x) { return x * 2; }"


def _snap(tmp: Path, name: str, extra: str, more: str = ""):
    from abicheck.dumper import dump

    d = tmp / name
    d.mkdir()
    (d / "lib.cpp").write_text(_LIB.format(extra=extra, more=more))
    cmd = ["acpp", "--acpp-targets=generic", "-O1", "-fPIC", "-shared"]
    done = subprocess.run(
        [*cmd, "lib.cpp", "-o", "liba.so"], cwd=d, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return dump(d / "liba.so", [])


def _sycl_kinds(old, new):
    from abicheck.checker import compare

    return {
        c.kind.value
        for c in compare(old, new).changes
        if c.kind.value.startswith("sycl_")
    }


@pytest.mark.integration
@_acpp
def test_acpp_image_and_exports_are_read(tmp_path):
    snap = _snap(tmp_path, "lib", _EXPORT)
    assert snap.elf.sycl_images == [
        {"section": "hcf", "target": "acpp-global-module", "format": "llvm-ir"}
    ]
    assert snap.elf.sycl_kernel_requirements[0]["exported_symbols"] == ["_Z7sy_helpf"]


@pytest.mark.integration
@_acpp
@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ({"extra": _EXPORT}, {"extra": ""}, {"sycl_device_export_removed"}),
        ({"extra": _EXPORT}, {"extra": _EXPORT}, set()),
        # A kernel AdaptiveCpp names after its lambda is never consumer-visible.
        (
            {
                "extra": "",
                "more": "void g(sycl::queue &q, float *p) { q.single_task([=]{ p[1] = 2; }).wait(); }",
            },
            {"extra": ""},
            set(),
        ),
    ],
)
def test_acpp_edit_yields_its_sycl_finding(tmp_path, old, new, expected):
    a = _snap(tmp_path, "old", **old)
    b = _snap(tmp_path, "new", **new)
    assert _sycl_kinds(a, b) == expected


class _Section(dict):
    def __init__(self, data: bytes, sh_type: str = "SHT_PROGBITS", flags: int = 0x2):
        super().__init__(sh_type=sh_type, sh_flags=flags)
        self._data = data

    def data(self) -> bytes:
        return self._data


class _Elf:
    def __init__(self, *sections: _Section):
        self._sections = sections

    def iter_sections(self):
        return iter(self._sections)


_BLOB = (
    "object-id=7\ngenerator=hipSYCL SSCP\n"
    "{.images\n{.llvm-ir.global\nformat=llvm-ir\nvariant=global-sscp\n"
    "{.exported-symbols\n_Z3fooPf=1\n}.exported-symbols\n}.llvm-ir.global\n}.images\n"
    "{.kernels\n{._Z18__acpp_sscp_kernelX\n}._Z18__acpp_sscp_kernelX\n}.kernels\n"
)


def test_hcf_blob_in_readonly_data_becomes_image_and_row():
    data = b"junk\0" + _BLOB.encode() + b"\0tail"
    images, rows = read_hcf(_Elf(_Section(data)))
    assert images == [
        {"section": "hcf", "target": "acpp-global-sscp", "format": "llvm-ir"}
    ]
    assert rows == [
        {"kernels": ["_Z18__acpp_sscp_kernelX"], "exported_symbols": ["_Z3fooPf"]}
    ]


@pytest.mark.parametrize(
    "section",
    [
        _Section(_BLOB.encode() + b"\0", sh_type="SHT_NOBITS"),
        _Section(_BLOB.encode() + b"\0", flags=0),  # not allocated
        _Section(b"no container here\0"),
        _Section(b"generator=hipSYCL SSCP\0"),  # no object-id before it
    ],
)
def test_sections_without_a_readable_hcf_add_nothing(section):
    assert read_hcf(_Elf(section)) == ([], [])


@pytest.mark.parametrize(
    ("text", "images", "rows"),
    [
        # images= as a plain value: one image of unknown coverage, no crash.
        (
            "object-id=1\ngenerator=hipSYCL SSCP\nimages=x\n",
            [{"section": "hcf", "target": "", "format": "unknown"}],
            [{"kernels": []}],
        ),
        # A malformed export node leaves that image's list undecided.
        (
            "object-id=1\ngenerator=hipSYCL SSCP\n{.images\n{.i.v\nvariant=v\n"
            "exported-symbols=f\n}.i.v\n}.images\n",
            [{"section": "hcf", "target": "acpp-v", "format": "unknown"}],
            [{"kernels": []}],
        ),
    ],
)
def test_malformed_hcf_is_unknown_not_empty(text, images, rows):
    assert read_hcf(_Elf(_Section(text.encode() + b"\0"))) == (images, rows)


def test_truncated_export_node_is_undecided():
    """A blob cut inside exported-symbols records no (partial) export list."""
    text = (
        "object-id=1\ngenerator=hipSYCL SSCP\n{.images\n{.i.v\nvariant=v\n"
        "{.exported-symbols\nf=1\n"
    )
    images, rows = read_hcf(_Elf(_Section(text.encode() + b"\0")))
    assert images == [{"section": "hcf", "target": "", "format": "unknown"}]
    assert rows == [{"kernels": []}]


def test_one_unreadable_blob_leaves_every_export_undecided():
    from abicheck.compare.sycl_kernels import _lost_exports

    good = _BLOB.encode() + b"\0"
    bad = b"object-id=2\ngenerator=hipSYCL SSCP\nimages=x\n\0"
    _, rows = read_hcf(_Elf(_Section(good + bad)))
    old = [
        {"kernels": ["_Z18__acpp_sscp_kernelX"], "exported_symbols": ["_Z3fooPf"]},
        {"kernels": ["_Z18__acpp_sscp_kernelY"], "exported_symbols": ["_Z3barPf"]},
    ]
    assert _lost_exports(old, rows) == []
