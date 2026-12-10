# SPDX-License-Identifier: Apache-2.0
"""Check the ABI of a SYCL kernel linked offline with an OpenCL C function."""

from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.run.sycl_dpcpp import _compile, _run
from abiforge.run.sycl_toolchains import SyclToolchain, record

EDIT = "offline_opencl_c_linked_kernel_argument_width"
KIND = "sycl_kernel_argument_abi_changed"
LOST_HELPER_EDIT = "offline_opencl_c_linked_kernel_loses_definition"
LOST_HELPER_KIND = "sycl_device_export_removed"
FUNCTION_KIND = "sycl_device_function_abi_changed"
_KERNEL = "_ZTS11MixedOpenCL"
_HOST = "x86_64-unknown-linux-gnu"
_DEVICE = "spir64-unknown-unknown"
_TOOLS = ("clang", "llvm-link", "llvm-spirv", "clang-offload-wrapper")
_REJECTED_WIDTH = "UR_RESULT_ERROR_INVALID_KERNEL_ARGUMENT_SIZE"
_MISSING_HELPER = "Symbols not found: [ twice ]"
_UNREGISTERED_HELPER = "No device image found for external symbol twice"
_DEVICE_REQUIREMENTS = "[SYCL/device requirements]\n"
_DEVICE_SOURCE = """#include <sycl/sycl.hpp>
extern "C" SYCL_EXTERNAL int twice(IMPORT_TYPE);
class MixedOpenCL;
void launch(sycl::queue &q, int *out, SCALAR seed) {
  q.single_task<MixedOpenCL>([=] { *out = twice(static_cast<IMPORT_TYPE>(seed)); }).wait();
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
  if (value != 14) {
    std::fprintf(stderr, "device value: %d\\n", value);
    return 4;
  }
  std::puts("ok");
  return 0;
} catch (const std::exception &error) {
  std::fprintf(stderr, "%s\\n", error.what());
  return 5;
}
"""


@dataclass(frozen=True)
class Provider:
    entries: str
    declares_export: bool = True
    defines_function: bool = True
    has_kernel: bool = False
    parameter_type: str = "int"


@dataclass(frozen=True)
class Case:
    name: str
    scalar: str
    verdict: str
    finding: tuple[str, str, str, str, str] | None
    rejection: str | tuple[str, ...] = ""
    link_helper: bool = False
    provider: Provider | None = None
    previous_provider: Provider | None = None
    declares_import: bool = True
    import_type: str = "int"

    @property
    def kinds(self) -> tuple[str, ...]:
        return (self.finding[0],) if self.finding is not None else ()


WIDTH = Case(
    EDIT,
    "long",
    "COMPATIBLE_WITH_RISK",
    (KIND, _KERNEL, "spir64", "(ptr64[5], i32)", "(ptr64[5], i64)"),
    rejection=_REJECTED_WIDTH,
    link_helper=True,
)
_MISSING_FINDING = (
    LOST_HELPER_KIND,
    "twice",
    f"{_KERNEL} on spir64",
    "defined",
    "required",
)
MISSING = Case(
    LOST_HELPER_EDIT, "int", "BREAKING", _MISSING_FINDING, rejection=_MISSING_HELPER
)
UNREGISTERED = Case(
    "offline_opencl_c_unregistered_provider",
    "int",
    "BREAKING",
    _MISSING_FINDING,
    rejection=_UNREGISTERED_HELPER,
    provider=Provider(""),
)
PROPERTY_ONLY = Case(
    "offline_opencl_c_provider_with_kernel_property_only",
    "int",
    "BREAKING",
    _MISSING_FINDING,
    rejection=_UNREGISTERED_HELPER,
    provider=Provider("", has_kernel=True),
)
_REGISTERED_PROVIDER = Provider("twice\n")
REGISTERED = Case(
    "offline_opencl_c_registered_provider",
    "int",
    "NO_CHANGE",
    None,
    provider=_REGISTERED_PROVIDER,
)
INCOMPATIBLE_PROVIDER = Case(
    "offline_opencl_c_local_definition_to_incompatible_provider",
    "int",
    "BREAKING",
    (FUNCTION_KIND, "twice", f"{_KERNEL} on spir64", "i32 (i32)", "i32 (f32)"),
    rejection="different signature",
    provider=Provider("twice\n", parameter_type="float"),
)
IMPORT_SIGNATURE_CHANGED = Case(
    "offline_opencl_c_caller_changes_import_signature",
    "int",
    "BREAKING",
    (FUNCTION_KIND, "twice", f"{_KERNEL} on spir64", "i32 (i32)", "i32 (f32)"),
    rejection=("different signature", "UR_RESULT_ERROR_PROGRAM_LINK_FAILURE"),
    provider=_REGISTERED_PROVIDER,
    previous_provider=_REGISTERED_PROVIDER,
    import_type="float",
)
_PROVIDER_REMOVED_FINDING = (
    LOST_HELPER_KIND,
    "twice",
    f"{_KERNEL} on spir64",
    "provided",
    "required",
)
REGISTRATION_REMOVED = Case(
    "offline_opencl_c_provider_loses_registration",
    "int",
    "BREAKING",
    _PROVIDER_REMOVED_FINDING,
    rejection=_UNREGISTERED_HELPER,
    provider=Provider(""),
    previous_provider=_REGISTERED_PROVIDER,
)
OTHER_REGISTERED_ENTRY = Case(
    "offline_opencl_c_provider_registers_a_kernel",
    "int",
    "NO_CHANGE",
    None,
    provider=Provider("companion\n", has_kernel=True),
)
EXPORT_DECLARATION_OMITTED = Case(
    "offline_opencl_c_provider_omits_export_declaration",
    "int",
    "BREAKING",
    _MISSING_FINDING,
    rejection=_UNREGISTERED_HELPER,
    provider=Provider("twice\n", declares_export=False),
)
FUNCTION_DEFINITION_OMITTED = Case(
    "offline_opencl_c_provider_omits_function_definition",
    "int",
    "BREAKING",
    _MISSING_FINDING,
    rejection=_MISSING_HELPER,
    provider=Provider("companion\n", defines_function=False, has_kernel=True),
)
IMPORT_DECLARATION_REMOVED = Case(
    "offline_opencl_c_caller_loses_import_declaration",
    "int",
    "BREAKING",
    _PROVIDER_REMOVED_FINDING,
    rejection=_MISSING_HELPER,
    provider=_REGISTERED_PROVIDER,
    previous_provider=_REGISTERED_PROVIDER,
    declares_import=False,
)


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


