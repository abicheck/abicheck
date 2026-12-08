# SPDX-License-Identifier: Apache-2.0
"""Check the ABI of a SYCL kernel linked offline with an OpenCL C function."""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

from elftools.elf.elffile import ELFFile

from abiforge.run.sycl_dpcpp import _compile, _run
from abiforge.run.sycl_toolchains import SyclToolchain, record

EDIT = "offline_opencl_c_linked_kernel_argument_width"
KIND = "sycl_kernel_argument_abi_changed"
LOST_HELPER_EDIT = "offline_opencl_c_linked_kernel_loses_definition"
LOST_HELPER_KIND = "sycl_device_export_removed"
_KERNEL = "_ZTS11MixedOpenCL"
_HOST = "x86_64-unknown-linux-gnu"
_DEVICE = "spir64-unknown-unknown"
_TOOLS = ("clang", "llvm-link", "llvm-spirv", "clang-offload-wrapper")
_REJECTED_WIDTH = "UR_RESULT_ERROR_INVALID_KERNEL_ARGUMENT_SIZE"
_MISSING_HELPER = "Symbols not found: [ twice ]"
_DEVICE_SOURCE = """#include <sycl/sycl.hpp>
extern "C" SYCL_EXTERNAL int twice(int);
class MixedOpenCL;
void launch(sycl::queue &q, int *out, SCALAR seed) {
  q.single_task<MixedOpenCL>([=] { *out = twice(static_cast<int>(seed)); }).wait();
}
"""
_CONSUMER = """#include <sycl/sycl.hpp>
#include <algorithm>
#include <cstdio>
#include <exception>
#include <string_view>
#include "api.h"

int main() try {
  if (mixed_anchor() != 17) return 1;
  sycl::queue q;
  auto ids = sycl::get_kernel_ids();
  auto id = std::find_if(ids.begin(), ids.end(), [](const sycl::kernel_id &id) {
    return std::string_view(id.get_name()) == "KERNEL_NAME";
  });
  if (id == ids.end()) return 2;
  auto bundle = sycl::get_kernel_bundle<sycl::bundle_state::executable>(q.get_context(), {*id});
  auto kernel = bundle.get_kernel(*id);
  auto *out = sycl::malloc_shared<int>(1, q);
  if (!out) return 3;
  *out = 0;
  const SCALAR seed = 7;
  q.submit([&](sycl::handler &h) {
    h.set_arg(0, out);
    h.set_arg(1, seed);
    h.single_task(kernel);
  }).wait_and_throw();
  const int value = *out;
  sycl::free(out, q);
  if (value != 14) return 4;
  std::puts("ok");
  return 0;
} catch (const std::exception &error) {
  std::fprintf(stderr, "%s\\n", error.what());
  return 5;
}
"""


def _llvm_tools(toolchain: SyclToolchain) -> Path | None:
    driver = shutil.which(toolchain.cxx)
    if driver is None:
        return None
    binary_dir = Path(driver).resolve().parent
    for directory in (binary_dir / "compiler", binary_dir):
        if all(os.access(directory / name, os.X_OK) for name in _TOOLS):
            return directory
    return None


def unavailable(toolchain: SyclToolchain) -> str | None:
    if reason := toolchain.available():
        return reason
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        return "the DPC++ registration reader needs x86-64 ELF"
    if _llvm_tools(toolchain) is None:
        return "needs DPC++ clang, llvm-link, llvm-spirv and clang-offload-wrapper"
    return None


def _build_library(
    toolchain: SyclToolchain, llvm: Path, side: Path, helper: Path | None, scalar: str
) -> Path:
    side.mkdir()
    (side / "kernel.cpp").write_text(_DEVICE_SOURCE.replace("SCALAR", scalar))
    (side / "api.h").write_text('extern "C" int mixed_anchor();\n')
    (side / "anchor.cpp").write_text(
        '#include "api.h"\nextern "C" int mixed_anchor() { return 17; }\n'
    )
    (side / "entries.txt").write_text(f"{_KERNEL}\n")
    (side / "properties.txt").write_text("[SYCL/device requirements]\n")
    _compile(
        toolchain.command(
            "-fsycl-targets=spir64",
            "-fsycl-device-only",
            "-c",
            "kernel.cpp",
            "-o",
            "kernel.bc",
        ),
        side,
    )
    bitcode = "kernel.bc"
    if helper is not None:
        _compile(
            [str(llvm / "llvm-link"), bitcode, str(helper), "-o", "linked.bc"], side
        )
        bitcode = "linked.bc"
    _compile(
        [
            str(llvm / "llvm-spirv"),
            "--spirv-max-version=1.2",
            bitcode,
            "-o",
            "linked.spv",
        ],
        side,
    )
    _compile(
        [
            str(llvm / "clang-offload-wrapper"),
            f"-host={_HOST}",
            "-kind=sycl",
            "-target=spir64",
            "-format=spirv",
            "-entries=entries.txt",
            "-properties=properties.txt",
            "-emit-reg-funcs",
            "linked.spv",
            "-o",
            "wrapper.bc",
        ],
        side,
    )
    _compile(
        [str(llvm / "clang"), "-c", "-fPIC", "wrapper.bc", "-o", "wrapper.o"], side
    )
    # The wrapper already contains registered device code. Link only the host
    # object here so the driver preserves the offline-linked SPIR-V bytes.
    _compile(
        toolchain.command(
            "-fno-sycl",
            "-shared",
            "-fPIC",
            "anchor.cpp",
            "wrapper.o",
            f"-L{toolchain.runtime_libdir()}",
            "-lsycl",
            "-o",
            "libmixed.so",
        ),
        side,
    )
    library = side / "libmixed.so"
    with library.open("rb") as stream:
        section = ELFFile(stream).get_section_by_name(
            "__CLANG_OFFLOAD_BUNDLE__sycl-spir64"
        )
        if section is None or section.data() != (side / "linked.spv").read_bytes():
            raise RuntimeError("the host link changed the packaged SPIR-V image")
    return library


