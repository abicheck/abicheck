# SPDX-License-Identifier: Apache-2.0
"""Exercise CUDA image coverage using DPC++ and NVIDIA's cuobjdump."""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from elftools.elf.elffile import ELFFile

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import round_trip_snapshot, snapshot
from abiforge.run.sycl_dpcpp import _compile
from abiforge.run.sycl_toolchains import SyclToolchain, record

_KERNEL = "_ZTS11NativeStore"
_SECTION = "__CLANG_OFFLOAD_BUNDLE__sycl-nvptx64"
_ARGS = "sycl_kernel_argument_abi_changed"
_REMOVED = "sycl_image_target_removed"
_CUDA = "nvptx64-nvidia-cuda"
_HEADER = """#pragma once
#include <cstdint>
namespace sycl { inline namespace _V1 { class queue; } }
void submit(sycl::queue &, std::uint64_t *, std::uint64_t);
"""
_SOURCE = """#include <sycl/sycl.hpp>
#include "api.h"
class NativeStore;
void submit(sycl::queue &queue, std::uint64_t *out, std::uint64_t input) {
  auto captured = static_cast<CAPTURE>(input);
  queue.single_task<NativeStore>([=] { *out = captured + 7; });
}
"""
_ARCH = re.compile(r"^arch = (sm_\w+)$", re.M)
_PARAM = re.compile(
    r"Ordinal\s*:\s*(0x[0-9a-f]+)\s+Offset\s*:\s*(0x[0-9a-f]+)\s+Size\s*:\s*(0x[0-9a-f]+)"
)
_Build = tuple[tuple[str, ...], int, bool]
_BUILDS: dict[str, _Build] = {
    "two_arches": (("sm_80", "sm_90"), 32, False),
    "wider": (("sm_80", "sm_90"), 64, False),
    "with_feature_variant": (("sm_80", "sm_90", "sm_90a"), 32, False),
    "mixed_targets": (("sm_80",), 32, True),
    "spirv_only": ((), 32, True),
}

_Finding = tuple[str, str, str | None, str | None, str | None]


@dataclass(frozen=True)
class _Edit:
    name: str
    old: str
    new: str
    verdict: str
    findings: frozenset[_Finding]

    @property
    def kinds(self) -> set[str]:
        return {finding[0] for finding in self.findings}


_EDITS = (
    _Edit("cuda_same_fatbinary", "two_arches", "two_arches", "NO_CHANGE", frozenset()),
    _Edit(
        "cuda_native_argument_width",
        "two_arches",
        "wider",
        "COMPATIBLE_WITH_RISK",
        frozenset(
            (_ARGS, _KERNEL, f"nvptx64@{arch}", "(8B@0, 4B@8)", "(8B@0, 8B@8)")
            for arch in ("sm_80", "sm_90")
        ),
    ),
    _Edit(
        "cuda_feature_variant_removed",
        "with_feature_variant",
        "two_arches",
        "BREAKING",
        frozenset({(_REMOVED, "nvptx64@sm_90a", None, None, None)}),
    ),
    _Edit(
        "cuda_target_removed_from_mixed_library",
        "mixed_targets",
        "spirv_only",
        "BREAKING",
        frozenset({(_REMOVED, "nvptx64@sm_80", None, None, None)}),
    ),
)


def unavailable(toolchain: SyclToolchain) -> str | None:
    if reason := toolchain.available():
        return reason
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        return "the DPC++ CUDA fixture needs x86-64 Linux"
    missing = [
        tool for tool in ("ptxas", "fatbinary", "cuobjdump") if not shutil.which(tool)
    ]
    return f"needs the CUDA offline tools {', '.join(missing)}" if missing else None


def record_unavailable(toolchain: SyclToolchain, reason: str) -> None:
    for edit in _EDITS:
        record(toolchain, edit.name, expected=edit.kinds, unavailable=reason)


def target_flags(arches: tuple[str, ...], *, spirv: bool) -> tuple[str, ...]:
    """Explicit DPC++ target instances for CUDA 13 offline compilation."""
    targets = (["spir64"] if spirv else []) + ([_CUDA] if arches else [])
    options = ["-nocudainc", "-nocudalib", f"-fsycl-targets={','.join(targets)}"]
    for arch in arches:
        options.extend([f"-Xsycl-target-backend={_CUDA}", f"--offload-arch={arch}"])
    return tuple(options)