def _wrapper_command(llvm: Path) -> list[str]:
    return [
        str(llvm / "clang-offload-wrapper"),
        f"-host={_HOST}",
        "-kind=sycl",
        "-target=spir64",
        "-format=spirv",
        "-entries=entries.txt",
        "-properties=properties.txt",
        "-emit-reg-funcs",
    ]


def _build_library(
    toolchain: SyclToolchain,
    llvm: Path,
    side: Path,
    helper: Path | None,
    scalar: str,
    *,
    companion: tuple[Path, Provider] | None = None,
    declares_import: bool = True,
    import_type: str = "int",
) -> Path:
    side.mkdir()
    (side / "kernel.cpp").write_text(
        _DEVICE_SOURCE.replace("SCALAR", scalar).replace("IMPORT_TYPE", import_type)
    )
    (side / "api.h").write_text('extern "C" int mixed_anchor();\n')
    (side / "anchor.cpp").write_text(
        '#include "api.h"\nextern "C" int mixed_anchor() { return 17; }\n'
    )
    (side / "entries.txt").write_text(f"{_KERNEL}\n")
    properties = _DEVICE_REQUIREMENTS
    if companion is not None and declares_import:
        properties += "[SYCL/imported symbols]\ntwice=1|1\n"
    (side / "properties.txt").write_text(properties)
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
    images = [side / "linked.spv"]
    wrap = [*_wrapper_command(llvm), "linked.spv"]
    if companion is not None:
        payload, provider = companion
        (side / "provider.entries").write_text(provider.entries)
        properties = _DEVICE_REQUIREMENTS
        if provider.declares_export:
            properties += "[SYCL/exported symbols]\ntwice=1|1\n"
        if provider.has_kernel:
            properties += "[SYCL/kernel names]\ncompanion=1|1\n"
        (side / "provider.properties").write_text(properties)
        wrap.extend(
            [
                "-target=spir64",
                "-format=spirv",
                "-entries=provider.entries",
                "-properties=provider.properties",
                str(payload),
            ]
        )
        images.append(payload)
    return _link_wrapped_library(toolchain, llvm, side, wrap, images)


def _link_wrapped_library(
    toolchain: SyclToolchain,
    llvm: Path,
    side: Path,
    wrap: list[str],
    images: list[Path],
    *,
    library_name: str = "libmixed.so",
) -> Path:
    _compile([*wrap, "-o", "wrapper.bc"], side)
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
            library_name,
        ),
        side,
    )
    library = side / library_name
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name("__CLANG_OFFLOAD_BUNDLE__sycl-spir64")
        table = elf.get_section_by_name(".symtab")
        if section is None or not isinstance(table, SymbolTableSection):
            raise RuntimeError(
                "the host link omitted the wrapped SPIR-V section or symbol table"
            )
        data = section.data()
        for index, image in enumerate(images):
            symbols = table.get_symbol_by_name(f".sycl_offloading.{index}.data")
            if not symbols or len(symbols) != 1:
                raise RuntimeError(
                    f"the host link omitted the SPIR-V symbol for image {index}"
                )
            offset = symbols[0]["st_value"] - section["sh_addr"]
            end = offset + symbols[0]["st_size"]
            if (
                not 0 <= offset < end <= len(data)
                or data[offset:end] != image.read_bytes()
            ):
                raise RuntimeError(
                    f"the host link changed the SPIR-V payload of image {index}"
                )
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


