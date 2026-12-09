# SPDX-License-Identifier: Apache-2.0
"""Standalone OpenCL SPIR-V fixtures with program-scope imports."""


def module(*, bits: int = 32, untyped: bool = False) -> str:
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
    return (
        "OpCapability Addresses\nOpCapability Linkage\nOpCapability Kernel\n"
        "OpCapability Int64\n"
        f"{extension}OpMemoryModel Physical64 OpenCL\n"
        'OpDecorate %import LinkageAttributes "runtime_table" Import\n'
        f"%integer = OpTypeInt {bits} 0\n{pointer}\n{variable}\n"
    )
