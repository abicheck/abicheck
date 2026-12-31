# SPDX-License-Identifier: Apache-2.0
"""Check nested Itanium call traits against SysV locations and C++ lifetimes."""

from __future__ import annotations

import argparse
import json
import subprocess
from itertools import product
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_call_allocation import (
    GP_LIMIT,
    SSE_LIMIT,
    Classified,
    State,
    allocate,
)
from abiforge.model.sysv_cxx_invisible_call import Fixture, certified_fixtures
from abiforge.model.sysv_x87_transport import Shape, place
from abiforge.run.linux_calibration import _scan
from abiforge.run.mixed_transport import _double, _entry
from abiforge.run.sysv_aggregate_return import _GNU_STACK
from abiforge.run.sysv_call_allocation import _coordinates
from abiforge.run.two_build_profiles import classify_profiles

_TYPES = """\
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <new>

static unsigned copies, destructions;
static uintptr_t copied_leaf;
static unsigned long destroyed_value;
extern "C" { uintptr_t result_address; const void *source_leaf; }

template <bool> struct InputLeaf { unsigned long word; };
template <> struct InputLeaf<true> {
    unsigned long word;
    explicit InputLeaf(unsigned long n) : word(n) {}
    InputLeaf(const InputLeaf &old) : word(old.word) {
        ++copies;
        copied_leaf = reinterpret_cast<uintptr_t>(this);
    }
};
template <bool Copy> struct Input { InputLeaf<Copy> leaf; double weight; };

template <bool> struct OutputLeaf { unsigned long word; };
template <> struct OutputLeaf<true> {
    unsigned long word;
    ~OutputLeaf() {
        ++destructions;
        destroyed_value = word;
    }
};
template <bool Destructor> struct Output { OutputLeaf<Destructor> leaf; double weight; };

static_assert(sizeof(Input<false>) == 16 && sizeof(Input<true>) == 16);
static_assert(sizeof(Output<false>) == 16 && sizeof(Output<true>) == 16);
static_assert(alignof(Input<false>) == 8 && alignof(Input<true>) == 8);
static_assert(alignof(Output<false>) == 8 && alignof(Output<true>) == 8);
"""


def _case(f: Fixture, i: int, spill_words: int, extended: bool) -> tuple[str, str, str]:
    copy, destructor = str(f.copy).lower(), str(f.destructor).lower()
    payload, returned = f"Input<{copy}>", f"Output<{destructor}>"
    call_name = f"observe_{i}"
    params = ", ".join(
        [
            *(["struct Earlier"] if spill_words else []),
            *(["long double"] if extended else []),
            *(["unsigned long"] * f.gp),
            *(["double"] * f.sse),
            payload,
            "unsigned long",
            "double",
            "struct Padding",
        ]
    )
    if f.receiver:
        declaration = f'struct Owner{i} {{ unsigned long word; {returned} call({params}) asm("{call_name}"); }};'
        receiver = f"    Owner{i} owner{{61}};\n"
        target = "owner.call"
    else:
        declaration = f'{returned} call_{i}({params}) asm("{call_name}");'
        receiver = ""
        target = f"call_{i}"

    gps = list(range(101, 101 + f.gp))
    fps = list(range(201, 201 + f.sse))
    args = ", ".join(
        [
            *(["Earlier{{301UL, 302UL, 303UL}}"] if spill_words else []),
            *(["1.0L"] if extended else []),
            *(f"{n}UL" for n in gps),
            *(f"{n}.5" for n in fps),
            "argument",
            "31UL",
            "41.5",
            "padding",
        ]
    )
    markers: list[tuple[str | None, ...]] = []
    if f.destructor:
        markers.append(("result_address",))
    if f.receiver:
        markers.append(("(uintptr_t)&owner",))
    if spill_words:
        markers.append(("301", "302", "303", *("0" for _ in range(spill_words - 3))))
    if extended:
        markers.append(("0x8000000000000000UL", None))
    markers.extend((str(n),) for n in gps)
    markers.extend((f"{_double(n + 0.5)}UL",) for n in fps)
    markers.extend(
        (
            ("copied_leaf",) if f.copy else ("13", f"{_double(17.5)}UL"),
            ("31",),
            (f"{_double(41.5)}UL",),
        )
    )
    locations, _ = _trace(f, spill_words, extended)
    checks = [
        f"saved[{_coordinates(slot)}] == {marker}"
        for slots, group in zip(locations, markers, strict=True)
        for slot, marker in zip(slots, group, strict=True)
        if marker is not None
    ]
    if extended:
        _, exponent = locations[len(f.hidden()) + bool(spill_words)]
        checks.append(f"(saved[{_coordinates(exponent)}] & 0xffffUL) == 0x3fffUL")
    checks.extend(
        (
            "word == 71",
            "weight == 39.5",
            f"copies == {int(f.copy)}",
            f"destructions == {int(f.destructor)}",
            f"destroyed_value == {71 if f.destructor else 0}",
        )
    )
    source_address = ""
    if f.copy:
        # The opaque callee can observe the original through this pointer.
        # GCC 13 otherwise reuses its storage for the copy at -O1.
        source_address = "    source_leaf = &argument.leaf;\n"
        checks.append("copied_leaf != (uintptr_t)source_leaf")
    source = (
        f"static void verify_{i}(void) {{\n"
        "    copies = destructions = 0; copied_leaf = destroyed_value = 0;\n"
        f"    {payload} argument{{InputLeaf<{copy}>{{13}}, 17.5}};\n"
        f"{source_address}"
        f"    alignas({returned}) unsigned char output[sizeof({returned})];\n"
        "    result_address = (uintptr_t)output;\n"
        f"{receiver}"
        "    struct Padding padding = {{0}};\n"
        f"    auto *returned = ::new (output) {returned}({target}({args}));\n"
        "    unsigned long word = returned->leaf.word; double weight = returned->weight;\n"
        "    returned->~Output();\n"
        f"    if (!({' && '.join(checks)})) "
        f'{{ fprintf(stderr, "{call_name}: call or lifetime mismatch\\n"); abort(); }}\n'
        "}\n"
    )
    route = "inspect_indirect" if f.destructor else "inspect_direct"
    return declaration, source, f".globl {call_name}\n.set {call_name}, {route}\n"


