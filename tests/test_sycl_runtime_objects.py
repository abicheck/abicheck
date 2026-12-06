"""Which ``.dynsym`` objects the SYCL runtime headers own (compare/sycl_runtime_objects.py)."""

from __future__ import annotations

import pytest

from abicheck.compare.sycl_runtime_objects import is_sycl_runtime_header_object
from abicheck.model import AbiSnapshot
from abicheck.model.elf_facts import ElfMetadata

# Seen in an icpx 2026.2 -fsycl library (tests/test_sycl_icpx.py).
INFO = "_ZN4sycl3_V16detail27compile_time_kernel_info_v121CompileTimeKernelInfoINS1_19__pf_kernel_wrapperI7sy_kernEEEE"
GUARD = "_ZGVZN4sycl3_V16detail19getDeviceKernelInfoI7sy_kernEERNS1_16DeviceKernelInfoEvE4Info"


def _snap(library="libsy.so", soname=""):
    snap = AbiSnapshot(library=library, version="1")
    snap.elf = ElfMetadata(soname=soname)
    return snap


@pytest.mark.parametrize(
    ("symbol", "owned"),
    [
        (INFO, True),
        (GUARD, True),
        ("_ZZN4sycl3_V16detail3fooEvE1x", True),
        # Public sycl:: API and the library's own objects are not header noise.
        ("_ZN4sycl3_V15queueC1Ev", False),
        ("_ZN2my6detail4dataE", False),
        ("g_table", False),
        # A user namespace that merely starts with "sycl" is not sycl::_V1.
        ("_ZN6syclfx3_V16detail1xE", False),
    ],
)
def test_runtime_header_objects(symbol, owned):
    assert is_sycl_runtime_header_object(_snap(), _snap(), symbol) is owned


@pytest.mark.parametrize(
    "runtime",
    [
        {"library": "libsycl.so.8"},
        {"soname": "libsycl.so.8"},
        {"library": "/opt/lib/libsycl.so"},
    ],
)
def test_the_runtime_itself_keeps_its_objects(runtime):
    """Checking libsycl itself: its detail objects are its own surface."""
    assert not is_sycl_runtime_header_object(_snap(**runtime), _snap(), INFO)
    assert not is_sycl_runtime_header_object(_snap(), _snap(**runtime), INFO)
