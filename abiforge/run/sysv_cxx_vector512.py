# SPDX-License-Identifier: Apache-2.0
"""Replay local AVX-512 changes for one Clang C++ vector wrapper."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abicheck.model.call_interface import CLANG_VECTOR_RETURN_WIDTH_PREFIX
from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_vector512 import (
    ARGUMENT_PREFIXES,
    ARGUMENT_SYMBOLS,
    ATTRS,
    MIXED_PAIRS,
    OPTIONS,
    PAIR_PREFIXES,
    PAIR_SYMBOLS,
    REGISTER_BYTES,
    REPRESENTATIVES,
    SYMBOLS,
    TRANSITIONS,
    UNATTRIBUTED_SYMBOLS,
    Mode,
    Prefix,
    case_name,
    placements,
    representative,
)
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import compile_frozen_client, observe_frozen_client
from abiforge.run.sysv_cxx_vector_prefix import capture_with_options

_HEADER = """\
using Vec = float __attribute__((vector_size(64)));
struct alignas(64) Box { Vec lanes; };
using ShortVec = float __attribute__((vector_size(32)));
struct alignas(32) Small { ShortVec lanes; };
static_assert(sizeof(Small) == 32 && alignof(Small) == 32);
struct Mixed { unsigned long i; double d; };
struct Result { unsigned long value; ~Result() {} };
static_assert(sizeof(Result) == 8 && alignof(Result) == 8);
static_assert(sizeof(Mixed) == 16 && alignof(Mixed) == 8);
static_assert(sizeof(Box) == 64 && alignof(Box) == 64);
extern "C" int status_code();
extern "C" __attribute__((target("TARGET"))) Box produce();
extern "C" int consume_default(Box);
extern "C" Box produce_default();
"""
_PROVIDER = """\
#include "api.h"
extern "C" int status_code() { CONTROL int v = 97; return v; }
extern "C" int consume_default(Box b) {
    return int(b.lanes[0] + b.lanes[4] + b.lanes[8] + b.lanes[15]);
}
extern "C" Box produce_default() {
    return Box{{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16}};
}
extern "C" Box produce() {
    return Box{{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16}};
}
"""
_CLIENT = """\
#include "api.h"
#include <cstdio>
__attribute__((target("TARGET"), noinline)) static void invoke() {
    const Box input{{3, 0, 0, 0, 5, 0, 0, 0, 9, 0, 0, 0, 0, 0, 0, 20}};
    ARGUMENT_CALLS
    PAIR_CALLS
    MIXED_PAIR_CALLS
    const Box got = produce();
    std::printf("%d\\n", int(got.lanes[0] + got.lanes[4] + got.lanes[8] + got.lanes[15]));
}
__attribute__((noinline)) static void invoke_default() {
    const Box input{{3, 0, 0, 0, 5, 0, 0, 0, 9, 0, 0, 0, 0, 0, 0, 20}};
    std::printf("%d\\n", consume_default(input));
    const Box got = produce_default();
    std::printf("%d\\n", int(got.lanes[0] + got.lanes[4] + got.lanes[8] + got.lanes[15]));
}
__attribute__((target("TARGET"), noinline)) static void control() {
    const Box input{{3, 0, 0, 0, 5, 0, 0, 0, 9, 0, 0, 0, 0, 0, 0, 20}};
    const int scalar = consume8(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, input);
    const int mixed = consume_mixed5(1UL, 2UL, 3UL, 4UL, 5UL,
        1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, Mixed{11, 13.0}, input);
    const Result hidden = consume_sret4(1UL, 2UL, 3UL, 4UL,
        1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, Mixed{11, 13.0}, input);
    const Box other{{2, 0, 0, 0, 4, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 8}};
    const int pair = consume_pair8(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, input, other);
    std::printf("%d\\n%d\\n%lu\\n%d\\n", scalar, mixed, hidden.value, pair);
    MIXED_PAIR_CONTROLS
}
int main(int argc, char**) {
    std::printf("%d\\n", status_code());
    control();
    if (argc > 1) {
        invoke();
        invoke_default();
    }
}
"""
_LABELS = {
    "consume": {
        "stack": "stack",
        "xmm": "four 128-bit vector registers",
        "ymm": "pair of 256-bit vector registers",
        "zmm": "512-bit vector register",
        "xmm1+stack": "128-bit vector register and stack",
        "xmm2+stack": "two 128-bit vector registers and stack",
        "xmm3+stack": "three 128-bit vector registers and stack",
        "ymm1+stack": "256-bit vector register and stack",
        "small-xmm": "pair of 128-bit vector registers",
        "small-xmm1+stack": "128-bit vector register and stack",
        "small-ymm": "256-bit vector register",
    },
    "produce": {
        "sret": "hidden result pointer",
        "xmm": "128-bit vector registers",
        "ymm": "256-bit vector registers",
        "zmm": "512-bit vector registers",
    },
}
_CONTROL = (97, 73, 104, 109, 113, 99, 93)
_VALID = (
    *_CONTROL,
    37,
    38,
    40,
    43,
    47,
    52,
    58,
    65,
    110,
    114,
    77,
    87,
    98,
    105,
    63,
    84,
    91,
    57,
    78,
    85,
    31,
    37,
    31,
)


def _argument_source() -> tuple[str, str, str]:
    declarations, implementations, calls = [], [], []
    for (doubles, integers, hidden_result), name in zip(
        ARGUMENT_PREFIXES, ARGUMENT_SYMBOLS, strict=True
    ):
        params = [
            *(f"unsigned long i{i}" for i in range(integers)),
            *(f"double d{i}" for i in range(doubles)),
        ]
        args = [
            *(f"{i + 1}UL" for i in range(integers)),
            *(f"{i + 1}.0" for i in range(doubles)),
        ]
        terms = [
            *(f"double(i{i})" for i in range(integers)),
            *(f"d{i}" for i in range(doubles)),
        ]
        if integers:
            params.append("Mixed mixed")
            args.append("Mixed{11, 13.0}")
            terms.extend(("double(mixed.i)", "mixed.d"))
        params.append("Box b")
        args.append("input")
        value = " + ".join(
            ["b.lanes[0]", "b.lanes[4]", "b.lanes[8]", "b.lanes[15]", *terms]
        )
        result_type = "Result" if hidden_result else "int"
        result = (
            f"Result{{10UL + static_cast<unsigned long>({value})}}"
            if hidden_result
            else f"int({value})"
        )
        declaration = f'extern "C" __attribute__((target("TARGET"))) {result_type} {name}({", ".join(params)});\n'
        if hidden_result:
            # The C linkage supplies the ELF name for an otherwise C++ contract.
            declaration = (
                "#pragma clang diagnostic push\n"
                '#pragma clang diagnostic ignored "-Wreturn-type-c-linkage"\n'
                f"{declaration}"
                "#pragma clang diagnostic pop\n"
            )
        declarations.append(declaration)
        implementations.append(
            f'extern "C" {result_type} {name}({", ".join(params)}) {{ return {result}; }}\n'
        )
        if doubles < 8 and integers + hidden_result != 5:
            call = f"{name}({', '.join(args)})"
            if hidden_result:
                calls.append(f'std::printf("%lu\\n", {call}.value);')
            else:
                calls.append(f'std::printf("%d\\n", {call});')
    return ("".join(declarations), "".join(implementations), "\n    ".join(calls))


_DECLARATIONS, _IMPLEMENTATIONS, _CALLS = _argument_source()


def _pair_source() -> tuple[str, str, str]:
    declarations, implementations, calls = [], [], []
    for prefix, name in zip(PAIR_PREFIXES, PAIR_SYMBOLS, strict=True):
        params = ", ".join([*(f"double d{i}" for i in range(prefix)), "Box a", "Box b"])
        used_lanes = (0, 4, 8, 15)
        value = " + ".join(
            [
                *(f"a.lanes[{i}]" for i in used_lanes),
                *(f"b.lanes[{i}] * 2" for i in used_lanes),
                *(f"d{i}" for i in range(prefix)),
            ]
        )
        declarations.append(
            f'extern "C" __attribute__((target("TARGET"))) int {name}({params});\n'
        )
        implementations.append(
            f'extern "C" int {name}({params}) {{ return int({value}); }}\n'
        )
        if prefix < 8:
            other = "Box{{2, 0, 0, 0, 4, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 8}}"
            args = ", ".join([*(f"{i + 1}.0" for i in range(prefix)), "input", other])
            calls.append(f'std::printf("%d\\n", {name}({args}));')
    return ("".join(declarations), "".join(implementations), "\n    ".join(calls))


_PAIR_DECLARATIONS, _PAIR_IMPLEMENTATIONS, _PAIR_CALLS = _pair_source()


def _mixed_pair_source() -> tuple[str, str, str, str]:
    declarations, implementations = [], []
    calls: list[str] = []
    controls: list[str] = []
    for name, (prefix, widths) in MIXED_PAIRS.items():
        types = ["Small" if width == 32 else "Box" for width in widths]
        params = ", ".join(
            [*(f"double d{i}" for i in range(prefix)), f"{types[0]} a", f"{types[1]} b"]
        )
        lanes = [(0, 7) if width == 32 else (0, 4, 8, 15) for width in widths]
        expr = " + ".join(
            [
                *(f"a.lanes[{i}]" for i in lanes[0]),
                *(f"b.lanes[{i}] * 2" for i in lanes[1]),
                *(f"d{i}" for i in range(prefix)),
            ]
        )
        declarations.append(
            f'extern "C" __attribute__((target("TARGET"))) int {name}({params});\n'
        )
        implementations.append(
            f'extern "C" int {name}({params}) {{ return int({expr}); }}\n'
        )
        first = "Small{{3, 0, 0, 0, 0, 0, 0, 20}}" if widths[0] == 32 else "input"
        other = (
            "Small{{2, 0, 0, 0, 0, 0, 0, 8}}"
            if widths[1] == 32
            else "Box{{2, 0, 0, 0, 4, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 8}}"
        )
        args = ", ".join([*(f"{i + 1}.0" for i in range(prefix)), first, other])
        (controls if prefix == 8 else calls).append(
            f'std::printf("%d\\n", {name}({args}));'
        )
    return (
        "".join(declarations),
        "".join(implementations),
        "\n    ".join(calls),
        "\n    ".join(controls),
    )


_MIXED_DECLARATIONS, _MIXED_IMPLEMENTATIONS, _MIXED_CALLS, _MIXED_CONTROLS = (
    _mixed_pair_source()
)


def _mixed_pair_lowering(
    llvm: str, body: str, prefix: int, widths: tuple[int, int]
) -> str | None:
    args = llvm.split("(", 1)[1].rsplit(", ", 2)[-2:]
    registers = set(re.findall(r"%([xyz]mm\d+)\b", body))
    machine_width = (
        64
        if any(r.startswith("zmm") for r in registers)
        else (32 if any(r.startswith("ymm") for r in registers) else 16)
    )
    framed = re.search(r"movq\s+%rsp, %rbp", body) is not None
    base, frame = (16, "rbp") if framed else (8, "rsp")
    reads = {int(n) for n in re.findall(rf"(?<!\d)(\d+)\(%{frame}\)", body)}
    stack_bytes = 0
    used = prefix
    labels = []
    for width, arg in zip(widths, args, strict=True):
        if f"byval(%struct.{'Small' if width == 32 else 'Box'}) align {width} " in arg:
            stack_bytes = (stack_bytes + width - 1) // width * width
            offsets = (0, 28) if width == 32 else (0, 16, 32, 60)
            if not {base + stack_bytes + off for off in offsets} <= reads:
                return None
            labels.append(f"stack+{stack_bytes}" if stack_bytes else "stack")
            stack_bytes += width
            continue
        if not arg.startswith(f"<{width // 4} x float> "):
            return None
        chunk = min(width, machine_width)
        bank = {16: "xmm", 32: "ymm", 64: "zmm"}[chunk]
        pieces = width // chunk
        resident = min(pieces, 8 - used)
        if not {f"{bank}{i}" for i in range(used, used + resident)} <= registers:
            return None
        if not resident:
            label = f"split-stack+{stack_bytes}" if stack_bytes else "split-stack"
        else:
            label = "small-" + bank if width == 32 else bank
            if resident < pieces:
                label += f"{resident}+stack"
        for i in range(resident, pieces):
            offset = base + stack_bytes
            # Some chunks are consumed through a vector load, others through
            # scalar lane loads. The high lane can be the sole read.
            if not {offset, offset + chunk - 4} & reads:
                return None
            stack_bytes += chunk
        labels.append(label)
        used += resident
    return "/".join(labels)


def _pair_lowering(llvm: str, body: str, prefix: int) -> str | None:
    # Verify the stack locations against callee loads. RBP points one word
    # below the entry stack pointer if an aligned byval area is present.
    params = llvm.split("(", 1)[1].rsplit(", ", 2)[-2:]
    byval = ["byval(%struct.Box) align 64 " in p for p in params]
    direct = [p.startswith("<16 x float> ") for p in params]
    rbp = set(re.findall(r"(?<!\d)(\d+)\(%rbp\)", body))
    rsp = set(re.findall(r"(?<!\d)(\d+)\(%rsp\)", body))
    stack = {"16", "32", "48", "76"}
    stack64 = {"80", "96", "112", "140"}
    if all(byval) and stack | stack64 <= rbp:
        return "stack/stack+64"
    if direct[0] and byval[1] and prefix == 7:
        if "%zmm7" in body and stack <= rbp:
            return "zmm/stack"
        if "%ymm7" in body and stack64 | {"16", "44"} <= rbp:
            return "ymm1+stack/stack+64"
        if "%xmm7" in body and stack64 | {"16", "32", "48"} <= rbp:
            return "xmm1+stack/stack+64"
    if all(direct) and prefix <= 6:
        if all(f"%zmm{i}" in body for i in (prefix, prefix + 1)):
            return "zmm/zmm"
        if prefix <= 4 and all(f"%ymm{i}" in body for i in range(prefix, prefix + 4)):
            return "ymm/ymm"
        if prefix == 6 and all(f"%ymm{i}" in body for i in (6, 7)) and stack <= rbp:
            return "ymm/split-stack"
        if all(f"%xmm{i}" in body for i in range(prefix, 8)):
            if prefix == 0 and not rsp and not rbp:
                return "xmm/xmm"
            if prefix == 4 and {"8", "24", "40", "56"} <= rsp:
                return "xmm/split-stack"
            if prefix == 6 and {"8", "24", "40", "56", "72", "88"} <= rsp:
                return "xmm2+stack/split-stack"
    return None


def _argument_lowering(llvm: str, body: str, case: Prefix) -> str | None:
    doubles, integers, hidden_result = case
    params = llvm.split(", ")
    used_gprs = integers + hidden_result
    if hidden_result and (
        "sret(%struct.Result) align 8 " not in params[0] or "(%rdi)" not in body
    ):
        return None
    if used_gprs == 5 and (
        not params[-3].startswith("i64 ") or not params[-2].startswith("double ")
    ):
        return None
    rollback = used_gprs == 6
    if rollback and "byval(%struct.Mixed) align 8 " not in params[-2]:
        return None
    prefix = doubles + (used_gprs == 5)
    if "byval(%struct.Box) align 64 " in llvm:
        padding = 64 if rollback else 0
        if all(f"{offset + padding}(%rbp)" in body for offset in (16, 32, 48, 76)):
            return "stack"
        return None
    if "<16 x float>" not in llvm:
        return None
    if f"%zmm{prefix}" in body:
        return "zmm"
    if prefix < 7 and all(f"%ymm{i}" in body for i in (prefix, prefix + 1)):
        return "ymm"
    if (
        prefix == 7
        and "%ymm7" in body
        and all(
            f"{offset}(%rbp)" in body for offset in ((48, 76) if rollback else (16, 44))
        )
    ):
        return "ymm1+stack"
    registers = min(4, 8 - prefix)
    if not all(f"%xmm{i}" in body for i in range(prefix, prefix + registers)):
        return None
    if registers == 4:
        return "xmm"
    start = 24 if rollback else 8
    offsets = range(start, start + 16 * (4 - registers), 16)
    return (
        f"xmm{registers}+stack"
        if all(f"{offset}(%rsp)" in body for offset in offsets)
        else None
    )


def _lowering(folder: Path, mode: Mode) -> dict[str, dict[str, str]]:
    command = [
        "clang++",
        "-std=c++17",
        *OPTIONS[mode],
        "-O2",
        "-S",
        "pilot.cpp",
        "-o",
        "-",
    ]
    ir = subprocess.check_output(
        [*command, "-emit-llvm"], cwd=folder, text=True, timeout=30
    )
    asm = subprocess.check_output(command, cwd=folder, text=True, timeout=30)
    result = {}
    for index, symbol in enumerate(SYMBOLS):
        signature = re.search(rf"^define [^\n]*@{symbol}\([^\n]*\)", ir, re.MULTILINE)
        machine = re.search(
            rf"^{symbol}:.*?^\.Lfunc_end\d+:", asm, re.MULTILINE | re.DOTALL
        )
        if signature is None or machine is None:
            raise ValueError(f"{folder}: missing lowering for {symbol}")
        llvm, body = signature[0], machine[0]
        if symbol in PAIR_SYMBOLS:
            carrier = _pair_lowering(
                llvm, body, PAIR_PREFIXES[PAIR_SYMBOLS.index(symbol)]
            )
        elif symbol in MIXED_PAIRS:
            carrier = _mixed_pair_lowering(llvm, body, *MIXED_PAIRS[symbol])
        elif not symbol.startswith("produce"):
            prefix = (
                Prefix(0) if symbol == "consume_default" else ARGUMENT_PREFIXES[index]
            )
            carrier = _argument_lowering(llvm, body, prefix)
        elif "sret(%struct.Box) align 64 " in llvm and "(%rdi)" in body:
            carrier = "sret"
        elif "<16 x float>" not in llvm:
            carrier = None
        elif "%zmm0" in body:
            carrier = "zmm"
        elif all(reg in body for reg in ("%ymm0", "%ymm1")):
            carrier = "ymm"
        elif all(f"%xmm{i}" in body for i in range(4)):
            carrier = "xmm"
        else:
            carrier = None
        if carrier is None:
            raise ValueError(
                f"{folder}: unrecognized machine carrier for {symbol}: {llvm}\n{body}"
            )
        result[symbol] = {"carrier": carrier, "llvm": llvm, "assembly": body}
    return result


def _diagnostics(
    old: Path, new: Path, output: Path, before: tuple[str, ...], after: tuple[str, ...]
) -> list[tuple[str, str, str, str, str]]:
    _cli(
        "compare",
        old / "snapshot.json",
        new / "snapshot.json",
        "-o",
        f"json={output}",
        expected=4 if before != after else 0,
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report):
        raise ValueError(f"{output}: no L2 evidence")
    actual = sorted(
        (f["kind"], f["symbol"], f["old_value"], f["new_value"], f["description"])
        for f in report["changes"]
    )
    expected = []
    for index, (symbol, a, b) in enumerate(zip(SYMBOLS, before, after, strict=True)):
        if a == b:
            continue
        is_result = symbol.startswith("produce")
        if symbol in PAIR_SYMBOLS or symbol in MIXED_PAIRS:
            prefix = (
                MIXED_PAIRS[symbol][0]
                if symbol in MIXED_PAIRS
                else PAIR_PREFIXES[PAIR_SYMBOLS.index(symbol)]
            )
            for index_in_pair, (left, right) in enumerate(
                zip(a.split("/"), b.split("/"), strict=True)
            ):
                if left != right:
                    a, b = left, right
                    name = f"parameter {prefix + index_in_pair + 1}"
                    break
        elif is_result:
            name = "aggregate return"
        elif symbol == "consume_default":
            name = "parameter 1"
        else:
            doubles, integers, _ = ARGUMENT_PREFIXES[index]
            name = f"parameter {doubles + integers + bool(integers) + 1}"
        labels = _LABELS["produce" if is_result else "consume"]
        old_label = (
            labels[a.split("+")[0]]
            if a.startswith("stack+")
            else (
                "stack in split vector slots"
                if a.startswith("split-stack")
                else labels[a]
            )
        )
        new_label = (
            labels[b.split("+")[0]]
            if b.startswith("stack+")
            else (
                "stack in split vector slots"
                if b.startswith("split-stack")
                else labels[b]
            )
        )
        expected.append(
            (
                "calling_convention_changed",
                symbol,
                old_label,
                new_label,
                f"Wide vector {name} changed from {old_label} to {new_label}",
            )
        )
    if actual != sorted(expected):
        raise ValueError(f"{output}: unexpected diagnostics: {actual}")
    return actual


def replay(root: Path, *, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    selected = REPRESENTATIVES if compact else TRANSITIONS
    native = "avx512f" in Path("/proc/cpuinfo").read_text(encoding="utf-8").split()
    endpoints = sorted({endpoint for pair in selected for endpoint in pair})
    artifacts = {}
    clients = {}
    for mode, target in endpoints:
        header = (
            _HEADER + _DECLARATIONS + _PAIR_DECLARATIONS + _MIXED_DECLARATIONS
        ).replace("TARGET", ATTRS[target])
        old, new = (root / f"{epoch}-{mode}-{target}" for epoch in ("old", "new"))
        variants = []
        for folder, control in ((old, ""), (new, "volatile")):
            hashes = _build(
                folder,
                Source(
                    header,
                    _PROVIDER.replace("CONTROL", control)
                    + _IMPLEMENTATIONS
                    + _PAIR_IMPLEMENTATIONS
                    + _MIXED_IMPLEMENTATIONS,
                    is_cxx=True,
                ),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            variants.append(hashes)
            snapshot = capture_with_options(folder, OPTIONS[mode])
            data = json.loads(snapshot.read_text(encoding="utf-8"))
            toolchain = data["sections"]["provenance"]["payload"]["dump_provenance"][
                "ast_toolchain"
            ]
            machine_observations = _lowering(folder, mode)
            for symbol, carrier in zip(SYMBOLS, placements(mode, target), strict=True):
                if (
                    toolchain.get(CLANG_VECTOR_RETURN_WIDTH_PREFIX + symbol)
                    != (
                        None
                        if symbol in UNATTRIBUTED_SYMBOLS
                        else REGISTER_BYTES[target]
                    )
                    or machine_observations[symbol]["carrier"] != carrier
                ):
                    raise ValueError(
                        f"{folder}: {symbol} target or carrier does not match the model"
                    )
            artifacts[folder.name] = {**hashes, "lowering": machine_observations}
        if variants[0]["elf_sha256"] == variants[1]["elf_sha256"]:
            raise ValueError(f"{new}: compatible control must change the provider")
        client = compile_frozen_client(
            old,
            "frozen",
            _CLIENT.replace("TARGET", ATTRS[target])
            .replace("ARGUMENT_CALLS", _CALLS)
            .replace("MIXED_PAIR_CALLS", _MIXED_CALLS)
            .replace("MIXED_PAIR_CONTROLS", _MIXED_CONTROLS)
            .replace("PAIR_CALLS", _PAIR_CALLS),
            compiler="clang++",
            extra_flags=OPTIONS[mode],
        )
        clients[mode, target] = (client, sha256(client.read_bytes()).hexdigest())
        if native and observe_frozen_client(client, old, "direct") != _VALID:
            raise ValueError(f"{client}: old provider failed its own contract")

    rows = {}
    representatives = {
        case_name(*p): case_name(*representative(*p)) for p in TRANSITIONS
    }
    for old_endpoint, new_endpoint in selected:
        name = case_name(old_endpoint, new_endpoint)
        old_mode, a = old_endpoint
        new_mode, b = new_endpoint
        old, new = root / f"old-{old_mode}-{a}", root / f"new-{new_mode}-{b}"
        before, after = (
            tuple(artifacts[folder.name]["lowering"][s]["carrier"] for s in SYMBOLS)
            for folder in (old, new)
        )
        observed = None
        if native:
            client, _ = clients[old_endpoint]
            observed = observe_frozen_client(
                client, new, *(("direct",) if before == after else ())
            )
            if observed != (_VALID if before == after else _CONTROL):
                raise ValueError(f"{name}: unexpected frozen-client result {observed}")
        rows[name] = {
            "before": before,
            "after": after,
            "native": observed,
            "diagnostics": _diagnostics(old, new, root / f"{name}.json", before, after),
        }
    if any(row != rows[representatives[name]] for name, row in rows.items()):
        raise ValueError("a representative lost measured call evidence")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in clients.values()
    ):
        raise ValueError("a frozen client changed")
    return {
        "native_executed": native,
        "representatives": representatives,
        "rows": rows,
        "artifacts": artifacts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.build, compact=args.compact)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