def _build(root: Path, name: str, build: _Build, toolchain: SyclToolchain) -> Path:
    arches, width, spirv = build
    library = root / f"lib{name}.so"
    _compile(
        toolchain.command(
            "-shared",
            "-fPIC",
            *target_flags(arches, spirv=spirv),
            f"-DCAPTURE=std::uint{width}_t",
            "kernel.cpp",
            "-o",
            library.name,
        ),
        root,
    )
    return library


def _native_layouts(library: Path) -> dict[str, list[tuple[int, ...]]]:
    with library.open("rb") as stream:
        section = ELFFile(stream).get_section_by_name(_SECTION)
        if section is None:
            return {}
        fatbinary = library.with_suffix(".fatbin")
        fatbinary.write_bytes(section.data())
    result = subprocess.run(
        ["cuobjdump", "--dump-elf", str(fatbinary)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    layouts = {}
    for block in re.split(r"(?m)(?=^Fatbin (?:elf|ptx) code:)", result.stdout):
        if not block.startswith("Fatbin elf code:"):
            continue
        arch = _ARCH.search(block)
        _, sep, kernel = block.partition(f"\n.nv.info.{_KERNEL}\n")
        if arch is None or not sep or arch[1] in layouts:
            raise RuntimeError(
                f"cuobjdump did not identify one {_KERNEL} per architecture"
            )
        layouts[arch[1]] = sorted(
            tuple(int(value, 16) for value in fields)
            for fields in _PARAM.findall(kernel.split("\n.nv.info.", 1)[0])
        )
    return layouts


def judge(root: Path, toolchain: SyclToolchain) -> list[str]:
    """Check fields in live and saved public comparisons of native images."""
    root = root.resolve()
    header = root / "api.h"
    header.write_text(_HEADER)
    (root / "kernel.cpp").write_text(_SOURCE)
    libraries = {}
    saved = {}
    problems = []
    for name, build in _BUILDS.items():
        arches, width, _ = build
        library = libraries[name] = _build(root, name, build, toolchain)
        layouts = _native_layouts(library)
        expected_layouts = {arch: [(0, 0, 8), (1, 8, width // 8)] for arch in arches}
        if layouts != expected_layouts:
            problems.append(f"{name} cuobjdump: {layouts} != {expected_layouts}")
        facts = snapshot(
            library,
            [header],
            version=name,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
        saved[name] = library.with_suffix(".abi.json")
        round_trip_snapshot(facts, saved[name])

    oracles_passed = not problems
    for edit in _EDITS:
        issues = []
        kinds = set()
        verdict = ""
        for label, inputs, headers in (
            ("live", libraries, ([header], [header])),
            ("stored", saved, None),
        ):
            run = abicheck_cli.run(
                inputs[edit.old],
                inputs[edit.new],
                root,
                headers=headers,
                stem=f"{edit.name}-{label}",
            )
            if (
                run.steps[-1].exit not in abicheck_cli.ANSWER_EXITS
                or "report" not in run.reports
            ):
                issues.append(f"{label} comparison failed: {run.steps[-1].stderr_tail}")
                continue
            report = abicheck_cli.parse((root / run.reports["report"]).read_text())
            verdict = report["verdict"]
            findings = {
                (
                    c["kind"],
                    c["symbol"],
                    c.get("field_name"),
                    c.get("old_value"),
                    c.get("new_value"),
                )
                for c in report["changes"]
                if c["kind"].startswith("sycl_")
            }
            kinds.update(c[0] for c in findings)
            if verdict != edit.verdict or findings != edit.findings:
                issues.append(f"{label}: {verdict} with SYCL findings {findings}")
        record(
            toolchain,
            edit.name,
            expected=edit.kinds,
            kinds=kinds,
            verdict=verdict,
            passed=oracles_passed and not issues,
        )
        problems.extend(f"{edit.name} {issue}" for issue in issues)
    return problems
