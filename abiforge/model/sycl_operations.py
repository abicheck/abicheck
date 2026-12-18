# SPDX-License-Identifier: Apache-2.0
"""Selected SYCL consumer operations on Linux x86-64 ELF.

The campaigns own the edits, toolchain selection and results. These references
describe what a witness can establish. Inventorying a runner earns no execution
credit, even on hosts where the corresponding compiler is installed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from abiforge.model.compatibility_basis import Obligation


@dataclass(frozen=True, slots=True)
class Witness:
    obligation: Obligation
    profile: str
    campaign: str
    unknown: str
    edits: tuple[str, ...] = ()


HOST_FIXTURE = "host C compiler, synthetic ELF"

WITNESSES = (
    Witness(
        Obligation(
            "host-api",
            "compile-alias",
            "PublicQueue",
            "Compile the original type assertion after respelling or retargeting the alias.",
        ),
        "DPC++ host header",
        "sycl_headers.judge_header",
        "A successful host projection leaves device-only declarations unresolved.",
        ("legacy_queue_alias_respelled", "legacy_queue_alias_retargeted"),
    ),
    Witness(
        Obligation(
            "device-api",
            "instantiate-group-call",
            "fold_group",
            "Reject the old device call while the host declaration view stays unchanged.",
        ),
        "DPC++ device header",
        "sycl_headers.judge_header",
        "Missing device projection cannot establish source compatibility.",
        ("device_only_group_algorithm_withdrawn",),
    ),
    Witness(
        Obligation(
            "image",
            "enumerate-kernels",
            "indexed SPIR-V entries",
            "Compare supplied entry names in plain, compressed and truncated payloads.",
        ),
        HOST_FIXTURE,
        "sycl_images.main",
        "Truncation leaves entry coverage unknown. No launch is attempted.",
        ("raw-removed", "raw-unchanged", "zstd-removed", "zstd-incomplete"),
    ),
    Witness(
        Obligation(
            "kernel-abi",
            "inspect-registered-argument",
            "registered_kernel",
            "Compare registered SPIR-V scalar parameters at 32 and 64 bits.",
        ),
        HOST_FIXTURE,
        "sycl_images.main",
        "Image metadata alone leaves actual launch and host marshalling open.",
        ("registered-v2-argument-changed",),
    ),
    Witness(
        Obligation(
            "kernel-abi",
            "pass-capture",
            "sy_reduce",
            "Launch with frozen scalar and aggregate arguments and a stable input-layout control.",
        ),
        "DPC++ OpenCL CPU",
        "sycl_dpcpp.judge",
        "An unavailable CPU device leaves argument acceptance unmeasured.",
        (
            "kernel_scalar_width_changed",
            "kernel_byval_layout_changed",
            "kernel_body_changed_argument_abi_stable",
        ),
    ),
    Witness(
        Obligation(
            "kernel-abi",
            "inspect-parameters",
            "NativeStore",
            "Compare parameter widths and offsets per architecture using cuobjdump.",
        ),
        "DPC++ CUDA CUBIN",
        "sycl_cuda.judge",
        "Offline inspection leaves CUDA execution unmeasured.",
    ),
    Witness(
        Obligation(
            "launch",
            "submit-work-group",
            "sy_reduce",
            "Check refusal of the old group size after the required size changes.",
        ),
        "DPC++ OpenCL CPU",
        "sycl_dpcpp.judge",
        "Acceptance on another target or backend remains unresolved.",
        ("jit_work_group_size_changed",),
    ),
    Witness(
        Obligation(
            "device-abi",
            "call-device-function",
            "separately linked OpenCL C functions",
            "Run the frozen caller with a replacement SPIR-V provider.",
        ),
        "DPC++ OpenCL CPU",
        "sycl_device_functions.judge",
        "Missing SPIR-V assembler leaves recursive caller cases open.",
    ),
    Witness(
        Obligation(
            "runtime",
            "resolve-adapter",
            "PI and UR exports",
            "Vary generated entries, including unchanged and unreadable libraries.",
        ),
        HOST_FIXTURE,
        "sycl_plugins.main",
        "An unreadable adapter cannot establish absence. Driver loading is untested.",
        (
            "pi-base-absent",
            "ur-extended-base",
            "ur-global-extended-extended",
            "unreadable",
        ),
    ),
    Witness(
        Obligation(
            "runtime",
            "replace-runtime",
            "C bridge to SYCL providers",
            "Check the same frozen C client's result with both implementations.",
        ),
        "DPC++ to AdaptiveCpp",
        "sycl_plugins.compare_runtime_switch",
        "This C boundary leaves direct exchange of C++ runtime objects unresolved.",
    ),
)


def inventory() -> dict[str, object]:
    """Return the scoped denominator without probing host capabilities."""
    return {
        "scope": "Linux x86-64 ELF, selected SYCL operations",
        "operations": [
            {
                **asdict(w.obligation),
                "profile": w.profile,
                "campaign": f"abiforge.run.{w.campaign}",
                "edits": list(w.edits),
                "host_only_control": w.profile == HOST_FIXTURE,
                "unknown": w.unknown,
            }
            for w in WITNESSES
        ],
    }
