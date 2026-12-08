"""AdaptiveCpp's device code container (HCF) and findings on real ``acpp`` builds.

The parser is checked on a hand-written container; the integration tests
build libraries with ``acpp --acpp-targets=generic`` through ``abiforge/run/sycl_acpp.py`` (skipped without
``acpp``; CI's ``sycl-dpcpp`` job installs it with
``scripts/install_adaptivecpp.sh``).
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.header_compiler import installed_adaptivecpp_driver
from abicheck.extract.compiler_driver import (
    is_clang_family_binary,
    is_dpcpp_family_binary,
)
from abicheck.extract.headers.clang.layout_tool import run_layout_tool
from abicheck.extract.sycl_hcf import parse_hcf, read_hcf
from abiforge.run.sycl_acpp import (
    EDIT_BY_NAME as ACPP_EDIT_BY_NAME,
    EDITS as ACPP_EDITS,
    SOURCE_FINDINGS,
    SOURCE_REPLAY_TARGET_MACROS,
    judge,
    judge_source_replay,
)
from abiforge.run.sycl_dpcpp import (
    EDIT_BY_NAME as RUNTIME_EDIT_BY_NAME,
    judge as judge_runtime,
)
from abiforge.run.sycl_headers import ACPP_HEADER_EDITS, judge_header
from abiforge.run.sycl_toolchains import record, selected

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


@pytest.mark.parametrize("driver", ["acpp", "syclcc", "syclcc-clang"])
def test_adaptivecpp_driver_uses_single_document_clang_parser(driver):
    assert is_clang_family_binary(driver)
    assert not is_dpcpp_family_binary(driver)


@pytest.mark.parametrize("driver", ["bare", "installed", "workspace", "missing"])
@pytest.mark.parametrize(
    ("targets", "supported"),
    [
        (("generic",), True),
        (("omp",), True),
        (("omp.accelerated",), True),
        (("omp.library-only",), True),
        (("generic;omp",), True),
        (("omp.accelerated;generic",), True),
        (("cuda:sm_80",), False),
        (("generic;cuda:sm_80",), False),
        (("generic;generic",), True),
        (("omp;omp.accelerated",), False),
        (("generic", "omp"), False),
    ],
)
def test_adaptivecpp_driver_is_selected_from_scanner_path(
    tmp_path, monkeypatch, driver, targets, supported
):
    installed = tmp_path / "tools" / "acpp"
    workspace = tmp_path / "checkout" / "acpp"
    for exe in (installed, workspace):
        exe.parent.mkdir()
        exe.touch()
    monkeypatch.setattr(
        "shutil.which",
        lambda name: str(installed) if name == "acpp" and driver != "missing" else None,
    )
    recorded = {
        "bare": "acpp",
        "installed": str(installed),
        "workspace": str(workspace),
        "missing": "acpp",
    }
    flags = [f"--acpp-targets={target}" for target in targets]
    unit = CompileUnit(
        id="cu://provider.cpp",
        directory=str(workspace.parent),
        argv=["ccache", recorded[driver], *flags, "provider.cpp"],
        abi_relevant_flags=flags,
    )
    expected = str(installed) if supported and driver in {"bare", "installed"} else None
    assert installed_adaptivecpp_driver(unit) == expected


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


@pytest.mark.integration
@pytest.mark.sycl
@_acpp
def test_acpp_image_and_exports_are_read(tmp_path):
    snap = _snap(tmp_path, "lib", _EXPORT)
    assert snap.elf.sycl_images == [
        {"section": "hcf", "target": "acpp-global-module", "format": "llvm-ir"}
    ]
    assert snap.elf.sycl_kernel_requirements[0]["exported_symbols"] == ["_Z7sy_helpf"]


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("toolchain", selected("acpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("name", [e.name for e in ACPP_EDITS])
def test_acpp_edit_yields_its_sycl_finding(tmp_path, toolchain, name):
    edit = ACPP_EDIT_BY_NAME[name]
    if reason := toolchain.available():
        record(toolchain, name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain) == []


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("toolchain", selected("acpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    "name",
    [
        "aspect_selector_deny_cpu_default_changed",
        "aspect_selector_equivalent_default",
        "placeholder_buffer_window_default_offset_changed",
        "buffer_final_data_writeback_default_changed",
    ],
)
def test_acpp_runtime_edits_run_frozen_and_rebuilt_clients(tmp_path, toolchain, name):
    edit = RUNTIME_EDIT_BY_NAME[name]
    if reason := edit.unavailable(toolchain):
        record(toolchain, name, expected=edit.expected | edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge_runtime(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("toolchain", selected("acpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", ACPP_HEADER_EDITS, ids=lambda edit: edit.name)
def test_acpp_header_edits(tmp_path, toolchain, edit):
    if reason := toolchain.available():
        record(toolchain, edit.name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("toolchain", selected("acpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("target", SOURCE_REPLAY_TARGET_MACROS)
def test_acpp_replays_compile_database_target(tmp_path, monkeypatch, toolchain, target):
    reason = toolchain.available()
    if not reason and "omp.library-only" in target.split(";"):
        # Use the SDK clang for the library-only flavor, which accepts other C++ compilers.
        clang = toolchain.runtime_libdir().parent / "bin" / "clang++"
        if clang.is_file():
            monkeypatch.setenv("ACPP_CPU_CXX", str(clang))
        else:
            reason = (
                "the AdaptiveCpp SDK clang++ is required to replay omp.library-only"
            )
    if reason:
        record(
            toolchain,
            f"{target}_source_replay",
            expected=SOURCE_FINDINGS,
            unavailable=reason,
        )
        pytest.skip(reason)
    # Select a different default so omitted command-line targets cannot pass.
    monkeypatch.setenv("ACPP_TARGETS", "omp" if target == "generic" else "generic")
    assert judge_source_replay(tmp_path, toolchain, target=target) == []


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("toolchain", selected("acpp"), ids=lambda t: t.name)
def test_acpp_record_layout_uses_generic_frontend(tmp_path, toolchain):
    if reason := toolchain.available():
        pytest.skip(reason)
    header = tmp_path / "layout.hpp"
    header.write_text(
        "#ifdef __ACPP_ENABLE_LLVM_SSCP_TARGET__\n"
        "struct GenericRecord { char tag; int words[3]; };\n"
        "#endif\n"
    )
    layouts = run_layout_tool(
        str(tmp_path / "unused-layout-tool"),
        [header],
        [],
        lang="c++",
        gcc_path=toolchain.cxx,
        gcc_options=shlex.join(toolchain.flags),
        probe_names=["GenericRecord"],
    )
    assert layouts is not None
    (layout,) = layouts
    assert layout["size_bits"] == 128
    assert layout["alignment_bits"] == 32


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


@pytest.mark.parametrize(
    "tail",
    [
        # Nodes closed in opening order: balanced by count, not by name.
        b"object-id=2\ngenerator=hipSYCL SSCP\n{.images\n{.i.v\n{.exported-symbols\n"
        b"_Z3fooPf=1\n}.images\n}.i.v\n}.exported-symbols\n\0",
        # Cut short with no terminating NUL: runs to the section end.
        b"object-id=2\ngenerator=hipSYCL SSCP\n{.images\n{.i.v\n{.exported-symbols\n"
        b"_Z3fooPf=1\n",
        # A non-dict image beside a valid one.
        b"object-id=2\ngenerator=hipSYCL SSCP\n{.images\nbad=x\n{.i.v\nvariant=v\n"
        b"{.exported-symbols\n_Z3fooPf=1\n}.exported-symbols\n}.i.v\n}.images\n\0",
    ],
    ids=["closed-out-of-order", "no-terminating-nul", "non-dict-image"],
)
def test_incomplete_blob_never_decides_an_export(tail):
    """Old exports foo and bar; a partial new blob shows only foo: undecided."""
    from abicheck.compare.sycl_kernels import _lost_exports

    _, rows = read_hcf(_Elf(_Section(_BLOB.encode() + b"\0" + tail)))
    assert any("exported_symbols" not in r for r in rows)
    old = [
        {"kernels": ["_Z18__acpp_sscp_kernelX"], "exported_symbols": ["_Z3fooPf"]},
        {"kernels": [], "exported_symbols": ["_Z3barPf", "_Z3fooPf"]},
    ]
    assert _lost_exports(old, rows) == []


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
