# SPDX-License-Identifier: Apache-2.0
"""Check nested Itanium call traits against SysV locations and C++ lifetimes."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT
from abiforge.model.sysv_cxx_invisible_call import Fixture, certified_fixtures
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _double, _entry
from abiforge.run.sysv_aggregate_return import _GNU_STACK
from abiforge.run.sysv_call_allocation import _coordinates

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


def _case(f: Fixture, i: int) -> tuple[str, str, str]:
    copy, destructor = str(f.copy).lower(), str(f.destructor).lower()
    payload, returned = f"Input<{copy}>", f"Output<{destructor}>"
    call_name = f"observe_{i}"
    params = ", ".join(
        [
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
            *(f"{n}UL" for n in gps),
            *(f"{n}.5" for n in fps),
            "argument",
            "31UL",
            "41.5",
            "padding",
        ]
    )
    markers: list[tuple[str, ...]] = []
    if f.destructor:
        markers.append(("result_address",))
    if f.receiver:
        markers.append(("(uintptr_t)&owner",))
    markers.extend((str(n),) for n in gps)
    markers.extend((f"{_double(n + 0.5)}UL",) for n in fps)
    markers.extend(
        (
            ("copied_leaf",) if f.copy else ("13", f"{_double(17.5)}UL"),
            ("31",),
            (f"{_double(41.5)}UL",),
        )
    )
    locations, _ = f.trace()
    checks = [
        f"saved[{_coordinates(slot)}] == {marker}"
        for slots, group in zip(locations, markers, strict=True)
        for slot, marker in zip(slots, group, strict=True)
    ]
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


def replay(root: Path, compiler: str, *, compact: bool = False) -> dict[str, object]:
    fixtures = certified_fixtures(compact=compact)
    root.mkdir()
    words = max(f.trace()[1].stack for f in fixtures)
    declarations, functions, aliases = zip(
        *(_case(f, i) for i, f in enumerate(fixtures)), strict=True
    )
    source = root / "client.cpp"
    source.write_text(
        "\n".join(
            (
                _TYPES,
                f'extern "C" {{ unsigned long saved[{GP_LIMIT + SSE_LIMIT + words}]; }}',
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
        [compiler, "-std=c++17", "-O1", source, assembly, "-o", executable],
        check=True,
        timeout=180,
    )
    subprocess.run([executable], check=True, timeout=20)
    return {"compiler": compiler, "compiled": len(fixtures), "checks": len(fixtures)}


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
        _build(
            provider,
            Source(
                header,
                '#include "api.h"\n'
                "static_assert(sizeof(Input) == 16 && alignof(Input) == 8);\n"
                f"int receive(Input value) {{ {storage} result = (int)value.weight; return result; }}\n",
                is_cxx=True,
            ),
            compiler=compiler,
        )
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("invisible argument control did not change provider bytes")
    (old / "client.cpp").write_text(
        '#include "api.h"\n#include <stdint.h>\n'
        "int main(void) { Input guard{Leaf{17}, 23.5}; "
        "return receive(Input{Leaf{(uintptr_t)&guard}, 11.5}); }\n",
        encoding="utf-8",
    )
    executable = (old / "client").resolve()
    subprocess.run(
        [
            compiler,
            "-std=c++17",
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
    broken = _scan(old, replacement, frontend, PROFILES["L2"], True)
    neutral = _scan(old, control, frontend, PROFILES["L2"], True)
    trait = any(
        f.kind == "VALUE_ABI_TRAIT_CHANGED"
        and f.symbol == "receive"
        and (f.old_value, f.new_value) == ("p0:trivial", "p0:nontrivial")
        for f in broken.findings
    )
    if broken.verdict != "BREAKING" or l0.findings or l0 != l0_control or not trait:
        raise ValueError(
            f"unexpected invisible-reference evidence: {l0}, {l0_control}, {broken}"
        )
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected invisible-reference control evidence: {neutral}")
    return {
        "L0": l0.verdict,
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
    args = parser.parse_args()
    print(
        json.dumps(
            replay(args.directory, args.compiler, compact=args.compact), indent=2
        )
    )


if __name__ == "__main__":
    main()