def _compile_opencl(llvm: Path, root: Path, name: str, source: str) -> Path:
    (root / f"{name}.cl").write_text(source)
    bitcode = root / f"{name}.bc"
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
            f"{name}.cl",
            "-o",
            str(bitcode),
        ],
        root,
    )
    return bitcode


def _provider_payload(llvm: Path, root: Path, name: str, provider: Provider) -> Path:
    function = "twice" if provider.defines_function else "other"
    source = f"int {function}({provider.parameter_type} x) {{ return 2 * x; }}\n"
    if provider.has_kernel:
        source += (
            f"__kernel void companion(__global int *out) {{ *out = {function}(3); }}\n"
        )
    return _opencl_payload(llvm, root, name, source)


def _opencl_payload(llvm: Path, root: Path, name: str, source: str) -> Path:
    bitcode = _compile_opencl(llvm, root, name, source)
    payload = root / f"{name}.spv"
    _compile(
        [
            str(llvm / "llvm-spirv"),
            "--spirv-max-version=1.2",
            str(bitcode),
            "-o",
            str(payload),
        ],
        root,
    )
    return payload


def judge(root: Path, toolchain: SyclToolchain, *, case: Case = WIDTH) -> list[str]:
    """Build and launch the same wrapped images that abicheck compares."""
    root = root.resolve()
    llvm = _llvm_tools(toolchain)
    if llvm is None:
        raise RuntimeError("DPC++ offline-link tools are unavailable")
    helper = _compile_opencl(
        llvm, root, "helper", "int twice(int x) { return 2 * x; }\n"
    )
    sides = (
        ("old", "int", case.previous_provider is None, case.previous_provider, True),
        ("new", case.scalar, case.link_helper, case.provider, case.declares_import),
    )
    payloads: dict[tuple[bool, bool, str], Path] = {}
    libraries = []
    for version, scalar, link_helper, provider, declares_import in sides:
        companion = None
        if provider is not None:
            shape = (
                provider.defines_function,
                provider.has_kernel,
                provider.parameter_type,
            )
            if shape not in payloads:
                payloads[shape] = _provider_payload(
                    llvm, root, f"provider-{version}", provider
                )
            companion = (payloads[shape], provider)
        library = _build_library(
            toolchain,
            llvm,
            root / version,
            helper if link_helper else None,
            scalar,
            companion=companion,
            declares_import=declares_import,
            import_type=case.import_type if version == "new" else "int",
        )
        libraries.append(library)
    problems, kinds, verdict = _compare_libraries(
        root, libraries[0], libraries[1], case.verdict, case.finding
    )
    old, new = root / "old", root / "new"
    frozen = _build_consumer(toolchain, old, "int")
    if (baseline := _run(frozen, old, toolchain)) != "runs":
        problems.append(f"old consumer on the original image: {baseline}")
    expected_runtime = "fails" if case.rejection else "runs"
    if (
        replacement := _run(frozen, new, toolchain, expected_error=case.rejection)
    ) != expected_runtime:
        problems.append(f"old consumer on the replacement image: {replacement}")
    if case.scalar != "int":
        rebuilt = _build_consumer(toolchain, new, case.scalar)
        if (adapted := _run(rebuilt, new, toolchain)) != "runs":
            problems.append(f"rebuilt consumer on the replacement image: {adapted}")

    record(
        toolchain,
        case.name,
        expected=case.kinds,
        kinds=kinds,
        verdict=verdict,
        passed=not problems,
    )
    return problems


def _compare_libraries(
    root: Path,
    old: Path,
    new: Path,
    verdict: str,
    finding: tuple[str, str, str, str, str] | None,
) -> tuple[list[str], frozenset[str], str]:
    from abiforge.checkers import abicheck_cli
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot, snapshot

    live = []
    saved = []
    for version, library in (("old", old), ("new", new)):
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
        round_trip_snapshot(facts, snapshot_path)
        saved.append(snapshot_path)

    problems = []
    expected = {finding} if finding is not None else set()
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

    return problems, live_result.kinds, live_result.verdict
