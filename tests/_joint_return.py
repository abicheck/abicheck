# SPDX-License-Identifier: Apache-2.0
"""AMD64 assembly for the joint return-state oracle."""

from pathlib import Path
from subprocess import run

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
            if restore:
                # A separate original word avoids repeating the long XOR
                # immediate and keeps even the largest control within 96 bytes.
                ops.append(f"{store} -16(%rsp)")
            ops.extend(
                [f"{store} -8(%rsp)", f"xorw ${toggle},-8(%rsp)", f"{load} -8(%rsp)"]
            )
            if restore:
                ops.append(f"{load} -16(%rsp)")
    if mask & 1024:
        ops.append("pxor %mm0,%mm0")
        if restore:
            ops.append("emms")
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
            "emms",  # start each observation with an empty x87 stack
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
            # FXSAVE's abridged tag word is byte 4 of its aligned 512-byte area.
            "fxsave64 16(%rsp)",
            "emms",
            "cmpb $255,20(%rsp)",
            "sete %dl",
            "movzbl %dl,%edx",
            "shl $10,%edx",
            "or %edx,%eax",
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


def expected_reports(*, partial: bool = False) -> list[tuple[str, ...]]:
    table = "sysv_joint_partial.tsv" if partial else "sysv_joint_return.tsv"
    path = Path(__file__).resolve().parents[1] / "formal/fixtures" / table
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()]
    assert [int(r[0]) for r in rows] == list(range(2048))
    assert rows[0] == ["0"]
    return [tuple(row[1:]) for row in rows[1:]]


def assembly(name: str, body: str) -> str:
    return f'.text\n.globl {name}\n.type {name},@function\n{name}:\n{body}\n.size {name},.-{name}\n.section .note.GNU-stack,"",@progbits\n'


def outside_loss(mask: int) -> int:
    """Prefer a different family, then use a free GPR if all six occur."""
    gprs = sum(1 << bit for bit in BITS)
    occupied = mask | gprs if mask & gprs else mask
    if occupied == 2047:
        occupied = mask
    return next((1 << i for i in range(11) if not occupied & (1 << i)), 0)


def build_matrix(
    tmp_path: Path, compiler: str
) -> tuple[dict[str, Path], list[str], dict[str, list[int]]]:
    """Build six same-sized providers and the probe body for their 2048 exports."""
    main = [*(f"push %{r}" for r in REGISTERS), "sub $536,%rsp"]
    masks = {
        "old": [0] * 2048,
        "control": [0] * 2048,
        "new": list(range(2048)),
        "partial": list(reversed(range(2048))),
        # A single old loss outside the new set changes only the old
        # operand. The full mask has no spare bit, hence a clean baseline.
        "single": [outside_loss(k) for k in range(2048)],
        "all": [2047] * 2048,
    }
    sources: dict[str, list[str]] = {key: [] for key in masks}
    for mask in range(2048):
        symbol = f"entry_{mask}"
        for name, instructions in (
            ("old", ["ret"]),
            ("control", body(mask, restore=True)),
            ("new", body(mask, restore=False)),
            ("partial", body(2047 ^ mask, restore=False)),
            ("single", body(masks["single"][mask], restore=False)),
            ("all", body(2047, restore=False)),
        ):
            padded = "\n".join([*instructions, f".space 96-(.-{symbol}),0x90"])
            sources[name].append(assembly(symbol, padded))
        main.extend(observe(symbol))
    main.extend(
        [
            "add $536,%rsp",
            *(f"pop %{r}" for r in reversed(REGISTERS)),
            "xor %eax,%eax",
            "ret",
        ]
    )
    libraries = {}
    for name, units in sources.items():
        directory = tmp_path / name
        directory.mkdir()
        unit = directory / "library.S"
        unit.write_text("".join(units), encoding="utf-8")
        library = directory / "libpilot.so"
        run(
            [
                compiler,
                "-shared",
                "-fPIC",
                "-s",
                "-Wl,-soname,libpilot.so",
                str(unit),
                "-o",
                str(library),
            ],
            check=True,
            timeout=30,
        )
        libraries[name] = library
    # With either side fixed, the verdict varies even though this projection
    # of the other side is identical. Include all dynamic symbol operands,
    # names, versions (when present), dependencies and entry addresses.
    assert len({_link_facts(lib) for lib in libraries.values()}) == 1
    return libraries, main, masks


def _link_facts(library: Path) -> tuple[bytes, ...]:
    from elftools.elf.elffile import ELFFile

    with library.open("rb") as stream:
        elf = ELFFile(stream)
        assert elf.get_section_by_name(".dynsym") is not None
        assert elf.get_section_by_name(".dynstr") is not None
        return tuple(
            section.data() if (section := elf.get_section_by_name(name)) else b""
            for name in (
                ".dynsym",
                ".dynstr",
                ".dynamic",
                ".gnu.version",
                ".gnu.version_d",
                ".gnu.version_r",
            )
        )
