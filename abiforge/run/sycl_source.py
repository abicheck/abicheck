"""Exercise L4 replay of a real two-pass DPC++ build using its compile DB."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.run import sycl_cuda
from abiforge.run.sycl_dpcpp import _compile
from abiforge.run.sycl_headers import queue_alias_edit
from abiforge.run.sycl_toolchains import SyclToolchain, record

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_HOST_FINDINGS = {
    ("PUBLIC_MACRO_VALUE_CHANGED", "SYCL_CLIENT_FACTOR"),
    ("INLINE_BODY_CHANGED", "client_value"),
}
SOURCE_REPLAY_KINDS = frozenset(kind for kind, _ in _HOST_FINDINGS)
_CUDA_ARCHES = ("sm_80", "sm_90")
_CUDA_FLAGS = sycl_cuda.target_flags(_CUDA_ARCHES, spirv=True)
_CUDA_ALIAS_FLAGS = (
    "-nocudainc",
    "-nocudalib",
    "-fsycl-targets=spir64,nvidia_gpu_sm_80,nvidia_gpu_sm_90",
)


@dataclass(frozen=True)
class ReplayEdit:
    name: str
    host: int
    device: int
    flags: tuple[str, ...] = ()
    aot: int = 12
    pvc: int = 18
    cuda_sm80: int = 8
    required_tools: tuple[str, ...] = ()
    forwarded_cpu_macros: bool = False

    def unavailable(self) -> str | None:
        missing = [tool for tool in self.required_tools if shutil.which(tool) is None]
        return f"needs offline tools {', '.join(missing)}" if missing else None

    @property
    def expected(self) -> set[tuple[str, str]]:
        findings = set(_HOST_FINDINGS) if self.host != 2 else set()
        for changed, target in (
            (self.device != 6, "spir64"),
            (self.aot != 12, "spir64_x86_64"),
            (self.pvc != 18, "intel_gpu_pvc"),
            (self.cuda_sm80 != 8, "nvptx64@sm_80"),
        ):
            if changed:
                findings.update(
                    (kind, f"{symbol} [SYCL device {target}]")
                    for kind, symbol in _HOST_FINDINGS
                )
        return findings


SOURCE_REPLAY_EDITS = (
    ReplayEdit("host_source_replay", host=3, device=6),
    ReplayEdit(
        "device_source_replay",
        host=2,
        device=9,
        flags=("--offload-new-driver", "-fsycl-targets=spir64", "-sycl-std=2020"),
    ),
    ReplayEdit("host_and_device_source_replay", host=3, device=9),
    ReplayEdit("unchanged_source_replay", host=2, device=6),
    ReplayEdit(
        "cpu_aot_source_replay",
        host=2,
        device=6,
        aot=15,
        flags=("-fsycl-targets=spir64_x86_64",),
    ),
    ReplayEdit(
        "multi_target_aot_source_replay",
        host=2,
        device=6,
        aot=15,
        flags=("--offload-new-driver", "-fsycl-targets=spir64,spir64_x86_64"),
    ),
    ReplayEdit(
        "forwarded_cpu_macros_source_replay",
        host=2,
        device=6,
        aot=15,
        flags=("--offload-new-driver", "-fsycl-targets=spir64,spir64_x86_64"),
        forwarded_cpu_macros=True,
    ),
    ReplayEdit(
        "multi_target_host_and_generic_source_replay",
        host=3,
        device=9,
        flags=("-fsycl-targets=spir64,spir64_x86_64",),
    ),
    ReplayEdit(
        "intel_gpu_aot_source_replay",
        host=2,
        device=6,
        pvc=21,
        flags=("-fsycl-targets=intel_gpu_pvc,intel_gpu_bmg",),
        required_tools=("ocloc",),
    ),
    ReplayEdit(
        "mixed_cuda_source_replay",
        host=2,
        device=6,
        cuda_sm80=10,
        flags=_CUDA_FLAGS,
        required_tools=("ptxas", "fatbinary"),
    ),
    ReplayEdit(
        "mixed_cuda_target_alias_source_replay",
        host=2,
        device=6,
        flags=_CUDA_ALIAS_FLAGS,
        required_tools=("ptxas", "fatbinary"),
    ),
)

_HEADER = """#pragma once
extern "C" int campaign_anchor();
{forwarded_checks}
#if defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_GPU_PVC__)
#define SYCL_CLIENT_FACTOR {pvc}
inline constexpr int client_value() {{ return {pvc}; }}
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_GPU_BMG__)
#define SYCL_CLIENT_FACTOR 24
inline constexpr int client_value() {{ return 24; }}
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_X86_64__)
#if {multi} && defined(__SYCL_ALL_DEVICES_HAVE_cpu__)
#error Multi-target replay lost the generic target
#endif
{cpu_macros}
inline constexpr int client_value() {{ return SYCL_CLIENT_FACTOR; }}
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_NVIDIA_GPU_SM_80__)
#define SYCL_CLIENT_FACTOR {cuda_sm80}
inline constexpr int client_value() {{ return {cuda_sm80}; }}
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_NVIDIA_GPU_SM_90__)
#define SYCL_CLIENT_FACTOR 9
inline constexpr int client_value() {{ return 9; }}
#elif defined(__SYCL_DEVICE_ONLY__)
#define SYCL_CLIENT_FACTOR {device}
inline constexpr int client_value() {{ return {device}; }}
#else
#define SYCL_CLIENT_FACTOR {host}
inline constexpr int client_value() {{ return {host}; }}
#endif
"""
_CLIENT = """#include "public.hpp"
static_assert(SYCL_LANGUAGE_VERSION >= 202012L);
#if defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_GPU_PVC__)
static_assert(SYCL_CLIENT_FACTOR == {pvc});
static_assert(client_value() == {pvc});
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_GPU_BMG__)
static_assert(SYCL_CLIENT_FACTOR == 24);
static_assert(client_value() == 24);
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_INTEL_X86_64__)
static_assert(SYCL_CLIENT_FACTOR == {aot});
static_assert(client_value() == {aot});
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_NVIDIA_GPU_SM_80__)
static_assert(SYCL_CLIENT_FACTOR == {cuda_sm80});
static_assert(client_value() == {cuda_sm80});
#elif defined(__SYCL_DEVICE_ONLY__) && defined(__SYCL_TARGET_NVIDIA_GPU_SM_90__)
static_assert(SYCL_CLIENT_FACTOR == 9);
static_assert(client_value() == 9);
#elif defined(__SYCL_DEVICE_ONLY__)
static_assert(SYCL_CLIENT_FACTOR == {device});
static_assert(client_value() == {device});
#else
static_assert(SYCL_CLIENT_FACTOR == {host});
static_assert(client_value() == {host});
#endif
"""


_FORWARDED_CHECKS = """
#if ABIFORGE_MACRO_ORDER != 2
#error macro actions did not keep their original ordering
#endif
#if !defined(__SYCL_DEVICE_ONLY__) || !defined(__SYCL_TARGET_INTEL_X86_64__)
#ifdef ABIFORGE_AOT_FACTOR
#error CPU AOT macro reached an unselected frontend
#endif
#endif
"""
_FORWARDED_CPU_MACROS = """
#if ABIFORGE_AOT_FACTOR == 12
#define SYCL_CLIENT_FACTOR 12
#elif ABIFORGE_AOT_FACTOR == 15
#define SYCL_CLIENT_FACTOR 15
#else
#error expected the forwarded CPU AOT macro
#endif
"""


def _forwarded_macros(value: int) -> tuple[str, ...]:
    cpu_only = "-Xsycl-target-frontend=spir64_x86_64"
    return (
        cpu_only,
        "-DABIFORGE_MACRO_ORDER=1",
        "-DABIFORGE_MACRO_ORDER=2",
        cpu_only,
        "-DABIFORGE_AOT_FACTOR=1",
        cpu_only,
        "-UABIFORGE_AOT_FACTOR",
        cpu_only,
        f"-DABIFORGE_AOT_FACTOR={value}",
    )


def _build_source_snapshot(
    directory: Path,
    header: Path,
    version: str,
    toolchain: SyclToolchain,
    build_flags: tuple[str, ...],
    snapshot_flags: tuple[str, ...],
    *,
    replay_provider: str | None = None,
) -> AbiSnapshot:
    from abiforge.checkers.abicheck import round_trip_snapshot, snapshot

    src = header.parent
    provider = src / "provider.cpp"
    provider.write_text(_PROVIDER)
    obj = src / "provider.o"
    compiler = toolchain.command(
        *build_flags, "-fPIC", "-c", "provider.cpp", "-o", obj.name
    )
    _compile(compiler, src)
    library = directory / "libprovider.so"
    _compile(
        toolchain.command(*build_flags, "-shared", str(obj), "-o", str(library)), src
    )
    if replay_provider is not None:
        provider.write_text(replay_provider)
    build_info = directory / "compile_commands.json"
    build_info.write_text(
        json.dumps(
            [
                {
                    "directory": str(src),
                    "file": "provider.cpp",
                    "output": obj.name,
                    "arguments": compiler,
                }
            ]
        )
    )
    snap = snapshot(
        library,
        [header],
        version=version,
        is_cxx=True,
        backend="clang",
        compiler=toolchain.cxx,
        gcc_options=shlex.join((*toolchain.flags, *snapshot_flags)),
        build_info=build_info,
        sources=directory,
    )
    return round_trip_snapshot(snap, directory / "snapshot.json")


_PROVIDER = '#include "public.hpp"\nextern "C" int campaign_anchor() { return 1; }\n'
DEVICE_SOURCE_REMOVAL_EDITS = {
    "complete_device_source_removal": frozenset(
        {
            ("PUBLIC_MACRO_VALUE_CHANGED", "CLIENT_FACTOR"),
            ("INLINE_FUNCTION_REMOVED", "device_client_value"),
        }
    ),
    "recovered_device_source": frozenset(
        {
            ("PUBLIC_MACRO_VALUE_CHANGED", "CLIENT_FACTOR"),
            ("SOURCE_FACT_COVERAGE_INCOMPLETE", ""),
        }
    ),
}


def judge_device_source_removal(
    root: Path, toolchain: SyclToolchain, *, recover: bool
) -> list[str]:
    """Compare a true withdrawal with the same absence in a recovered device AST."""
    from abiforge.checkers.abicheck import CHECKER

    flags = ("--offload-new-driver", "-fsycl-targets=spir64", "-sycl-std=2020")
    snapshots = []
    for side in ("old", "new"):
        new = side == "new"
        directory = root.resolve() / side
        directory.mkdir()
        header = directory / "public.hpp"
        header.write_text(
            "#pragma once\n"
            'extern "C" int campaign_anchor();\n'
            "#if defined(__SYCL_DEVICE_ONLY__)\n"
            f"#define CLIENT_FACTOR {2 if new else 1}\n"
            f"#if {int(not new or recover)} && !defined(ABIFORGE_INCOMPLETE_ARCHIVE)\n"
            "inline int device_client_value() { return 7; }\n"
            "#endif\n#endif\n"
        )
        # Build valid libraries. Only the saved replay input in the damaged
        # side loses its device declaration and contains a parse error.
        archived = (
            "#define ABIFORGE_INCOMPLETE_ARCHIVE 1\n"
            + _PROVIDER
            + "#if defined(__SYCL_DEVICE_ONLY__)\n"
            + "int invalid_definition = unavailable_device_value;\n"
            + "#endif\n"
            if new and recover
            else None
        )
        snapshots.append(
            _build_source_snapshot(
                directory,
                header,
                side,
                toolchain,
                flags,
                flags,
                replay_provider=archived,
            )
        )

    device = " [SYCL device spir64]"
    edit = "recovered_device_source" if recover else "complete_device_source_removal"
    expected = {
        (kind, symbol + device) for kind, symbol in DEVICE_SOURCE_REMOVAL_EDITS[edit]
    }
    result = CHECKER.judge(*snapshots)
    observed = {
        (finding.kind, finding.symbol)
        for finding in result.findings
        if finding.symbol.endswith(device)
    }
    problems = []
    if observed != expected or result.verdict != "API_BREAK":
        problems.append(f"{result.verdict} with device findings {sorted(observed)}")
    for side, snap in zip(("old", "new"), snapshots, strict=True):
        pack = snap.build_source
        extractors = pack.manifest.extractors if pack is not None else ()
        replay = [item for item in extractors if item.name == "source_abi:clang"]
        partial = recover and side == "new"
        expected_status = "partial" if partial else "ok"
        if [item.status for item in replay] != [expected_status]:
            problems.append(
                f"{side} source replay status was expected to be {expected_status}"
            )
        if partial and not any("SYCL device spir64" in item.detail for item in replay):
            problems.append(
                "new source replay status omitted the incomplete device projection"
            )
    lost_mappings = {
        "SOURCE_DECL_BINARY_SYMBOL_MISMATCH",
        "SOURCE_TO_BINARY_MAPPING_CHANGED",
    } & result.kinds
    if lost_mappings:
        problems.append(
            f"unchanged provider reported lost mappings {sorted(lost_mappings)}"
        )
    record(
        toolchain,
        edit,
        expected={kind for kind, _ in expected},
        kinds={kind for kind, _ in observed},
        verdict=result.verdict,
        passed=not problems,
    )
    return problems


def judge_queue_alias_replay(
    root: Path, toolchain: SyclToolchain, *, retarget: bool
) -> list[str]:
    """Judge the alias in saved source projections of the compiler's real build."""
    from abiforge.checkers.abicheck import (
        has_resolved_source_alias,
        source_finding_kinds,
    )

    adaptive = toolchain.family == "acpp"
    edit = queue_alias_edit(adaptive=adaptive, retarget=retarget)
    flags = () if adaptive else ("-fsycl-targets=spir64", "-sycl-std=2020")
    expected = {"PUBLIC_TYPEDEF_TARGET_CHANGED"} if retarget else set()
    sides = []
    problems = []
    for side, source in (("old", edit.old), ("new", edit.new)):
        directory = root.resolve() / side
        directory.mkdir()
        header = directory / "public.hpp"
        header.write_text(source)
        snap = _build_source_snapshot(directory, header, side, toolchain, flags, flags)
        abi = snap.build_source.source_abi if snap.build_source else None
        if abi is None:
            problems.append(f"{side} snapshot did not replay the compile database")
            continue
        projections = {"host": abi, **abi.sycl_device_targets}
        if projections.keys() != ({"host"} if adaptive else {"host", "spir64"}):
            problems.append(f"{side} replayed {sorted(projections)}")
        for target, surface in projections.items():
            if not has_resolved_source_alias(surface, edit.subject):
                problems.append(f"{side} {target} omitted the resolved queue alias")
        sides.append(projections)

    kinds = set()
    if len(sides) == 2:
        old, new = sides
        for name in old.keys() & new.keys():
            actual = source_finding_kinds(old[name], new[name], edit.subject)
            kinds.update(actual)
            if actual != expected:
                problems.append(
                    f"{name} {edit.subject}: {sorted(actual)} != {sorted(expected)}"
                )
    record(
        toolchain,
        f"{edit.name}_source_replay",
        expected=expected,
        kinds=kinds,
        verdict="API_BREAK" if retarget else "NO_CHANGE",
        passed=not problems,
    )
    return problems