def _build_consumer(toolchain: SyclToolchain, side: Path, scalar: str) -> Path:
    (side / "consumer.cpp").write_text(
        _CONSUMER.replace("KERNEL_NAME", _KERNEL).replace("SCALAR", scalar)
    )
    _compile(
        toolchain.command("consumer.cpp", f"-L{side}", "-lmixed", "-o", "consumer"),
        side,
    )
    return side / "consumer"


def judge(
    root: Path, toolchain: SyclToolchain, *, missing_helper: bool = False
) -> list[str]:
    """Build and launch the same wrapped images that abicheck compares."""
    from abicheck.serialization import save_snapshot
    from abiforge.checkers import abicheck_cli
    from abiforge.checkers.abicheck import CHECKER, snapshot

    root = root.resolve()
    llvm = _llvm_tools(toolchain)
    if llvm is None:
        raise RuntimeError("DPC++ offline-link tools are unavailable")
    (root / "helper.cl").write_text("int twice(int x) { return 2 * x; }\n")
    helper = root / "helper.bc"
    _compile(
        [
            str(llvm / "clang"),
            "-x",
            "cl",
            "-target",
            _DEVICE,
            "-cl-std=CL1.2",
            "-emit-llvm",
            "-c",
            "helper.cl",
            "-o",
            str(helper),
        ],
        root,
    )
    edit = LOST_HELPER_EDIT if missing_helper else EDIT
    kind = LOST_HELPER_KIND if missing_helper else KIND
    verdict = "BREAKING" if missing_helper else "COMPATIBLE_WITH_RISK"
    sides = (
        (("old", "int", helper), ("new", "int", None))
        if missing_helper
        else (("old", "int", helper), ("new", "long", helper))
    )
    live = []
    saved = []
    for version, scalar, definition in sides:
        library = _build_library(toolchain, llvm, root / version, definition, scalar)
        facts = snapshot(
            library,
            [library.with_name("api.h")],
            version=version,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
        live.append(facts)
        snapshot_path = library.with_suffix(".abi.json")
        save_snapshot(facts, snapshot_path)
        saved.append(snapshot_path)

    problems = []
    expected = (
        {(kind, "twice", f"{_KERNEL} on spir64", "defined", "required")}
        if missing_helper
        else {(kind, _KERNEL, "spir64", "(ptr64[5], i32)", "(ptr64[5], i64)")}
    )
    live_result = CHECKER.judge(*live)
    changes = {
        (
            finding.kind.lower(),
            finding.symbol,
            finding.field_name,
            finding.old_value,
            finding.new_value,
        )
        for finding in live_result.findings
        if finding.kind.lower().startswith("sycl_")
    }
    if live_result.verdict != verdict or changes != expected:
        problems.append(f"live: {live_result.verdict} with SYCL findings {changes}")

    public = abicheck_cli.run(saved[0], saved[1], root, headers=None, stem="stored")
    if (
        public.steps[-1].exit not in abicheck_cli.ANSWER_EXITS
        or "report" not in public.reports
    ):
        problems.append(f"stored comparison failed: {public.steps[-1].stderr_tail}")
    else:
        report = abicheck_cli.parse((root / public.reports["report"]).read_text())
        changes = {
            (
                change["kind"],
                change["symbol"],
                change.get("field_name"),
                change.get("old_value"),
                change.get("new_value"),
            )
            for change in report["changes"]
            if change["kind"].startswith("sycl_")
        }
        if report["verdict"] != verdict or changes != expected:
            problems.append(f"stored: {report['verdict']} with SYCL findings {changes}")

    old, new = root / "old", root / "new"
    frozen = _build_consumer(toolchain, old, "int")
    if (baseline := _run(frozen, old, toolchain)) != "runs":
        problems.append(f"old consumer on the original image: {baseline}")
    rejection = _MISSING_HELPER if missing_helper else _REJECTED_WIDTH
    if (
        replacement := _run(frozen, new, toolchain, expected_error=rejection)
    ) != "fails":
        problems.append(f"old consumer on the replacement image: {replacement}")
    if not missing_helper:
        rebuilt = _build_consumer(toolchain, new, "long")
        if (adapted := _run(rebuilt, new, toolchain)) != "runs":
            problems.append(f"rebuilt consumer on the replacement image: {adapted}")

    record(
        toolchain,
        edit,
        expected=(kind,),
        kinds=live_result.kinds,
        verdict=live_result.verdict,
        passed=not problems,
    )
    return problems
