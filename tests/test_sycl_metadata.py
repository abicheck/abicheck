# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Tests for abicheck.sycl_metadata — SYCL plugin/runtime metadata extraction.

ELF parsing is exercised with mocked pyelftools (no real binaries needed).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from abicheck.sycl_metadata import (
    _PI_SYMBOL_RE,
    SyclMetadata,
    SyclPluginInfo,
    _default_plugin_search_paths,
    _detect_backend_type,
    _detect_pi_version_from_symbols,
    _detect_sycl_implementation,
    _detect_ur_version_from_symbols,
    _extract_plugin_symbols,
    _is_plugin_candidate,
    discover_sycl_plugins,
    parse_sycl_metadata,
    parse_sycl_plugin,
)

# ---------------------------------------------------------------------------
# ELF mocking helpers
# ---------------------------------------------------------------------------


def _make_sym(name, *, bind="STB_GLOBAL", shndx=1, vis="STV_DEFAULT"):
    sym = MagicMock()
    sym.name = name
    sym.entry = {
        "st_info": {"bind": bind},
        "st_shndx": shndx,
        "st_other": {"visibility": vis},
    }
    return sym


def _make_dynsym(symbols):
    from elftools.elf.sections import SymbolTableSection

    sec = MagicMock(spec=SymbolTableSection)
    sec.name = ".dynsym"
    sec.iter_symbols.return_value = symbols
    return sec


def _patch_elf(sections):
    elf = MagicMock()
    elf.iter_sections.return_value = sections
    return patch("elftools.elf.elffile.ELFFile", return_value=elf)


def _write_elf(tmp_path: Path, name: str) -> Path:
    p = tmp_path / name
    p.write_bytes(b"\x7fELF" + b"\x00" * 60)
    return p


# ---------------------------------------------------------------------------
# _extract_plugin_symbols
# ---------------------------------------------------------------------------


