# SPDX-License-Identifier: Apache-2.0
"""Preserve ABI switches when projecting compile database entries onto headers."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

# Flags that take a following argument (next token is the value).
_FLAGS_WITH_ARG = frozenset(
    {
        "-I",
        "-isystem",
        "-include",
        "-isysroot",
        "--sysroot",
        "-target",
        "--target",
        "-x",
        "-std",
        "-MF",
        "-MQ",
        "-MT",
        "-o",
        "-mllvm",
        "-Xassembler",
        "-Xlinker",
        "-Xarch_device",
        "-Xcuda-ptxas",
        "-Xcuda-fatbinary",
    }
)


def takes_operand(arg: str) -> bool:
    """A device or tool operand must not become a host ABI option."""
    # Only the host forwarding scope is unconditional for a host header
    # scan. In particular, Linux Clang ignores even -Xarch_x86_64.
    if arg.startswith("-Xarch_") and arg != "-Xarch_host":
        return True
    return arg in _FLAGS_WITH_ARG or arg.partition("=")[0] in {
        "-Xopenmp-target",
        "-Xsycl-target-backend",
        "-Xsycl-target-linker",
        "-Xoffload-linker",
    }


_VISIBILITY_RE = re.compile(r"^-fvisibility=(.+)$")

#: ABI-relevant flags forwarded verbatim from a matched compile-DB entry into
#: the header frontend. Keep these in sync with buildsource.abi_flags.
#: Both enabling and disabling options must survive in command order,
#: otherwise a late cancellation changes the public layout on replay.
_ABI_EXTRA_PREFIXES = (
    "-fabi-version=",
    "-fpack-struct=",
    "-fms-extensions",
    "-fno-exceptions",
    "-fno-rtti",
    "-fexceptions",
    "-frtti",
    "-stdlib=",
    "-m32",
    "-m64",
    "-march=",
    "-mtune=",
    "-mabi=",
    "-mfloat-abi=",
    "-mfpmath=",
    "-fshort-enums",
    "-fno-short-enums",
    "-fshort-wchar",
)

_LAYOUT_FLAGS = frozenset(
    {
        "-fsigned-char",
        "-fno-signed-char",
        "-funsigned-char",
        "-fno-unsigned-char",
        "-mms-bitfields",
        "-mno-ms-bitfields",
        "-fchar8_t",
        "-fno-char8_t",
        "-fexperimental-relative-c++-abi-vtables",
        "-fno-experimental-relative-c++-abi-vtables",
    }
)


_CALL_FLAGS = frozenset(
    {
        "-mrtd",
        "-mno-rtd",
        "-freg-struct-return",
        "-fpcc-struct-return",
        "-malign-double",
        "-mno-align-double",
        "-mlong-double-64",
        "-mlong-double-80",
        "-mlong-double-128",
        "-fdefine-target-os-macros",
        "-fno-define-target-os-macros",
    }
)
_CALL_VALUE = re.compile(
    r"-mregparm=[0-3]|-fclang-abi-compat=(?:latest|[0-9]+(?:\.[0-9]+)?)"
)


# Exact host features only. Enabling an AVX extension can also enable
# its prerequisites, and later switches may undo those prerequisites.
_VECTOR_FLAGS = frozenset(
    "-m" + prefix + feature
    for prefix in ("", "no-")
    for feature in (
        "sse",
        "sse2",
        "sse3",
        "ssse3",
        "sse4",
        "sse4.1",
        "sse4.2",
        "avx",
        "avx2",
        "fma",
        "f16c",
        "avxvnni",
        "avx512f",
        "avx512cd",
        "avx512bw",
        "avx512dq",
        "avx512vl",
        "avx512ifma",
        "avx512vbmi",
        "avx512vbmi2",
        "avx512vnni",
        "avx512bitalg",
        "avx512vpopcntdq",
        "avx512vp2intersect",
        "avx512bf16",
        "avx512fp16",
        "vaes",
        "vpclmulqdq",
    )
)


def _is_call_option(arg: str) -> bool:
    return (
        arg in _CALL_FLAGS
        or arg in _LAYOUT_FLAGS
        or _CALL_VALUE.fullmatch(arg) is not None
    )


def is_abi_extra_flag(arg: str) -> bool:
    """Return True for ABI-relevant flags that should be forwarded as extra_flags."""
    return (
        bool(_VISIBILITY_RE.match(arg))
        or arg.startswith(_ABI_EXTRA_PREFIXES)
        or arg in _VECTOR_FLAGS
        or _is_call_option(arg)
        or arg in {"-fno-short-wchar", "-fpack-struct", "-fno-pack-struct"}
    )


def _is_vector_option(arg: str) -> bool:
    return arg in _VECTOR_FLAGS or arg.startswith("-march=")


def has_vector_selection(options: list[str]) -> bool:
    """Recognize an explicit host ISA choice in the effective header argv."""
    from ..dpcpp_forwarding import unscoped_frontend_argv

    tokens = iter(unscoped_frontend_argv(options))
    for flag in tokens:
        if flag == "--":
            break
        if takes_operand(flag) or flag in {"-D", "-U", "-Xclang"}:
            next(tokens, None)
        elif flag == "-mno-avx" or (
            _is_vector_option(flag)
            and not flag.startswith(("-mno-", "-msse", "-mssse"))
        ):
            return True
    return False


def _conflicts(
    contexts: list[tuple[str | None, list[str]]],
    relevant: Callable[[str], bool],
) -> bool:
    histories = {
        (target, tuple(f for f in flags if f in ("-m32", "-m64") or relevant(f)))
        for target, flags in contexts
    }
    return len(histories) > 1 and any(
        relevant(f) for _, flags in histories for f in flags
    )


def merge_extra_flags(
    contexts: list[tuple[str | None, list[str]]],
) -> tuple[list[str], bool, bool]:
    """Avoid inventing a call convention when no source includes the header.

    Legacy options keep the existing first-seen union. Replay the new
    switches only for a shared ordered history, including repeated settings.
    """
    omitted = _conflicts(contexts, _is_call_option)
    vector_omitted = _conflicts(contexts, _is_vector_option)
    if omitted or vector_omitted:
        logging.getLogger(__name__).warning(
            "Conflicting ABI options in compile database fallback. Withholding affected fallback call evidence. "
            "Select a matching translation unit with build.compile_db_filter in .abicheck.yml."
        )
    seen: set[str] = set()
    merged = []
    for index, (_, flags) in enumerate(contexts):
        for flag in flags:
            if _is_call_option(flag):
                if index == 0 and not omitted:
                    merged.append(flag)
            elif _is_vector_option(flag):
                if index == 0 and not vector_omitted:
                    merged.append(flag)
            elif flag not in seen:
                seen.add(flag)
                merged.append(flag)
    return merged, omitted, vector_omitted