def _trace(
    f: Fixture, spill_words: int, extended: bool
) -> tuple[tuple[tuple[str, ...], ...], State]:
    earlier = (Classified(None, spill_words),) if spill_words else ()
    prefix, state = allocate((*f.hidden(), *earlier))
    if extended:
        wide, state = place(state, Shape.SCALAR)
        prefix += (wide,)
    tail, after = allocate((*f.prefix(), *f.suffix()), initial=state)
    return prefix + tail, after


def replay(
    root: Path,
    compiler: str,
    *,
    compact: bool = False,
    spill_words: int = 0,
    extended: bool = False,
) -> dict[str, object]:
    if spill_words and spill_words < 3:
        raise ValueError("an ordinary MEMORY argument needs at least three eightbytes")
    fixtures = certified_fixtures(compact=compact)
    root.mkdir()
    words = max(_trace(f, spill_words, extended)[1].stack for f in fixtures)
    declarations, functions, aliases = zip(
        *(_case(f, i, spill_words, extended) for i, f in enumerate(fixtures)),
        strict=True,
    )
    source = root / "client.cpp"
    source.write_text(
        "\n".join(
            (
                _TYPES,
                f'extern "C" {{ unsigned long saved[{GP_LIMIT + SSE_LIMIT + words}]; }}',
                f"struct Earlier {{ unsigned long words[{spill_words}]; }};"
                if spill_words
                else "",
                f"struct Padding {{ unsigned long words[{words}]; }};",
                *declarations,
                *functions,
                "int main(void) {",
                *(f"verify_{i}();" for i in range(len(fixtures))),
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    assembly = root / "observe.S"
    assembly.write_text(
        _entry(
            words,
            name="inspect_direct",
            result=(
                "movq $71, %rax",
                f"movabsq ${_double(39.5)}, %rdx",
                "movq %rdx, %xmm0",
            ),
        )
        + _entry(
            words,
            name="inspect_indirect",
            result=(
                "cmpq result_address(%rip), %rdi",
                "jne invalid_result",
                "movq $71, (%rdi)",
                f"movabsq ${_double(39.5)}, %rax",
                "movq %rax, 8(%rdi)",
                "movq %rdi, %rax",
            ),
        )
        + "invalid_result:\nud2\n"
        + "".join(aliases)
        + _GNU_STACK,
        encoding="utf-8",
    )
    executable = root / "observe"
    subprocess.run(
        [compiler, "-std=c++20", "-O1", source, assembly, "-o", executable],
        check=True,
        timeout=180,
    )
    subprocess.run([executable], check=True, timeout=20)
    return {
        "compiler": compiler,
        "compiled": len(fixtures),
        "checks": len(fixtures),
        "earlier_stack_eightbytes": spill_words,
        "x87_prefix": extended,
    }


def paired_profiles(root: Path, frontend: str) -> dict[str, object]:
    """Classify exact diagnostic minima separately for each producer route."""
    axes = ("old.DWARF", "old.headers", "new.DWARF", "new.headers")
    builds = {}
    for name in ("released", "replacement", "control"):
        directory = root / name
        for debug, header in product((False, True), repeat=2):
            builds[name, debug, header] = snapshot(
                directory / ("debug.so" if debug else "libpilot.so"),
                [directory / "api.h"] if header else [],
                version=name,
                is_cxx=True,
                compiler="g++",
                backend=frontend,
                gcc_options=None,
                public_dump=True,
            )

    def reports(name):
        rows = []
        for flags in product((False, True), repeat=4):
            result = CHECKER.judge(
                builds["released", *flags[:2]], builds[name, *flags[2:]]
            )
            rows.append(
                {
                    "flags": flags,
                    "status": "compared",
                    "verdict": result.verdict,
                    "findings": [
                        {
                            "kind": f.kind,
                            "symbol": f.symbol,
                            "old_value": f.old_value,
                            "new_value": f.new_value,
                            "description": f.text,
                            "field_name": f.field_name,
                        }
                        for f in result.findings
                    ],
                }
            )
        return rows

    controls, breaks = reports("control"), reports("replacement")
    kind = "VALUE_ABI_TRAIT_CHANGED"

    def slot(row):
        return [
            f for f in row["findings"] if f["kind"] == kind and f["symbol"] == "receive"
        ]

    # Check the complete table, including unsupported and asymmetric cells.
    for before, after in zip(controls, breaks, strict=True):
        if slot(before) or before["verdict"] not in {
            "NO_CHANGE",
            "COMPATIBLE",
            "COMPATIBLE_WITH_RISK",
        }:
            raise ValueError(f"Unexpected control: {before}")
        if (after["verdict"] == "BREAKING") != bool(slot(after)):
            raise ValueError(f"Trait finding and verdict disagree: {after}")
    return {
        "prefixes": [
            [
                f
                for f in row["findings"]
                if f["kind"] == kind and f["symbol"].startswith("prefix_")
            ]
            for row in breaks
        ],
        "observations": [slot(row) for row in breaks],
        "profiles": {
            axis: classify_profiles(
                axes,
                controls,
                breaks,
                frozenset((f"old.{axis}", f"new.{axis}")),
                "VALUE_ABI_TRAIT_CHANGED",
                "BREAKING",
                symbol="receive",
            )
            for axis in ("DWARF", "headers")
        },
    }


def _prefixed(storage: str) -> tuple[str, str, str]:
    """A long double follows the scalar pressure, before the changed argument."""
    declarations, definitions, checks = [], [], []
    for g, f in product((*range(7), 9, 10), range(9)):
        name = f"prefix_{g}_{f}"
        types = (
            ["long"] * g
            + ["double"] * f
            + ["long double", "Input value", "unsigned long", "double"]
        )
        signature = f"int {name}({', '.join(types)})"
        declarations.append(f'extern "C" {signature};\n')
        definitions.append(
            f"{signature} {{ {storage} result = (int)value.weight; return result; }}\n"
        )
        # With exhausted SSE registers the old mixed record spills as a
        # whole. Its trailing integer then occupies the new invisible pointer
        # register. Both possible pointer locations must hold a live object.
        args = (
            ["3"] * g + ["4.5"] * f + ["7.5L", "Input{Leaf{addr}, 11.5}", "addr", "8.5"]
        )
        checks.append(f"if ({name}({', '.join(args)}) != expected) return 99;\n")
    return "".join(declarations), "".join(definitions), "".join(checks)


def compare_nested(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    """Freeze the released direct caller, then make a contained copy nontrivial."""
    root.mkdir()
    old, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (old, replacement, control):
        copy = (
            "Leaf(const Leaf &other) : word(other.word) {}"
            if provider == replacement
            else ""
        )
        header = (
            "struct Leaf { unsigned long word; explicit Leaf(unsigned long n) : word(n) {} "
            f"{copy} }};\nstruct Input {{ Leaf leaf; double weight; }};\n"
            'extern "C" int receive(Input value);\n'
        )
        storage = "volatile int" if provider == control else "int"
        declarations, definitions, checks = _prefixed(storage)
        header += declarations
        provider.mkdir()
        (provider / "api.h").write_text(header, encoding="utf-8")
        (provider / "pilot.cpp").write_text(
            '#include "api.h"\n'
            "static_assert(sizeof(Input) == 16 && alignof(Input) == 8);\n"
            f"int receive(Input value) {{ {storage} result = (int)value.weight; return result; }}\n"
            + definitions,
            encoding="utf-8",
        )
        subprocess.run(
            [
                compiler,
                "-std=c++20",
                "-O2",
                "-g",
                "-shared",
                "-fPIC",
                "pilot.cpp",
                "-o",
                "debug.so",
            ],
            cwd=provider,
            check=True,
            timeout=30,
        )
        subprocess.run(
            ["strip", "--strip-all", "-o", "libpilot.so", "debug.so"],
            cwd=provider,
            check=True,
            timeout=30,
        )
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("invisible argument control did not change provider bytes")
    (old / "client.cpp").write_text(
        '#include "api.h"\n#include <stdint.h>\n'
        "int main(void) { Input guard{Leaf{17}, 23.5}; "
        "auto addr = (uintptr_t)&guard; int expected = receive(Input{Leaf{addr}, 11.5});\n"
        + checks
        + "return expected; }\n",
        encoding="utf-8",
    )
    executable = (old / "client").resolve()
    subprocess.run(
        [
            compiler,
            "-std=c++20",
            "-O1",
            "client.cpp",
            "./libpilot.so",
            "-o",
            executable,
        ],
        cwd=old,
        check=True,
        timeout=30,
    )
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (old, replacement, control)
    ]
    if exits != [11, 23, 11]:
        raise ValueError(f"unexpected frozen nested ABI client outcomes: {exits}")
    l0 = _scan(old, replacement, frontend, PROFILES["L0"], True)
    l0_control = _scan(old, control, frontend, PROFILES["L0"], True)

    def binary_snapshot(side: Path, *, debug: bool):
        return snapshot(
            side / ("debug.so" if debug else "libpilot.so"),
            (),
            version=side.name,
            is_cxx=True,
            backend=frontend,
            gcc_options=None,
            public_dump=True,
        )

    debug_old, debug_new, debug_control = (
        binary_snapshot(side, debug=True) for side in (old, replacement, control)
    )
    l1 = CHECKER.judge(debug_old, debug_new)
    l1_control = CHECKER.judge(debug_old, debug_control)
    one_sided = (
        CHECKER.judge(debug_old, binary_snapshot(replacement, debug=False)),
        CHECKER.judge(binary_snapshot(old, debug=False), debug_new),
    )
    broken = _scan(old, replacement, frontend, PROFILES["L2"], True)
    neutral = _scan(old, control, frontend, PROFILES["L2"], True)

    def trait(judgement: Judgement) -> tuple[tuple[str | None, str | None, str], ...]:
        return tuple(
            (f.old_value, f.new_value, f.text)
            for f in judgement.findings
            if f.kind == "VALUE_ABI_TRAIT_CHANGED" and f.symbol == "receive"
        )

    reference = trait(broken)
    dwarf_trait = trait(l1)
    if (
        broken.verdict != "BREAKING"
        or l0.findings
        or l0 != l0_control
        or len(reference) != 1
        or reference[0][:2] != ("p0:trivial", "p0:nontrivial")
    ):
        raise ValueError(
            f"unexpected invisible-reference evidence: {l0}, {l0_control}, {broken}"
        )
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected invisible-reference control evidence: {neutral}")
    if (
        l1.verdict != "BREAKING"
        or l1_control.verdict != "NO_CHANGE"
        or len(dwarf_trait) != 1
        or dwarf_trait[0][:2] != reference[0][:2]
        or not dwarf_trait[0][2]
        or any(trait(judgement) for judgement in one_sided)
    ):
        raise ValueError(
            f"unexpected invisible-reference DWARF evidence: {dwarf_trait}, {reference}, {one_sided}"
        )
    return {
        "minimal_profiles": paired_profiles(root, frontend),
        "L0": l0.verdict,
        "L1": l1.verdict,
        "L1_control": l1_control.verdict,
        "L1_one_sided": [judgement.verdict for judgement in one_sided],
        "L1_trait_diagnostic": dwarf_trait[0][2],
        "L2_trait_diagnostic": reference[0][2],
        "L2": broken.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(broken.kinds),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument(
        "--compact", action="store_true", help="replay the certified representatives"
    )
    parser.add_argument(
        "--spill-words",
        type=int,
        default=0,
        help="preceding MEMORY argument size in eightbytes",
    )
    parser.add_argument(
        "--x87-prefix",
        action="store_true",
        help="insert a long double after the MEMORY argument",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            replay(
                args.directory,
                args.compiler,
                compact=args.compact,
                spill_words=args.spill_words,
                extended=args.x87_prefix,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