class TestExtractPluginSymbols:
    def test_collects_matching_symbols(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        syms = [
            _make_sym(n)
            for n in (
                "piPluginInit",
                "piDevicesGet",
                "piextUSMHostAlloc",
                "piextension",
            )
        ]
        with _patch_elf([_make_dynsym(syms)]):
            result = _extract_plugin_symbols(so, _PI_SYMBOL_RE)
        assert result == ["piDevicesGet", "piPluginInit", "piextUSMHostAlloc"]

    def test_non_regular_file_returns_empty(self) -> None:
        # /dev/null is a char device — TOCTOU guard rejects it.
        import os

        if not os.path.exists("/dev/null"):
            pytest.skip("/dev/null missing")
        assert _extract_plugin_symbols(Path("/dev/null"), _PI_SYMBOL_RE) == []

    def test_skips_non_symbol_table_section(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        plain = MagicMock()  # not a SymbolTableSection
        with _patch_elf([plain]):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []

    def test_skips_non_dynsym_table(self, tmp_path: Path) -> None:
        from elftools.elf.sections import SymbolTableSection

        so = _write_elf(tmp_path, "libpi_cuda.so")
        sec = MagicMock(spec=SymbolTableSection)
        sec.name = ".symtab"
        sec.iter_symbols.return_value = [_make_sym("piPluginInit")]
        with _patch_elf([sec]):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"bind": "STB_LOCAL"},
            {"shndx": "SHN_UNDEF"},
            {"vis": "STV_HIDDEN"},
            {"vis": "STV_INTERNAL"},
        ],
    )
    def test_filtered_symbols(self, tmp_path: Path, kwargs) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        with _patch_elf([_make_dynsym([_make_sym("piPluginInit", **kwargs)])]):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []

    def test_empty_name_skipped(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        with _patch_elf([_make_dynsym([_make_sym("")])]):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []

    def test_non_matching_pattern_skipped(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        with _patch_elf([_make_dynsym([_make_sym("not_a_pi_symbol")])]):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []

    def test_denied_plugin_read_marks_inventory_failed(self, tmp_path: Path) -> None:
        from abicheck.model.availability import FactStatus

        (tmp_path / "libsycl.so").touch()
        _write_elf(tmp_path, "libpi_cuda.so")
        with patch("builtins.open", side_effect=PermissionError("permission denied")):
            metadata = parse_sycl_metadata(tmp_path)
        assert metadata is not None
        assert metadata.plugin_inventory_status is FactStatus.FAILED
        assert "permission denied" in metadata.plugin_scan_errors[0]

    def test_parse_error_returns_empty(self, tmp_path: Path) -> None:
        from elftools.common.exceptions import ELFError

        so = _write_elf(tmp_path, "libpi_cuda.so")
        with patch("elftools.elf.elffile.ELFFile", side_effect=ELFError("bad")):
            assert _extract_plugin_symbols(so, _PI_SYMBOL_RE) == []


# ---------------------------------------------------------------------------
# version + backend detection helpers
# ---------------------------------------------------------------------------


class TestVersionDetection:
    def test_pi_1_2(self) -> None:
        assert (
            _detect_pi_version_from_symbols(["piextUSMHostAlloc", "piextQueueCreate"])
            == "1.2"
        )

    def test_pi_1_1(self) -> None:
        assert _detect_pi_version_from_symbols(["piextDeviceSelect"]) == "1.1"

    def test_pi_1_0(self) -> None:
        assert _detect_pi_version_from_symbols(["piPluginInit"]) == "1.0"

    def test_pi_unknown(self) -> None:
        assert _detect_pi_version_from_symbols(["piRandom"]) == ""

    def test_ur_0_10(self) -> None:
        assert _detect_ur_version_from_symbols(["urBindlessImagesCreate"]) == "0.10"

    def test_ur_0_9(self) -> None:
        assert _detect_ur_version_from_symbols(["urVirtualMemReserve"]) == "0.9"

    def test_ur_0_8(self) -> None:
        assert _detect_ur_version_from_symbols(["urCommandBufferCreateExp"]) == "0.8"

    def test_ur_0_7(self) -> None:
        assert _detect_ur_version_from_symbols(["urAdapterGet"]) == "0.7"

    def test_ur_unknown(self) -> None:
        assert _detect_ur_version_from_symbols(["urRandom"]) == ""

    def test_ur_table_generation_returns_unknown_not_a_false_landmark_match(
        self,
    ) -> None:
        """The current UR export shape (real Intel oneAPI 2026.1 adapters,
        G30 pilot validation) exports only urGet<Category>ProcAddrTable
        getters -- never the legacy per-verb symbols this heuristic keys
        off. None of its own "Get...ProcAddrTable" names should accidentally
        satisfy a startswith() landmark check (e.g. urGetBindlessImagesExp
        ProcAddrTable must not match the "urBindlessImages" landmark) --
        version detection must honestly return "" rather than guess."""
        assert (
            _detect_ur_version_from_symbols(
                [
                    "urGetAdapterProcAddrTable",
                    "urGetBindlessImagesExpProcAddrTable",
                    "urGetVirtualMemProcAddrTable",
                    "urGetCommandBufferExpProcAddrTable",
                    "urGetPlatformProcAddrTable",
                ]
            )
            == ""
        )

    def test_backend_known(self) -> None:
        assert _detect_backend_type("cuda") == "cuda"

    def test_backend_unknown_passthrough(self) -> None:
        assert _detect_backend_type("weird") == "weird"


# ---------------------------------------------------------------------------
# parse_sycl_plugin
# ---------------------------------------------------------------------------


class TestParseSyclPlugin:
    def test_pi_plugin(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols",
            return_value=["piPluginInit", "piextUSMHostAlloc", "piextQueueCreate"],
        ):
            plugin = parse_sycl_plugin(so)
        assert plugin is not None
        assert plugin.name == "cuda"
        assert plugin.interface_type == "pi"
        assert plugin.pi_version == "1.2"
        assert plugin.backend_type == "cuda"

    def test_pi_plugin_missing_init(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libpi_cuda.so")
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols", return_value=["piFoo"]
        ):
            assert parse_sycl_plugin(so) is None

    def test_ur_plugin(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libur_adapter_level_zero.so")
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols",
            return_value=["urAdapterGet", "urVirtualMemReserve"],
        ):
            plugin = parse_sycl_plugin(so)
        assert plugin is not None
        assert plugin.name == "level_zero"
        assert plugin.interface_type == "ur"
        assert plugin.pi_version == "0.9"

    def test_ur_plugin_missing_adapter_get(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libur_adapter_opencl.so")
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols", return_value=["urFoo"]
        ):
            assert parse_sycl_plugin(so) is None

    @pytest.mark.parametrize(
        "root", ["urGetAdapterProcAddrTable", "urGetGlobalProcAddrTable"]
    )
    def test_ur_plugin_table_generation_recognized(
        self, tmp_path: Path, root: str
    ) -> None:
        """The current UR export shape (verified against a real Intel
        oneAPI 2026.1 install, G30 pilot validation) exports only
        urGet<Category>ProcAddrTable getters -- no legacy urAdapterGet at
        all. Must be recognized as a valid plugin, not silently rejected."""
        so = _write_elf(tmp_path, "libur_adapter_level_zero.so")
        table_symbols = [
            root,
            "urGetPlatformProcAddrTable",
            "urGetDeviceProcAddrTable",
            "urGetContextProcAddrTable",
            "urGetQueueProcAddrTable",
        ]
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols",
            return_value=table_symbols,
        ):
            plugin = parse_sycl_plugin(so)
        assert plugin is not None
        assert plugin.name == "level_zero"
        assert plugin.interface_type == "ur"
        assert plugin.entry_points == table_symbols
        # Honest "unknown" -- see _detect_ur_version_from_symbols's docstring.
        assert plugin.pi_version == ""

    def test_ur_plugin_missing_both_generations_markers(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libur_adapter_opencl.so")
        with patch(
            "abicheck.sycl_metadata._extract_plugin_symbols",
            # A near-miss: real category getters, but not the adapter one.
            return_value=["urGetPlatformProcAddrTable", "urGetDeviceProcAddrTable"],
        ):
            assert parse_sycl_plugin(so) is None

    def test_non_plugin_name(self, tmp_path: Path) -> None:
        so = _write_elf(tmp_path, "libsomething.so")
        assert parse_sycl_plugin(so) is None


# ---------------------------------------------------------------------------
# discovery / candidate matching
# ---------------------------------------------------------------------------


class TestPluginCandidate:
    @pytest.mark.parametrize(
        "name,expected",
        [
            ("libpi_cuda.so", True),
            ("libur_adapter_opencl.so", True),
            ("libsycl.so", False),
            ("random.txt", False),
        ],
    )
    def test_is_candidate(self, name, expected) -> None:
        assert _is_plugin_candidate(name) is expected


class TestDiscoverSyclPlugins:
    def test_discovers_and_dedups(self, tmp_path: Path) -> None:
        d1 = tmp_path / "a"
        d2 = tmp_path / "b"
        d1.mkdir()
        d2.mkdir()
        (d1 / "libpi_cuda.so").write_bytes(b"\x7fELF")
        (d2 / "libpi_cuda.so").write_bytes(b"\x7fELF")  # duplicate name
        (d1 / "notaplugin.so").write_bytes(b"x")

        fake = SyclPluginInfo(name="cuda", library="libpi_cuda.so")
        with patch(
            "abicheck.sycl_metadata.parse_sycl_plugin", return_value=fake
        ) as mock_parse:
            plugins = discover_sycl_plugins([d1, d2])
        # Deduplicated by filename → parsed only once.
        assert len(plugins) == 1
        assert mock_parse.call_count == 1

    def test_skips_missing_dir(self, tmp_path: Path) -> None:
        assert discover_sycl_plugins([tmp_path / "nope"]) == []

    def test_skips_subdirectories(self, tmp_path: Path) -> None:
        # An entry that is a directory (not a file) is skipped.
        (tmp_path / "libpi_cuda.so").mkdir()
        assert discover_sycl_plugins([tmp_path]) == []

    def test_parse_returns_none_excluded(self, tmp_path: Path) -> None:
        (tmp_path / "libpi_cuda.so").write_bytes(b"\x7fELF")
        with patch("abicheck.sycl_metadata.parse_sycl_plugin", return_value=None):
            assert discover_sycl_plugins([tmp_path]) == []


# ---------------------------------------------------------------------------
# _detect_sycl_implementation / _default_plugin_search_paths
# ---------------------------------------------------------------------------


class TestDetectImplementation:
    def test_dpcpp_libsycl(self, tmp_path: Path) -> None:
        (tmp_path / "libsycl.so").write_bytes(b"x")
        assert _detect_sycl_implementation(tmp_path) == "dpcpp"

    def test_dpcpp_versioned(self, tmp_path: Path) -> None:
        (tmp_path / "libsycl.so.7").write_bytes(b"x")
        assert _detect_sycl_implementation(tmp_path) == "dpcpp"

    def test_adaptivecpp(self, tmp_path: Path) -> None:
        (tmp_path / "libacpp-rt.so").write_bytes(b"x")
        assert _detect_sycl_implementation(tmp_path) == "adaptivecpp"

    def test_adaptivecpp_hipsycl(self, tmp_path: Path) -> None:
        (tmp_path / "libhipsycl-rt.so.1").write_bytes(b"x")
        assert _detect_sycl_implementation(tmp_path) == "adaptivecpp"

    def test_none(self, tmp_path: Path) -> None:
        assert _detect_sycl_implementation(tmp_path) == ""


class TestDefaultPluginSearchPaths:
    def test_from_env(self, monkeypatch) -> None:
        monkeypatch.setenv("SYCL_PI_PLUGINS_DIR", "/pi/dir")
        monkeypatch.setenv("SYCL_UR_ADAPTERS_DIR", "/ur/dir")
        paths = _default_plugin_search_paths()
        assert Path("/pi/dir") in paths
        assert Path("/ur/dir") in paths

    def test_empty_when_unset(self, monkeypatch) -> None:
        monkeypatch.delenv("SYCL_PI_PLUGINS_DIR", raising=False)
        monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)
        assert _default_plugin_search_paths() == []


# ---------------------------------------------------------------------------
# parse_sycl_metadata (top-level)
# ---------------------------------------------------------------------------


class TestParseSyclMetadata:
    def test_no_implementation_returns_none(self, tmp_path: Path) -> None:
        assert parse_sycl_metadata(tmp_path) is None

    def test_full_metadata(self, tmp_path: Path, monkeypatch) -> None:
        (tmp_path / "libsycl.so").write_bytes(b"x")
        sycl_sub = tmp_path / "sycl"
        sycl_sub.mkdir()
        extra = tmp_path / "extra"
        extra.mkdir()
        monkeypatch.setenv("SYCL_PI_PLUGINS_DIR", str(extra))
        monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)

        plugins = [
            SyclPluginInfo(name="cuda", library="libpi_cuda.so", pi_version="1.2"),
            SyclPluginInfo(name="opencl", library="libpi_opencl.so", pi_version="1.10"),
        ]
        with patch(
            "abicheck.sycl_metadata.discover_sycl_plugins", return_value=plugins
        ):
            meta = parse_sycl_metadata(tmp_path)
        assert meta is not None
        assert meta.implementation == "dpcpp"
        # Tuple-based max: "1.10" > "1.2".
        assert meta.pi_version == "1.10"
        assert str(sycl_sub) in meta.plugin_search_paths
        assert str(extra) in meta.plugin_search_paths

    def test_no_versions(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.delenv("SYCL_PI_PLUGINS_DIR", raising=False)
        monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)
        (tmp_path / "libsycl.so").write_bytes(b"x")
        plugins = [SyclPluginInfo(name="cuda", library="libpi_cuda.so", pi_version="")]
        with patch(
            "abicheck.sycl_metadata.discover_sycl_plugins", return_value=plugins
        ):
            meta = parse_sycl_metadata(tmp_path)
        assert meta is not None
        assert meta.pi_version == ""


