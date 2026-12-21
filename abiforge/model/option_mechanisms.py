# SPDX-License-Identifier: Apache-2.0
"""Route compiler help spellings to review queues, separately from measurements.

One primary route per literal spelling. A route describes a possible mechanism
to investigate, not a guarantee that the target supports a value, that a switch
is ABI-neutral or that the checker can observe it. Never run flags from help.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

# Match option names exactly, including the head of a valued spelling. In
# particular Clang's PowerPC-only -mabi=quadword-atomics is not a SysV/MS probe.
_MECHANISMS = {
    "record-layout": (
        "-fpack-struct",
        "-mms-bitfields",
        "-malign-double",
        "-malign-data",
        "-frandomize-layout-seed",
        "-frandomize-layout-seed-file",
        "-fstrict-flex-arrays",
        "-fapple-pragma-pack",
        "-fxl-pragma-pack",
    ),
    "scalar-representation": (
        "-fshort-enums",
        "-fshort-wchar",
        "-fsigned-char",
        "-funsigned-char",
        "-fsigned-bitfields",
        "-funsigned-bitfields",
        "-fchar8_t",
        "-mlong-double-64",
        "-mlong-double-80",
        "-mlong-double-128",
        "-m96bit-long-double",
        "-m128bit-long-double",
    ),
    "argument-transport": (
        "-mabi",
        "-mregparm",
        "-mrtd",
        "-msseregparm",
        "-fpcc-struct-return",
        "-freg-struct-return",
        "-maccumulate-outgoing-args",
        "-mincoming-stack-boundary",
        "-mpreferred-stack-boundary",
        "-mstackrealign",
        "-fdefault-calling-conv",
        "-mstack-alignment",
        "-mfloat-abi",
        "-regcall4",
        "-fsplit-stack",
    ),
    "target-and-vector-abi": (
        "-m16",
        "-m32",
        "-m64",
        "-mx32",
        "-march",
        "-mcpu",
        "-mtune",
        "-mavx",
        "-mavx2",
        "-mavx512f",
        "-msse",
        "-msse2",
        "-mfpmath",
        "--target",
        "-target",
    ),
    "cxx-abi": (
        "-fabi-version",
        "-fabi-compat-version",
        "-fclang-abi-compat",
        "-fexperimental-relative-c++-abi-vtables",
        "-frtti",
        "-fexceptions",
        "-frtti-data",
        "-fnew-abi",
        "-fasync-exceptions",
        "-fdwarf-exceptions",
        "-fsjlj-exceptions",
        "-fseh-exceptions",
        "-fignore-exceptions",
        "-faligned-allocation",
        "-fuse-cxa-get-exception-ptr",
        "-fcxx-exceptions",
        "-fuse-cxa-atexit",
        "-fsized-deallocation",
        "-faligned-new",
        "-stdlib",
        "-fc++-abi",
        "-fms-compatibility-version",
    ),
    "exports-and-linkage": (
        "-fvisibility",
        "-fvisibility-ms-compat",
        "-fvisibility-inlines-hidden",
        "-fvisibility-inlines-hidden-static-local-var",
        "-fcommon",
        "-fvisibility-global-new-delete",
        "-fvisibility-global-new-delete-hidden",
        "-fvirtual-function-elimination",
        "-fimplicit-templates",
        "-fimplicit-inline-templates",
        "-fkeep-inline-functions",
        "-fkeep-static-functions",
        "-fextern-tls-init",
        "-fgnu89-inline",
        "-fuse-linker-plugin",
        "-fsemantic-interposition",
        "-fpic",
        "-fPIC",
        "-fpie",
        "-fPIE",
        "-pie",
        "-fweak",
        "-fgnu-unique",
        "-fwhole-program",
        "-flto",
        "-fuse-ld",
        "-fplt",
        "-rdynamic",
        "-shared",
        "-static",
        "-Xlinker",
        "-Wl,<options>",
        "-Wl,<arg>",
        "-ftls-model",
        "-femulated-tls",
        "-static-libgcc",
        "-static-libstdc++",
        "-nodefaultlibs",
        "-nostdlib",
        "-pthread",
    ),
    "public-declarations": (
        "-D",
        "-U",
        "-D<macro>[=<val>]",
        "-U<macro>",
        "-I",
        "-include",
        "-imacros",
        "-isystem",
        "-stdlib++-isystem",
        "-fdeclspec",
        "-fdefine-target-os-macros",
        "-fgnuc-version",
        "-fmsc-version",
        "-iquote",
        "-nostdinc",
        "-nostdinc++",
        "--sysroot",
        "--define-macro",
        "--undefine-macro",
        "-std",
        "-ansi",
        "-x",
        "-Xpreprocessor",
        "-fms-extensions",
        "-fms-compatibility",
    ),
}
_NAMES = {name: key for key, names in _MECHANISMS.items() for name in names}


def route(spelling: str, groups: list[str]) -> tuple[str, str]:
    """Preserve the raw spelling in the caller, normalize only for routing."""
    name = spelling if spelling in _NAMES else spelling.partition("=")[0]
    if name.startswith(("-fno-", "-mno-")):
        name = name[:2] + name[5:]
    if spelling == "-mabi=quadword-atomics":
        return "target-options", "family"
    if name in _NAMES:
        return _NAMES[name], "candidate"
    # Coarse families are triage only. Driver pass-throughs must not be
    # attributed to the warning family just because they start with -W.
    if spelling.startswith(("-Wa,", "-Wl,", "-Wp,", "-X")):
        return "driver-forwarding", "family"
    if (
        spelling.startswith(("-W", "-fdiagnostics-", "-fanalyzer-"))
        or "warnings" in groups
    ):
        return "diagnostics", "family"
    if name.startswith(
        (
            "-fopenmp",
            "-fcuda",
            "-fhip",
            "-fgpu",
            "-foffload",
            "--offload",
            "--gpu",
            "--cuda",
            "--hip",
            "-fsycl",
        )
    ):
        return "offload-and-runtime", "family"
    if name.startswith(
        (
            "-fsanitize",
            "-fprofile",
            "-fstack-",
            "-finstrument",
            "-fcoverage",
            "-fxray",
            "-fcf-protection",
        )
    ):
        return "instrumentation-and-runtime", "family"
    if name.startswith(
        ("-fvisibility-", "-femit-all-decls", "-fuse-ld", "-flto-", "-ftls-")
    ):
        return "exports-and-linkage", "family"
    if name.startswith(
        (
            "-fmodule",
            "-fpch-",
            "-fimplicit-modules",
            "-fprebuilt-module",
            "-fmodules",
            "--include",
            "--imacros",
            "-iprefix",
            "-iwithprefix",
        )
    ):
        return "headers-and-modules", "family"
    if name.startswith(
        (
            "-fopencl",
            "-cl-",
            "-fobjc-",
            "-fhlsl",
            "-fwasm-",
            "-fapple-",
            "-faapcs-",
            "-fptrauth-",
            "-fspv-",
        )
    ):
        return "language-and-target-extensions", "family"
    if name.startswith(
        (
            "--help",
            "--version",
            "-print-",
            "-dump",
            "-save-temps",
            "-ftime-",
            "-M",
            "-fdeps-",
            "--write-dependenc",
            "--dump",
            "--output",
            "--dependenc",
        )
    ):
        return "driver-and-dependencies", "family"
    if spelling.startswith(("-g", "-fdump-", "-fdebug-", "-femit-debug")):
        return "debug-and-dumps", "family"
    if (
        name.startswith(
            (
                "-O",
                "-finline-",
                "-foptimiz",
                "-ftree-",
                "-fipa-",
                "-fsched-",
                "-floop-",
                "-fgcse-",
                "-fira-",
                "--param",
            )
        )
        or "optimizers" in groups
    ):
        return "optimization", "family"
    if (
        name.startswith(("-m", "-ffixed-", "-fcall-saved-", "-fcall-used-"))
        or "target" in groups
    ):
        return "target-options", "family"
    return "unclassified", "unknown"


def classify(options: Mapping[str, list[str]], measured: set[str]) -> dict[str, Any]:
    if not measured <= options.keys():
        raise ValueError("measurements outside this help inventory")
    rows: dict[str, dict[str, Any]] = {}
    for spelling, groups in sorted(options.items()):
        mechanism, basis = route(spelling, groups)
        rows[spelling] = {
            "groups": groups,
            "mechanism": mechanism,
            "basis": basis,
            "value_measured": spelling in measured,
        }
    return {
        "rows": rows,
        "routes": dict(Counter(row["mechanism"] for row in rows.values())),
        "basis": dict(Counter(row["basis"] for row in rows.values())),
        "pending_candidates": [
            key
            for key, row in rows.items()
            if row["basis"] == "candidate" and not row["value_measured"]
        ],
    }
