# SPDX-License-Identifier: Apache-2.0
"""Observe native SysV aggregate return and register-bank transitions."""

from __future__ import annotations

from .c_abi_l2_probe import Probe, frozen_register_client


def mixed_memory_return(changed: bool, control: bool) -> Probe:
    if changed:
        header = (
            "struct __attribute__((packed)) Packet { "
            "unsigned char tag; double value; unsigned char padding[7]; };\n"
        )
    else:
        tag = "(tag)" if control else "tag"
        header = f"struct Packet {{ double value; long {tag}; }};\n"
    header += "struct Packet entry(void);"
    initializer = ".tag = 29, .value = 17.0" if changed else ".tag = 23, .value = 17.0"
    pattern = (
        r"@entry\(ptr [^\n]*sret\(%struct.Packet\)"
        if changed
        else (r"\{ double, i64 \} @entry\(\)")
    )
    return Probe(
        header,
        '_Static_assert(sizeof(struct Packet) == 16, "two eightbytes");\n'
        f"struct Packet entry(void) {{ return (struct Packet){{{initializer}}}; }}",
        client=frozen_register_client(
            ("movq $0, (%rsp)", "movq $0, 8(%rsp)", "movq %rsp, %rdi"),
            (
                "cmpb $29, (%rsp)",
                "je 1f",
                "cmpq $23, %rax",
                "jne 2f",
                "movq %xmm0, %r10",
                "movabsq $0x4031000000000000, %r11",
                "cmpq %r11, %r10",
                "jne 2f",
                "movl $17, %eax",
                "jmp 3f",
                "1: cmpq %rsp, %rax",
                "jne 2f",
                "movl $29, %eax",
                "jmp 3f",
                "2: movl $99, %eax",
                "3:",
            ),
            stack_bytes=24,
        ),
        ir_check=("entry", pattern, True),
        witness_declaration="",
    )


def sse_return_bank(changed: bool, control: bool) -> Probe:
    scalar = "long" if changed else "double"
    second = "(second)" if control else "second"
    pattern = r"\{ double, i64 \}" if changed else r"\{ double, double \}"
    return Probe(
        f"struct Packet {{ double first; {scalar} {second}; }};\n"
        "struct Packet entry(void);",
        '_Static_assert(sizeof(struct Packet) == 16, "fixed extent");\n'
        "struct Packet entry(void) { return (struct Packet){11, 23}; }",
        client=frozen_register_client(
            ("pxor %xmm1, %xmm1",),
            (
                "movq %xmm0, %r10",
                "movabsq $0x4026000000000000, %r11",
                "cmpq %r11, %r10",
                "jne 2f",
                "movq %xmm1, %r10",
                "movabsq $0x4037000000000000, %r11",
                "cmpq %r11, %r10",
                "jne 1f",
                "movl $17, %eax",
                "jmp 3f",
                "1: cmpq $23, %rax",
                "jne 2f",
                "movl $29, %eax",
                "jmp 3f",
                "2: movl $99, %eax",
                "3:",
            ),
        ),
        ir_check=("entry", pattern + r" @entry\(\)", True),
        witness_declaration="",
    )


def sse_argument_bank(changed: bool, control: bool) -> Probe:
    scalar = "long" if changed else "double"
    prefix = ", ".join(f"double a{index}" for index in range(8))
    decl = f"int entry({prefix}, struct Packet value, long sentinel)"
    second = "(second)" if control else "second"
    pattern = (
        r", i64 [^,]+, i64 [^,]+, i64 [^,)]+\)"
        if changed
        else (r"ptr [^,]*byval\(%struct.Packet\)[^,]*, i64 [^,)]+\)")
    )
    return Probe(
        f"struct Packet {{ {scalar} first; long {second}; }};\n{decl};",
        '_Static_assert(sizeof(struct Packet) == 16, "fixed extent");\n'
        f"{decl} {{\n"
        "    if (a7 != 1.0 || value.second != 23) return 99;\n"
        "    if (sentinel == 11 && value.first == 17) return 17;\n"
        "    if (sentinel == 29 && value.first == 11) return 29;\n"
        "    return 98;\n"
        "}",
        client=frozen_register_client(
            (
                "movabsq $0x4031000000000000, %r10",
                "movq %r10, (%rsp)",
                "movq $23, 8(%rsp)",
                "movabsq $0x3ff0000000000000, %r10",
                "movq %r10, %xmm7",
                "movq $11, %rdi",
                "movq $23, %rsi",
                "movq $29, %rdx",
            ),
            (),
            stack_bytes=24,
        ),
        ir_check=("entry", r"^define [^\n]*@entry\([^\n]*" + pattern, True),
        witness_declaration="",
    )
