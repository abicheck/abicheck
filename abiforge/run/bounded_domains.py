# SPDX-License-Identifier: Apache-2.0
"""Hold every case of the bounded domains to compilers, Lean and abicheck.

``python -m abiforge.run.bounded_domains OUT`` enumerates the domains of
``model.bounded_domains`` in full on SysV x86-64:

- ``records``: a compiled program prints size, alignment, offsets and array
  stride of each record. The model and the Lean export must state the same.
- ``calls``: a machine caller fills every argument register and stack word
  with its own marker, and each compiled callee reports what it received.
- ``record_pairs`` and ``call_pairs``: every ordered pair, judged by the claim
  verifier's own rules against the measured values. True claims must be
  confirmed, and the same claims about the reversed pair refuted.
- ``compiled_pairs``: a library pair holding every ordered pair of small
  records, compared by abicheck through its public route.

A count that differs from ``CARDINALITY`` fails the run.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from abiforge.model.bounded_domains import (
    CARDINALITY,
    Record,
    calls,
    locations,
    records,
    spelled,
)
from abiforge.model.claim_fixtures import Pair, Side
from abiforge.model.claim_rules import call_preserved
from abiforge.model.claim_verifier import verify
from abiforge.model.claims import Claim, Evidence, Profile
from abiforge.run.claim_campaign import DRIVERS, build, judge

FIXTURES = Path(__file__).resolve().parents[2] / "formal/fixtures"
_PROFILE = Profile("x86-64", 64)

# Declared here, so a bare compiler without its own headers can build the probes.
_LIBC = """\
int printf(const char *, ...);
int puts(const char *);
void *memcpy(void *, const void *, unsigned long);
"""

# Raw 64-bit markers. Doubles are passed as bit patterns, so neither side
# converts a value. The stack holds four words below the return address.
_CALLER = r"""
__asm__(
    ".text\n.globl enter\nenter:\n"
    "push %rbp\nmov %rsp,%rbp\nsub $32,%rsp\nmov %rdi,%r11\n"
    "movq $21,0(%rsp)\nmovq $22,8(%rsp)\nmovq $23,16(%rsp)\nmovq $24,24(%rsp)\n"
    "mov $11,%eax\nmovq %rax,%xmm0\nmov $12,%eax\nmovq %rax,%xmm1\n"
    "mov $13,%eax\nmovq %rax,%xmm2\nmov $14,%eax\nmovq %rax,%xmm3\n"
    "mov $15,%eax\nmovq %rax,%xmm4\nmov $16,%eax\nmovq %rax,%xmm5\n"
    "mov $17,%eax\nmovq %rax,%xmm6\nmov $18,%eax\nmovq %rax,%xmm7\n"
    "mov $1,%edi\nmov $2,%esi\nmov $3,%edx\nmov $4,%ecx\nmov $5,%r8d\nmov $6,%r9d\n"
    "call *%r11\nleave\nret\n"
);
"""


def _execute(source: str, compiler: str, work: Path) -> list[list[int]]:
    work.mkdir(parents=True)
    (work / "probe.c").write_text(source, encoding="utf-8")
    subprocess.run(
        [compiler, "-std=c11", "-O1", "probe.c", "-o", "probe"],
        cwd=work,
        check=True,
        timeout=120,
    )
    out = subprocess.run(
        [work / "probe"], check=True, capture_output=True, text=True, timeout=30
    ).stdout
    return [[int(v) for v in line.split()] for line in out.splitlines()]


def measure_records(
    domain: Iterable[Record], compiler: str, work: Path
) -> list[tuple[int, int, tuple[int, ...]]]:
    """(size, alignment, offsets) of each record, and its array stride checked."""
    lines = [_LIBC]
    body = []
    for i, record in enumerate(domain):
        name = f"struct R{i}"
        lines.append(record.declaration(f"R{i}"))
        values = [
            f"sizeof({name})",
            f"_Alignof({name})",
            f"sizeof({name}[3])",
            *(f"__builtin_offsetof({name}, m{j})" for j in range(len(record.fields))),
        ]
        body.append(f'printf("{"%lu " * len(values)}\\n", {", ".join(values)});')
    rows = _execute("\n".join([*lines, "int main(void) {", *body, "}"]), compiler, work)
    for size, _, stride, *_ in rows:
        if stride != 3 * size:
            raise ValueError("array stride differs from the record size")
    return [(size, align, tuple(offsets)) for size, align, _, *offsets in rows]


def measure_calls(compiler: str, work: Path) -> list[tuple[int, ...]]:
    lines = [_LIBC]
    lines += ["static long seen[9];", "void enter(void (*callee)(void));", _CALLER]
    table = []
    domain = list(calls())
    for i, words in enumerate(domain):
        params = ", ".join(
            f"{'long' if w.bank == 'INTEGER' else 'double'} a{j}"
            for j, w in enumerate(words)
        )
        copies = " ".join(f"memcpy(seen + {j}, &a{j}, 8);" for j in range(len(words)))
        lines.append(f"static void f{i}({params or 'void'}) {{ {copies} }}")
        table.append(f"{{(void (*)(void))f{i}, {len(words)}}},")
    lines += [
        "static const struct { void (*f)(void); int n; } all[] = {",
        *table,
        "};",
        "int main(void) { for (unsigned i = 0; i < sizeof all / sizeof *all; i++) {",
        "enter(all[i].f); for (int j = 0; j < all[i].n; j++)",
        'printf("%ld ", seen[j]); puts(""); } }',
    ]
    rows = _execute("\n".join(lines), compiler, work)
    return [tuple(row) for row in rows]


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(int(v) for v in text.split())


def lean_records(
    path: Path = FIXTURES / "bounded_records.csv",
) -> dict[Record, tuple[int, int, tuple[int, ...]]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return {
            Record(tuple(r["fields"].split()), r["packed"] == "1"): (
                int(r["size"]),
                int(r["align"]),
                _numbers(r["offsets"]),
            )
            for r in csv.DictReader(stream)
        }


def lean_calls(
    path: Path = FIXTURES / "bounded_calls.csv",
) -> dict[str, tuple[int, ...]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return {
            r["arguments"]: _numbers(r["locations"]) for r in csv.DictReader(stream)
        }


def _count(name: str, actual: int) -> int:
    if actual != CARDINALITY[name]:
        raise ValueError(f"{name}: {actual} cases, expected {CARDINALITY[name]}")
    return actual


def check_records(compilers: Iterable[str], work: Path) -> int:
    domain = list(records())
    count = _count("records", len(set(domain)))
    exported = lean_records()
    if exported.keys() != set(domain):
        raise ValueError("the Lean export enumerates another record domain")
    for compiler in compilers:
        measured = measure_records(domain, compiler, work / f"records-{compiler}")
        for record, observed in zip(domain, measured, strict=True):
            if not record.layout() == observed == exported[record]:
                raise ValueError(
                    f"{compiler}: {record}: compiled {observed}, model "
                    f"{record.layout()}, Lean {exported[record]}"
                )
    return count


def check_calls(compilers: Iterable[str], work: Path) -> int:
    domain = list(calls())
    count = _count("calls", len(set(domain)))
    exported = lean_calls()
    names = [" ".join(w.bank[0] for w in words) for words in domain]
    if exported.keys() != set(names):
        raise ValueError("the Lean export enumerates another call domain")
    for compiler in compilers:
        measured = measure_calls(compiler, work / f"calls-{compiler}")
        for name, words, observed in zip(names, domain, measured, strict=True):
            if not locations(words) == observed == exported[name]:
                raise ValueError(
                    f"{compiler}: ({name}): received {observed}, model "
                    f"{locations(words)}, Lean {exported[name]}"
                )
    return count


def pair_claims(old: Record, new: Record) -> tuple[Claim, ...]:
    """What a correct report says about one pair, from the layouts alone."""
    size, align, offsets = old.layout()
    new_size, new_align, new_offsets = new.layout()
    out = []

    def say(kind: str, a: int | None, b: int | None, member: str = "") -> None:
        out.append(
            Claim(
                kind,
                f"R::{member}" if member else "R",
                old=None if a is None else str(a * 8),
                new=None if b is None else str(b * 8),
                decision="BREAKING",
            )
        )

    if size != new_size:
        say("type_size_changed", size, new_size)
    if align != new_align:
        say("type_alignment_changed", align, new_align)
    for i in range(max(len(offsets), len(new_offsets))):
        if i >= len(offsets):
            say("type_field_added", None, None, f"m{i}")
        elif i >= len(new_offsets):
            say("type_field_removed", None, None, f"m{i}")
        else:
            if offsets[i] != new_offsets[i]:
                say("type_field_offset_changed", offsets[i], new_offsets[i], f"m{i}")
            if old.fields[i] != new.fields[i]:
                say("struct_field_type_changed", None, None, f"m{i}")
    return tuple(out)


def _evidence(old: Record, new: Record) -> tuple[Evidence, Evidence]:
    closed = frozenset({"field.offset", "field.type", "*record.size"})
    return (
        Evidence("old", "model", _PROFILE, old.facts(), closed),
        Evidence("new", "model", _PROFILE, new.facts(), closed),
    )


def check_record_pairs() -> tuple[int, int]:
    """(pairs, directed claims). Every pair of the domain against ``verify``."""
    domain = list(records())
    pairs = claims = 0
    for old in domain:
        for new in domain:
            pairs += 1
            told = pair_claims(old, new)
            claims += len(told)
            result = verify(_evidence(old, new), told)
            if len(told) != result.counts()["independently_checked"] or (
                result.omissions
            ):
                raise ValueError(f"{old} -> {new}: true claims not confirmed")
            directed = [c for c in told if c.old is not None or "_field_" in c.kind]
            directed = [c for c in directed if c.kind != "struct_field_type_changed"]
            back = verify(_evidence(new, old), directed)
            if any(c.status != "contradicted" for c in back.checks):
                raise ValueError(f"{new} -> {old}: a reversed claim was accepted")
            if (old.facts() == new.facts()) != (not told):
                raise ValueError(f"{old} -> {new}: a difference went unnoticed")
    return _count("record_pairs", pairs), claims


def check_call_pairs() -> tuple[int, int, int]:
    """(pairs, preserved, also harmless). ``call_preserved`` never overclaims.

    The last count is the pairs whose old callers do fill every slot the new
    callee reads although the rule declines, for example after dropping an
    integer from a list that keeps only its vectors.
    """
    domain = [(spelled(words), locations(words)) for words in calls()]
    pairs = preserved = declined = 0
    for old, before in domain:
        for new, after in domain:
            pairs += 1
            if len(new) > len(old):
                continue
            if new == old[: len(new)]:
                # The premise of the rule. Its answer and the machine agree.
                if not call_preserved(old, new) or after != before[: len(new)]:
                    raise ValueError(f"{old} -> {new}: slots moved")
                preserved += 1
            elif call_preserved(old, new):
                raise ValueError(f"{old} -> {new}: accepted another list")
            elif after == before[: len(new)]:
                raise ValueError(f"{old} -> {new}: two banks share a slot")
            elif set(after) <= set(before):
                declined += 1
    return _count("call_pairs", pairs), preserved, declined


def pair_library() -> tuple[Pair, dict[str, tuple[Record, Record]]]:
    """One header and library per side holding every ordered pair as a type."""
    domain = list(records(2))
    named = {
        f"P{i}_{j}": (old, new)
        for i, old in enumerate(domain)
        for j, new in enumerate(domain)
    }
    _count("compiled_pairs", len(named))
    sides = []
    for index in (0, 1):
        types = "\n".join(both[index].declaration(name) for name, both in named.items())
        # One function per old record, so no single edit dominates the report.
        uses = [f"int use_{name}(struct {name} *p)" for name in named]
        sides.append(
            Side(
                f"{types}\n" + "\n".join(f"{u};" for u in uses) + "\n",
                "\n".join(f"{u} {{ return p != 0; }}" for u in uses) + "\n",
            )
        )
    return Pair("bounded_records", "record", *sides), named


def check_compiled_pairs(toolchain: str, work: Path) -> dict[str, Any]:
    """abicheck's own report on every pair, answered by independent facts."""
    pair, named = pair_library()
    old, new = (
        build(pair, side, work / name, toolchain)
        for name, side in (("old", pair.old), ("new", pair.new))
    )
    report, result = judge(old, new, work)["full"]
    if not result.agrees:
        bad = [
            c
            for c in result.checks
            if c.status in ("contradicted", "conflicting_evidence")
        ]
        raise ValueError(
            f"{len(bad)} contradicted, {len(result.omissions)} omitted: "
            f"{(bad or result.omissions or result.conflicts)[0]}"
        )
    found = defaultdict(set)
    for check in result.checks:
        if check.status == "independently_checked":
            found[check.entity].add(check.claim.kind)
    silent = {
        n for n, (a, b) in named.items() if a.facts() != b.facts() and not found[n]
    }
    noisy = {n for n, (a, b) in named.items() if a.facts() == b.facts() and found[n]}
    if silent or noisy:
        raise ValueError(
            f"unreported {sorted(silent)[:3]}, invented {sorted(noisy)[:3]}"
        )
    return {
        "pairs": len(named),
        "changed": sum(a.facts() != b.facts() for a, b in named.values()),
        "verdict": report["verdict"],
        "counts": result.counts(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("out", type=Path, help="new directory for probes and receipt")
    parser.add_argument("--toolchain", action="append", choices=sorted(DRIVERS))
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True)
    root = args.out.resolve()
    start = time.monotonic()
    chains = args.toolchain or [t for t in DRIVERS if shutil.which(t)]
    if not chains:
        parser.error("no supported compiler is installed")
    compilers = [DRIVERS[t][0] for t in chains]
    pairs, claims = check_record_pairs()
    call_pairs, preserved, declined = check_call_pairs()
    receipt = {
        "schema": 1,
        "toolchains": chains,
        "records": check_records(compilers, root),
        "calls": check_calls(compilers, root),
        "record_pairs": {"pairs": pairs, "claims": claims},
        "call_pairs": {
            "pairs": call_pairs,
            "preserved": preserved,
            "declined_but_harmless": declined,
        },
        "compiled_pairs": {t: check_compiled_pairs(t, root / t) for t in chains},
        "seconds": round(time.monotonic() - start, 1),
    }
    (root / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
