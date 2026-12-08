# SPDX-License-Identifier: Apache-2.0
"""SPIR-V fixtures retaining a recursive pointer in a device signature."""

from __future__ import annotations

from abiforge.run.sycl_mixed_opencl import _KERNEL

_MODULE = """OpCapability Addresses
OpCapability Linkage
OpCapability Kernel
OpCapability Int64
OpMemoryModel Physical64 OpenCL
"""

# The LLVM translator usually erases the member's pointee to i8. The assembler
# fixture keeps the forward pointer so the runtime sees the recursive type.
_RECORD = """%uint = OpTypeInt 32 0
%ulong = OpTypeInt 64 0
%zero = OpConstant %ulong 0
%first = OpConstant %uint 0
%next = OpConstant %uint 1
{field_declaration}
OpTypeForwardPointer %node_pointer Function
%node = OpTypeStruct {field} %node_pointer
%node_pointer = OpTypePointer Function %node
%link_pointer = OpTypePointer Function %node_pointer
%value_pointer = OpTypePointer Function {field}
%prototype = OpTypeFunction %uint %node_pointer
"""

CALLER = (
    _MODULE
    + f'OpEntryPoint Kernel %kernel "{_KERNEL}"\n'
    + 'OpDecorate %twice LinkageAttributes "twice" Import\n'
    + _RECORD.format(field="%uint", field_declaration="")
    + """%void = OpTypeVoid
%output_pointer = OpTypePointer CrossWorkgroup %uint
%kernel_prototype = OpTypeFunction %void %output_pointer %uint
%twice = OpFunction %uint None %prototype
%import_arg = OpFunctionParameter %node_pointer
OpFunctionEnd
%kernel = OpFunction %void None %kernel_prototype
%out = OpFunctionParameter %output_pointer
%seed = OpFunctionParameter %uint
%entry = OpLabel
%head = OpVariable %node_pointer Function
%tail = OpVariable %node_pointer Function
%head_value = OpInBoundsPtrAccessChain %value_pointer %head %zero %first
%tail_value = OpInBoundsPtrAccessChain %value_pointer %tail %zero %first
%head_link = OpInBoundsPtrAccessChain %link_pointer %head %zero %next
OpStore %head_value %seed
OpStore %tail_value %seed
OpStore %head_link %tail
%result = OpFunctionCall %uint %twice %head
OpStore %out %result
OpReturn
OpFunctionEnd
"""
)


def provider(*, floating: bool = False, reverse: bool = False) -> str:
    field = "%float" if floating else "%uint"
    declaration = "%float = OpTypeFloat 32" if floating else ""
    result = (
        "%sum = OpFAdd %float %head_value %tail_value\n"
        "%result = OpConvertFToU %uint %sum"
        if floating
        else "%result = OpIAdd %uint "
        + ("%tail_value %head_value" if reverse else "%head_value %tail_value")
    )
    return (
        _MODULE
        + 'OpDecorate %twice LinkageAttributes "twice" Export\n'
        + _RECORD.format(field=field, field_declaration=declaration)
        + f"""%twice = OpFunction %uint None %prototype
%head = OpFunctionParameter %node_pointer
%entry = OpLabel
%head_address = OpInBoundsPtrAccessChain %value_pointer %head %zero %first
%next_address = OpInBoundsPtrAccessChain %link_pointer %head %zero %next
%tail = OpLoad %node_pointer %next_address
%tail_address = OpInBoundsPtrAccessChain %value_pointer %tail %zero %first
%head_value = OpLoad {field} %head_address
%tail_value = OpLoad {field} %tail_address
{result}
OpReturnValue %result
OpFunctionEnd
"""
    )
