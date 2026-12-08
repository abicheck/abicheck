# SPDX-License-Identifier: Apache-2.0
"""Keep DPC++ frontend forwarding separate from unscoped compiler options."""

from __future__ import annotations

import re
from dataclasses import dataclass

_OPTION = "-Xsycl-target-frontend"
_TARGET = re.compile(r"[A-Za-z0-9_-]+")
_DEFINE = re.compile(r"-D([A-Za-z_][A-Za-z0-9_]*)(?:=[^\0]*)?", re.DOTALL)
_UNDEFINE = re.compile(r"-U([A-Za-z_][A-Za-z0-9_]*)")
DPCPP_CUDA_TARGET = "nvptx64-nvidia-cuda"
_CUDA_BACKEND = f"-Xsycl-target-backend={DPCPP_CUDA_TARGET}"
_CUDA_ARCH = re.compile(r"sm_[0-9]+[a-z]?")
_CUDA_DEFAULTS = frozenset({"-nocudainc", "-nocudalib"})


def _forwarded_operands(argv: list[str]) -> dict[int, str | None]:
    operands = {}
    i = 0
    while i < len(argv):
        flag = argv[i]
        if flag == _OPTION or flag.startswith(_OPTION + "="):
            operands[i] = argv[i + 1] if i + 1 < len(argv) else None
            i += 1
        i += 1
    return operands


def unscoped_frontend_argv(argv: list[str]) -> list[str]:
    """Remove each frontend forwarding option together with its operand."""
    routed = _forwarded_operands(argv)
    if not routed:
        return argv
    return [
        token for i, token in enumerate(argv) if i not in routed and i - 1 not in routed
    ]


def _macro_name(option: str) -> str | None:
    match = _DEFINE.fullmatch(option) or _UNDEFINE.fullmatch(option)
    return match[1] if match else None


@dataclass(frozen=True)
class FrontendMacroReplay:
    names: frozenset[str] = frozenset()
    argv: tuple[str, ...] = ()
    unsupported: bool = False

    def unscoped_flags(self, flags: list[str]) -> list[str]:
        """Drop old captured survivors for macros rendered in replay order."""
        flags = unscoped_frontend_argv(flags)
        if not self.names:
            return flags
        return [token for token in flags if _macro_name(token) not in self.names]


@dataclass(frozen=True)
class CudaReplay:
    architectures: tuple[str, ...]
    argv: tuple[str, ...]
    unsupported_architecture: bool


def dpcpp_cuda_target_alias(target: str) -> str | None:
    """Map an explicit DPC++ CUDA target spelling to its image identity."""
    arch = target.removeprefix("nvidia_gpu_")
    return f"nvptx64@{arch}" if arch != target and _CUDA_ARCH.fullmatch(arch) else None


def dpcpp_cuda_replay(argv: list[str]) -> CudaReplay:
    """Recover only DPC++'s explicit, CUDA-scoped architecture options."""
    architectures = []
    options: list[str] = []
    unsupported = False
    for index, option in enumerate(argv):
        if not option.startswith("--offload-arch"):
            continue
        name, _, arch = option.partition("=")
        if (
            index
            and argv[index - 1] == _CUDA_BACKEND
            and name == "--offload-arch"
            and _CUDA_ARCH.fullmatch(arch)
        ):
            architectures.append(arch)
            options.extend((_CUDA_BACKEND, option))
        else:
            unsupported = True
    targets = next(
        (
            arg.partition("=")[2]
            for arg in reversed(argv)
            if arg.startswith("-fsycl-targets=")
        ),
        "",
    )
    if architectures or any(
        dpcpp_cuda_target_alias(target) for target in targets.split(",")
    ):
        options.extend(option for option in argv if option in _CUDA_DEFAULTS)
    return CudaReplay(tuple(dict.fromkeys(architectures)), tuple(options), unsupported)


def dpcpp_frontend_macros(argv: list[str]) -> FrontendMacroReplay:
    """Replay joined -D and -U forwarding with the original driver ordering.

    Global operations on a forwarded macro travel in the same stream because
    DPC++ applies both in argv order. Other forwarding remains unsupported.
    """
    routed = _forwarded_operands(argv)
    if not routed:
        return FrontendMacroReplay()
    names = frozenset(
        name for token in routed.values() if token and (name := _macro_name(token))
    )
    replay: list[str] = []
    unsupported = False
    i = 0
    while i < len(argv):
        token = argv[i]
        if i in routed:
            operand = routed[i]
            target = token.removeprefix(_OPTION + "=")
            # Accept only a single macro operation, preventing a forwarding
            # wrapper from admitting unrelated compiler options in a replay.
            if (
                operand
                and _macro_name(operand)
                and not any(c.isspace() for c in operand)
                and (token == _OPTION or _TARGET.fullmatch(target))
            ):
                replay.extend((token, operand))
            else:
                unsupported = True
            i += 2
            continue
        if token in ("-D", "-U") and i + 1 < len(argv) and i + 1 not in routed:
            token += argv[i + 1]
            i += 1
        if _macro_name(token) in names:
            replay.append(token)
        i += 1
    return FrontendMacroReplay(names, tuple(replay), unsupported)
