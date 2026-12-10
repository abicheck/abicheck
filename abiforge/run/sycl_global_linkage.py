# SPDX-License-Identifier: Apache-2.0
"""Standalone OpenCL SPIR-V fixtures with program-scope imports."""


def module(*, bits: int = 32, untyped: bool = False, kernel: bool = False) -> str:
    pointer = (
        "%pointer = OpTypeUntypedPointerKHR CrossWorkgroup"
        if untyped
        else "%pointer = OpTypePointer CrossWorkgroup %integer"
    )
    variable = (
        "%import = OpUntypedVariableKHR %pointer CrossWorkgroup %integer"
        if untyped
        else "%import = OpVariable %pointer CrossWorkgroup"
    )
    extension = (
        'OpCapability UntypedPointersKHR\nOpExtension "SPV_KHR_untyped_pointers"\n'
        if untyped
        else ""
    )
    entry = 'OpEntryPoint Kernel %kernel "read_table" %import\n' if kernel else ""
    body = (
        "%void = OpTypeVoid\n"
        "%signature = OpTypeFunction %void\n"
        "%kernel = OpFunction %void None %signature\n"
        "%entry = OpLabel\n"
        "%loaded = OpLoad %integer %import\n"
        "OpReturn\n"
        "OpFunctionEnd\n"
        if kernel
        else ""
    )
    return (
        "OpCapability Addresses\nOpCapability Linkage\nOpCapability Kernel\n"
        "OpCapability Int64\n"
        f"{extension}OpMemoryModel Physical64 OpenCL\n"
        f"{entry}"
        'OpDecorate %import LinkageAttributes "runtime_table" Import\n'
        f"%integer = OpTypeInt {bits} 0\n{pointer}\n{variable}\n"
        f"{body}"
    )