class TestSyclMetadataModel:
    def test_plugin_map_keys(self) -> None:
        pi = SyclPluginInfo(name="cuda", library="libpi_cuda.so", interface_type="pi")
        ur = SyclPluginInfo(
            name="cuda", library="libur_adapter_cuda.so", interface_type="ur"
        )
        meta = SyclMetadata(plugins=[pi, ur])
        m = meta.plugin_map
        assert m[("pi", "cuda")] is pi
        assert m[("ur", "cuda")] is ur


def _plugin(path: Path, *strings: str) -> None:
    body = "int piPluginInit(void) { return 0; }\n" + "".join(
        f'__attribute__((used)) static const char s{i}[] = "{t}";\n'
        for i, t in enumerate(strings)
    )
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(path)],
        input=body,
        text=True,
        check=True,
    )


_NEEDS_CC = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("cc") is None,
    reason="cc must build an ELF plugin",
)


@_NEEDS_CC
@pytest.mark.parametrize(
    ("files", "version"),
    [
        (["libsycl.so", "libsycl.so.9", "libsycl.so.9.0.0"], "9.0.0"),
        (["libsycl.so.8"], "8"),
        (["libsycl.so.10.0.0", "libsycl.so.9.2.1"], "10.0.0"),  # numeric, not text
        (["libacpp-rt.so", "libacpp-rt.so.25.10.0"], "25.10.0"),
        (["libsycl.so"], ""),  # no versioned file: no fact
        (["libsycl.so", "libsycl-preview.so.9.0.0"], ""),  # another library
        # The detected implementation's file only: AdaptiveCpp beside DPC++
        # is not DPC++'s version.
        (["libsycl.so.8", "libacpp-rt.so.25.10.0"], "8"),
        (["libsycl.so", "libacpp-rt.so.25.10.0"], ""),
    ],
)
def test_runtime_version_from_the_versioned_file(
    tmp_path: Path, monkeypatch, files, version
) -> None:
    monkeypatch.delenv("SYCL_PI_PLUGINS_DIR", raising=False)
    monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)
    for name in files:
        (tmp_path / name).write_bytes(b"")
    meta = parse_sycl_metadata(tmp_path)
    assert meta is not None
    assert meta.runtime_version == version