def judge_source_replay(
    edit: ReplayEdit, root: Path, toolchain: SyclToolchain
) -> list[str]:
    """Compare persisted source evidence after testing both compiler contexts."""
    from abiforge.checkers.abicheck import CHECKER

    snapshots = {}
    problems = []
    root = root.resolve()
    targets = next(
        (
            arg.split("=", 1)[1]
            for arg in edit.flags
            if arg.startswith("-fsycl-targets=")
        ),
        "spir64",
    ).split(",")
    multi = int("spir64" in targets and "spir64_x86_64" in targets)
    cuda = edit.flags in (_CUDA_FLAGS, _CUDA_ALIAS_FLAGS)
    if cuda:
        targets = ["spir64", *(f"nvptx64@{arch}" for arch in _CUDA_ARCHES)]
    for side, host, device, aot, pvc, cuda_sm80 in (
        ("old", 2, 6, 12, 18, 8),
        ("new", edit.host, edit.device, edit.aot, edit.pvc, edit.cuda_sm80),
    ):
        directory = root / side
        src = directory / "src"
        src.mkdir(parents=True)
        header = src / "public.hpp"
        header.write_text(
            _HEADER.format(
                device=device,
                host=host,
                pvc=pvc,
                cuda_sm80=cuda_sm80,
                multi=multi,
                forwarded_checks=_FORWARDED_CHECKS if edit.forwarded_cpu_macros else "",
                cpu_macros=_FORWARDED_CPU_MACROS
                if edit.forwarded_cpu_macros
                else f"#define SYCL_CLIENT_FACTOR {aot}",
            )
        )
        (src / "client.cpp").write_text(
            _CLIENT.format(
                device=device, host=host, aot=aot, pvc=pvc, cuda_sm80=cuda_sm80
            )
        )
        build_flags = (
            (*edit.flags, *_forwarded_macros(aot))
            if edit.forwarded_cpu_macros
            else edit.flags
        )
        _compile(toolchain.command(*build_flags, "-fsyntax-only", "client.cpp"), src)
        persisted = _build_source_snapshot(
            directory, header, side, toolchain, build_flags, edit.flags
        )
        snapshots[side] = persisted
        source_abi = (
            persisted.build_source.source_abi if persisted.build_source else None
        )
        observed_targets = set(source_abi.sycl_device_targets) if source_abi else set()
        if observed_targets != set(targets):
            problems.append(
                f"{side} source targets {sorted(observed_targets)} != {targets}"
            )
        if cuda and source_abi is not None:
            expected_values = {
                "spir64": str(device),
                "nvptx64@sm_80": str(cuda_sm80),
                "nvptx64@sm_90": "9",
            }
            observed_values = {
                target: macro.value
                for target, projection in source_abi.sycl_device_targets.items()
                for macro in projection.reachable_macros
                if macro.qualified_name == "SYCL_CLIENT_FACTOR"
            }
            if observed_values != expected_values:
                problems.append(
                    f"{side} device values {observed_values} != {expected_values}"
                )

    if "-sycl-std=2020" in edit.flags:
        for side, snap in snapshots.items():
            build = snap.build_source.build_evidence if snap.build_source else None
            if build is None or not any(
                "-sycl-std=2020" in unit.abi_relevant_flags
                for unit in build.compile_units
            ):
                problems.append(
                    f"{side} snapshot omitted the explicit SYCL language mode"
                )

    result = CHECKER.judge(snapshots["old"], snapshots["new"])
    if "SOURCE_FACT_COVERAGE_INCOMPLETE" in result.kinds:
        problems.append("source replay unexpectedly reported incomplete coverage")
    relevant = {
        (finding.kind, finding.symbol)
        for finding in result.findings
        if finding.kind in SOURCE_REPLAY_KINDS
    }
    if relevant != edit.expected:
        problems.append(
            f"source findings {sorted(relevant)} != {sorted(edit.expected)}"
        )
    expected_verdict = "API_BREAK" if edit.expected else "NO_CHANGE"
    if result.verdict != expected_verdict:
        problems.append(f"verdict {result.verdict} != {expected_verdict}")
    record(
        toolchain,
        edit.name,
        expected={kind for kind, _ in edit.expected},
        kinds=result.kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems


def judge_feature_macro_withdrawal(
    root: Path, toolchain: SyclToolchain, *, backend: bool
) -> list[str]:
    """Withdraw a language or OpenCL feature macro only from the SPIR64 API."""
    from abiforge.checkers.abicheck import CHECKER

    if backend:
        feature = "opencl_backend"
        public_macro = "PUBLIC_OPENCL_QUEUE_API"
        public_function = "opencl_queue_api"
        enable = "defined(SYCL_BACKEND_OPENCL)"
        switch = "-DABIFORGE_NO_OPENCL"
        prelude = """#include <sycl/feature_test.hpp>
#ifdef ABIFORGE_NO_OPENCL
#undef SYCL_BACKEND_OPENCL
#endif
"""
    else:
        feature = "language"
        public_macro = "LIB_SYCL_2020_QUEUE_API"
        public_function = "queue_api"
        enable = "defined(SYCL_LANGUAGE_VERSION) && SYCL_LANGUAGE_VERSION >= 202012L"
        switch = "-USYCL_LANGUAGE_VERSION"
        prelude = ""
    diagnostic = "missing public queue API"
    expected = {
        ("PUBLIC_MACRO_REMOVED", f"{public_macro} [SYCL device spir64]"),
        ("INLINE_FUNCTION_REMOVED", f"{public_function} [SYCL device spir64]"),
    }
    snapshots = []
    problems = []
    for side in ("old", "new"):
        directory = root.resolve() / side
        directory.mkdir()
        header = directory / "public.hpp"
        header.write_text(
            prelude
            + f"""#if {enable}
#define {public_macro} 1
inline constexpr int {public_function}() {{ return 1; }}
#endif
extern "C" int campaign_anchor();
"""
        )
        flags = ("-fsycl-targets=spir64", "-sycl-std=2020")
        if side == "new":
            flags += ("-Xsycl-target-frontend=spir64", switch)
        for context, guard in (
            ("host", "!defined(__SYCL_DEVICE_ONLY__)"),
            ("device", "defined(__SYCL_DEVICE_ONLY__)"),
        ):
            client = directory / f"{context}_client.cpp"
            client.write_text(
                '#include "public.hpp"\n'
                f"#if {guard}\n"
                f"#ifndef {public_macro}\n"
                f"#error {diagnostic}\n"
                f"#endif\nstatic_assert({public_function}() == 1);\n#endif\n"
            )
            built = subprocess.run(
                toolchain.command(*flags, "-fsyntax-only", client.name),
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            missing = side == "new" and context == "device"
            if missing:
                if built.returncode == 0 or diagnostic not in built.stderr:
                    problems.append(
                        "the replacement device frontend must reject the old client"
                    )
            elif built.returncode:
                problems.append(
                    f"{side} {context} client failed: {built.stderr[-500:]}"
                )
        snapshots.append(
            _build_source_snapshot(directory, header, side, toolchain, flags, flags)
        )

    result = CHECKER.judge(*snapshots)
    observed = {(finding.kind, finding.symbol) for finding in result.findings}
    if observed != expected or result.verdict != "API_BREAK":
        problems.append(f"{result.verdict} with findings {sorted(observed)}")
    record(
        toolchain,
        f"{feature}_macro_withdrawn_from_spir64",
        expected={kind for kind, _ in expected},
        kinds=result.kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems
