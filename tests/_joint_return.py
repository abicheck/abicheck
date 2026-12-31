# SPDX-License-Identifier: Apache-2.0
"""AMD64 assembly for the joint return-state oracle."""

from pathlib import Path

REGISTERS = ("rbx", "rbp", "r12", "r13", "r14", "r15")
BITS = (0, 5, 6, 7, 8, 9)


def body(mask: int, *, restore: bool) -> list[str]:
    ops = [f"push %{r}" for r in REGISTERS] if restore else []
    ops.extend(
        f"xor %{r},%{r}" for i, r in zip(BITS, REGISTERS, strict=True) if mask >> i & 1
    )
    if restore:
        ops.extend(f"pop %{r}" for r in reversed(REGISTERS))
    for bit, store, load, toggle in (
        (4, "stmxcsr", "ldmxcsr", 0x2000),
        (8, "fnstcw", "fldcw", 0x400),
    ):
        if mask & bit:
            ops.extend(
                [f"{store} -8(%rsp)", f"xorw ${toggle},-8(%rsp)", f"{load} -8(%rsp)"]
            )
            if restore:
                ops.extend([f"xorw ${toggle},-8(%rsp)", f"{load} -8(%rsp)"])
    if mask & 16:
        ops.append("std")
        if restore:
            ops.append("cld")
    ops.append("ret $8" if mask & 2 and not restore else "ret")
    return ops


def observe(symbol: str) -> list[str]:
    # Eager binding and the known leaf grammar leave r10 untouched. Reserve
    # scratch space even for RET 8. Repair all state before entering libc.
    ops = [f"mov $71,%{r}" for r in REGISTERS]
    ops.extend(
        [
            "stmxcsr (%rsp)",
            "fnstcw 4(%rsp)",
            "mov %rsp,%r10",
            f"call {symbol}@PLT",
            "mov %rsp,%rcx",
            "mov %r10,%rsp",
            "pushfq",
            "pop %rax",
            "cld",
            "shr $6,%eax",
            "and $16,%eax",
            "cmp %rsp,%rcx",
            "setne %dl",
            "movzbl %dl,%edx",
            "lea (%rax,%rdx,2),%eax",
            "stmxcsr 8(%rsp)",
            "fnstcw 12(%rsp)",
            "ldmxcsr (%rsp)",
            "fldcw 4(%rsp)",
            "mov 8(%rsp),%edx",
            "xor (%rsp),%edx",
            "and $0xffc0,%edx",
            "setne %dl",
            "movzbl %dl,%edx",
            "lea (%rax,%rdx,4),%eax",
            "mov 12(%rsp),%dx",
            "cmp 4(%rsp),%dx",
            "setne %dl",
            "movzbl %dl,%edx",
            "lea (%rax,%rdx,8),%eax",
        ]
    )
    for i, r in zip(BITS, REGISTERS, strict=True):
        ops.extend(
            [
                f"cmp $71,%{r}",
                "setne %dl",
                "movzbl %dl,%edx",
                f"shl ${i},%edx",
                "or %edx,%eax",
            ]
        )
    return [
        *ops,
        "mov %eax,%esi",
        "lea fmt(%rip),%rdi",
        "xor %eax,%eax",
        "call printf@PLT",
    ]


def expected_reports() -> list[tuple[str, ...]]:
    path = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_joint_return.tsv"
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()]
    assert [int(r[0]) for r in rows] == list(range(1024))
    assert rows[0] == ["0"]
    return [tuple(row[1:]) for row in rows[1:]]