@_NEEDS_CC
@pytest.mark.integration
@pytest.mark.parametrize(
    ("strings", "driver"),
    [
        (("libze_loader.so.1",), "libze_loader.so.1"),
        (("libOpenCL.so.1", "clGetPlatformIDs"), "libOpenCL.so.1"),
        (("libcuda.so.1",), "libcuda.so.1"),
        (("libamdhip64.so.6",), "libamdhip64.so.6"),
        ((), None),  # names no driver
        (("libOpenCL.so",), None),  # unversioned: not a driver interface
        (("libze_loader.so.1", "libcuda.so.1"), None),  # two drivers
        (("libamdhip64.so.5", "libamdhip64.so.6"), None),  # two majors
    ],
)
def test_plugin_driver_requirement_from_its_dlopen_name(
    tmp_path: Path, monkeypatch, strings, driver
) -> None:
    monkeypatch.delenv("SYCL_PI_PLUGINS_DIR", raising=False)
    monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)
    (tmp_path / "libsycl.so.8").write_bytes(b"")
    _plugin(tmp_path / "libpi_opencl.so", *strings)
    meta = parse_sycl_metadata(tmp_path)
    assert meta is not None
    assert [p.min_driver_version for p in meta.plugins] == [driver]


@_NEEDS_CC
@pytest.mark.integration
def test_runtime_and_driver_changes_are_reported(tmp_path: Path, monkeypatch) -> None:
    """Two live runtime trees through the detector: both kinds, which the
    extractor could not produce before (formerly a known gap)."""
    from abicheck.diff_sycl import _diff_sycl
    from abicheck.model import AbiSnapshot

    monkeypatch.delenv("SYCL_PI_PLUGINS_DIR", raising=False)
    monkeypatch.delenv("SYCL_UR_ADAPTERS_DIR", raising=False)
    snaps = []
    for side, (version, driver) in {
        "old": ("8.0.0", "libamdhip64.so.5"),
        "new": ("9.0.0", "libamdhip64.so.6"),
    }.items():
        tree = tmp_path / side
        tree.mkdir()
        (tree / f"libsycl.so.{version}").write_bytes(b"")
        _plugin(tree / "libpi_hip.so", driver)
        snap = AbiSnapshot(library="libsy.so", version=side)
        snap.sycl = parse_sycl_metadata(tree)
        snaps.append(snap)
    found = {(c.kind.value, c.old_value, c.new_value) for c in _diff_sycl(*snaps)}
    assert ("sycl_runtime_version_changed", "8.0.0", "9.0.0") in found
    assert (
        "sycl_backend_driver_req_changed",
        "libamdhip64.so.5",
        "libamdhip64.so.6",
    ) in found


