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

from abicheck.extract.sycl_hcf import parse_hcf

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
