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


def sse_spill_order(family: str, changed: bool, control: bool) -> Probe:
    """Exhaust the SSE bank with one GPR left and observe both spill orders."""
    hidden = family.endswith("_sret")
    fp_first = family.startswith("sse_spill_fp_first")
    # A hidden result takes rdi. In both profiles r9 is still free when the
    # SSE/INTEGER pair must spill as a whole. A following scalar gets r9.
    prefix = [f"long i{n}" for n in range(4 if hidden else 5)]
    prefix += [f"double d{n}" for n in range(8)]
    prefix += ["struct Pair pair", "long saved"]
    before = ["double x", "long a"]
    after = ["long b", "double y"]
    if not fp_first:
        before.reverse()
        after.reverse()
    params = ", ".join([*prefix, *before, "struct Packet packet", *after])
    result = "struct Result" if hidden else "int"
    decl = f"{result} entry({params})"
    alignment = 64 if changed else 32
    attr = (
        f"_Alignas({alignment})"
        if control
        else f"__attribute__((aligned({alignment})))"
    )
    output = "return (struct Result){{code,0,0}};" if hidden else "return code;"

    # All offsets are relative to the outgoing argument area before call.
    # Give the two candidate Packet slots distinct values. Check the trailing
    # arguments at *both* offsets so a wrong scalar order cannot pass.
    setup = [
        "pushq %r12",
        "movq %rsp, %r12",
        "andq $-64, %rsp",
        "subq $192, %rsp",
        "movabsq $0x3ff0000000000000, %r10",  # 1.0
        "movq %r10, %xmm7",
        "movq $19, %r9",
        "movabsq $0x4000000000000000, %r10",  # 2.0
        "movq %r10, (%rsp)",
        "movq $13, 8(%rsp)",
        "movabsq $0x4008000000000000, %r10",  # 3.0
        f"movq %r10, {16 if fp_first else 24}(%rsp)",
        f"movq $11, {24 if fp_first else 16}(%rsp)",
        "movq $17, 32(%rsp)",
        "movq $29, 64(%rsp)",
        "movabsq $0x4010000000000000, %r10",  # 4.0
    ]
    for offset in (96, 128):
        setup.extend(
            (
                f"movq $23, {offset if fp_first else offset + 8}(%rsp)",
                f"movq %r10, {offset + 8 if fp_first else offset}(%rsp)",
            )
        )
    if hidden:
        setup.append("leaq 160(%rsp), %rdi")
    read_result = ("movl 160(%rsp), %eax",) if hidden else ()
    return Probe(
        "struct Pair { double fp; long tag; };\n"
        f"struct Packet {{ {attr} long words[8]; }};\n"
        "struct Result { long words[3]; };\n"
        f"{decl};",
        '_Static_assert(sizeof(struct Packet) == 64, "fixed packet extent");\n'
        f"{decl} {{\n"
        "    int ok = d7 == 1 && pair.fp == 2 && pair.tag == 13 && saved == 19\n"
        "          && x == 3 && y == 4 && a == 11 && b == 23;\n"
        "    int code = ok ? (int)packet.words[0] : 99;\n"
        f"    {output}\n"
        "}",
        client=frozen_register_client(
            tuple(setup), (*read_result, "movq %r12, %rsp", "popq %r12")
        ),
        ir_check=(
            "entry",
            rf"byval\(%struct.Pair\) align 8[^\n]*byval\(%struct.Packet\) align {alignment}\b",
            True,
        ),
        witness_declaration="",
    )