@pytest.mark.parametrize(
    ("blob", "driver"),
    [
        (b"\0libOpenCL.so.1\0", "libOpenCL.so.1"),
        # Back to back, sharing one NUL: neither hides the other.
        (b"\0libamdhip64.so.5\0libamdhip64.so.6\0", None),
        (b"\0libze_loader.so.1\0libOpenCL.so.1\0", None),
        (b"\0libOpenCL.so.1\0libOpenCL.so.1\0", "libOpenCL.so.1"),
        (b"xlibOpenCL.so.1\0", None),  # not a whole string
        (b"\0libOpenCL.so.12x", None),
    ],
)
def test_driver_sonames_are_read_as_whole_strings(tmp_path: Path, blob, driver) -> None:
    from abicheck.extract.sycl_runtime_versions import plugin_driver_requirement

    so = tmp_path / "libpi_x.so"
    so.write_bytes(b"\x7fELF" + blob + b"pad")
    assert plugin_driver_requirement(so) == driver


@pytest.mark.parametrize("make", ["missing", "file"])
def test_unreadable_runtime_dir_has_no_version(tmp_path: Path, make: str) -> None:
    """A library directory that cannot be listed yields no version, not an error."""
    from abicheck.extract.sycl_runtime_versions import runtime_version

    target = tmp_path / "lib"
    if make == "file":
        target.write_text("")
    assert runtime_version(target) == ""


@pytest.mark.parametrize("make", ["missing", "empty", "dir"])
def test_unreadable_plugin_has_no_driver_requirement(tmp_path: Path, make: str) -> None:
    """A plugin that cannot be mapped (absent, empty, a directory) names no driver."""
    from abicheck.extract.sycl_runtime_versions import plugin_driver_requirement

    p = tmp_path / "libpi.so"
    if make == "empty":
        p.write_bytes(b"")
    elif make == "dir":
        p.mkdir()
    assert plugin_driver_requirement(p) is None


@pytest.mark.parametrize(
    ("elfclass", "little", "machine"),
    [(32, True, "EM_X86_64"), (64, False, "EM_X86_64"), (64, True, "EM_AARCH64")],
)
def test_kernel_requirements_are_unread_outside_x86_64_elf64(
    elfclass: int, little: bool, machine: str
) -> None:
    """Only x86-64 ELF64 property sets are decoded; other objects stay unread."""
    from abicheck.extract.sycl_properties import read_sycl_kernel_requirements

    elf = MagicMock(elfclass=elfclass, little_endian=little)
    elf.__getitem__.side_effect = lambda k: machine
    assert read_sycl_kernel_requirements(elf) is None
