# SPDX-License-Identifier: Apache-2.0
"""Check function-local target options for C++ aggregate arguments and returns at L2."""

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
from abiforge.model.sysv_cxx_vector_target_return import (
    PREFIXES,
    REPRESENTATIVES,
    TARGETS,
    TRANSITIONS,
    Prefix,
    Target,
    argument_carrier,
    carrier,
    case_name,
    representative,
)
from abiforge.model.sysv_cxx_wide_vector import MODES, OPTIONS, Mode
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import compile_frozen_client, observe_frozen_client
from abiforge.run.sysv_cxx_vector_prefix import _capture
from abiforge.run.sysv_cxx_wide_vector import host_supports_avx2

_HEADER = """\
using Vec = float __attribute__((vector_size(32)));
struct alignas(32) Box { Vec lanes; };
struct Mixed { unsigned long i; double d; };
struct Result { unsigned long value; ~Result() {} };
static_assert(sizeof(Result) == 8 && alignof(Result) == 8);
static_assert(sizeof(Mixed) == 16 && alignof(Mixed) == 8);
static_assert(sizeof(Box) == 32 && alignof(Box) == 32);
extern "C" __attribute__((target("TARGET"))) Box produce();
extern "C" int status_code();
"""
_CLIENT = """\
#include "api.h"
#include <cstdio>
__attribute__((target("TARGET"), noinline)) static int invoke() {
    const Box result = produce();
    return int(result.lanes[0] + result.lanes[7]);
}
ARGUMENT_CALLS
int main(int argc, char**) {
    std::printf("%d\\n", status_code());
    std::printf("%d\\n", invoke_consume8());
    std::printf("%d\\n", invoke_consume_mixed5());
    std::printf("%d\\n", invoke_consume_pair8());
    if (argc > 1) {
        std::printf("%d\\n", invoke());
        std::printf("%d\\n", invoke_consume());
        std::printf("%d\\n", invoke_consume6());
        std::printf("%d\\n", invoke_consume7());
        std::printf("%d\\n", invoke_consume_mixed6());
        std::printf("%d\\n", invoke_consume_sret5());
        std::printf("%d\\n", invoke_consume_pair0());
        std::printf("%d\\n", invoke_consume_pair6());
        std::printf("%d\\n", invoke_consume_pair7());
    }
}
"""
_KEYS = (
    "kind",
    "symbol",
    "description",
    "old_value",
    "new_value",
    "compatibility_decision",
)
_TRANSPORT = {
    "sret": "hidden result pointer",
    "xmm0+xmm1": "128-bit vector registers",
    "ymm0": "256-bit vector registers",
}


_CONTROL = (97, 59, 90, 81)
_COMPATIBLE = (*_CONTROL, 9, 23, 44, 51, 96, 91, 45, 66, 73)
_ARGUMENT_TRANSPORT = {
    "stack": "stack",
    "xmm0+xmm1": "pair of 128-bit vector registers",
    "xmm6+xmm7": "pair of 128-bit vector registers",
    "xmm7+stack": "128-bit vector register and stack",
    "ymm0": "256-bit vector register",
    "ymm6": "256-bit vector register",
    "ymm7": "256-bit vector register",
}


def _argument_functions() -> tuple[str, str, str]:
    declarations, definitions, calls = [], [], []
    for prefix in PREFIXES:
        symbol = prefix.symbol
        params = [f"unsigned long i{i}" for i in range(prefix.integers)]
        inputs = [f"{i + 1}UL" for i in range(prefix.integers)]
        terms = [f"double(i{i})" for i in range(prefix.integers)]
        params.extend(f"double d{i}" for i in range(prefix.doubles))
        inputs.extend(f"{i + 1}.0" for i in range(prefix.doubles))
        terms.extend(f"d{i}" for i in range(prefix.doubles))
        if prefix.integers:
            params.append("Mixed mixed")
            inputs.append("Mixed{11, 13.0}")
            terms.extend(("double(mixed.i)", "mixed.d"))
        params.append("Box arg")
        inputs.append("argument")
        lanes = ["arg.lanes[0]", "arg.lanes[7]"]
        if prefix.pair:
            params.append("Box other")
            inputs.append("Box{{2, 0, 0, 0, 0, 0, 0, 9}}")
            lanes.extend(("other.lanes[0] * 2", "other.lanes[7] * 2"))
        result = " + ".join([*lanes, *terms])
        result_type = "Result" if prefix.sret else "int"
        result_value = (
            f"Result{{1UL + static_cast<unsigned long>({result})}}"
            if prefix.sret
            else f"int({result})"
        )
        call = f"{symbol}({', '.join(inputs)})"
        client_value = f"int({call}.value)" if prefix.sret else call
        declaration = f'extern "C" __attribute__((target("TARGET"))) {result_type} {symbol}({", ".join(params)});'
        if prefix.sret:
            # Both sides call this C++ contract. C linkage supplies the exported name.
            declaration = (
                "#pragma clang diagnostic push\n"
                '#pragma clang diagnostic ignored "-Wreturn-type-c-linkage"\n'
                f"{declaration}\n"
                "#pragma clang diagnostic pop"
            )
        declarations.append(declaration)
        definitions.append(
            f'extern "C" {result_type} {symbol}({", ".join(params)}) {{ return {result_value}; }}'
        )
        calls.append(f"""
__attribute__((target("TARGET"), noinline)) static int invoke_{symbol}() {{
    const Box argument{{{{3, 4, 5, 6, 7, 8, 9, 20}}}};
    return {client_value};
}}""")
    return ("\n".join(declarations), "\n".join(definitions), "\n".join(calls))


_DECLARATIONS, _DEFINITIONS, _CALLS = _argument_functions()


def _source(target: Target, *, control: bool) -> Source:
    qualifier = "volatile " if control else ""
    return Source(
        (_HEADER + _DECLARATIONS).replace("TARGET", target),
        f"""#include "api.h"
extern "C" int status_code() {{
    {qualifier}int value = 97;
    return value;
}}
extern "C" Box produce() {{
    return Box{{{{1, 2, 3, 4, 5, 6, 7, 8}}}};
}}
{_DEFINITIONS}
""",
        is_cxx=True,
    )


def _lowering(folder: Path, mode: Mode, target: Target) -> dict[str, Any]:
    command = ["clang++", "-std=c++17", *OPTIONS[mode], "-O2", "-S"]
    ir = subprocess.check_output(
        [*command, "-emit-llvm", "pilot.cpp", "-o", "-"],
        cwd=folder,
        text=True,
        timeout=30,
    )
    asm = subprocess.check_output(
        [*command, "pilot.cpp", "-o", "-"], cwd=folder, text=True, timeout=30
    )
    signature = re.search(
        r"^(define [^\n]*@produce\([^\n]*\)) [^\n]*\{", ir, re.MULTILINE
    )
    machine = re.search(r"^produce:.*?^\.Lfunc_end\d+:", asm, re.MULTILINE | re.DOTALL)
    if signature is None or machine is None:
        raise ValueError(f"{folder}: missing compiler lowering for produce")
    if "sret(%struct.Box)" in signature[1] and re.search(r"\(%rdi\)", machine[0]):
        observed = "sret"
    elif "<8 x float> @produce()" in signature[1] and "%ymm0" in machine[0]:
        observed = "ymm0"
    elif "<8 x float> @produce()" in signature[1] and all(
        register in machine[0] for register in ("%xmm0", "%xmm1")
    ):
        observed = "xmm0+xmm1"
    else:
        raise ValueError(
            f"{folder}: no supported return carrier for {signature[1]}\n{machine[0]}"
        )
    if observed != carrier(mode, target):
        raise ValueError(
            f"{folder}: expected {carrier(mode, target)}, observed {observed}"
        )
    arguments = {
        prefix.symbol: _argument_lowering(folder, ir, asm, prefix, mode, target)
        for prefix in PREFIXES
    }
    return {
        "carrier": observed,
        "llvm": signature[1],
        "assembly": machine[0],
        "arguments": arguments,
    }


def _argument_lowering(
    folder: Path, ir: str, asm: str, prefix: Prefix, mode: Mode, target: Target
) -> dict[str, str]:
    symbol = prefix.symbol
    signature = re.search(
        rf"^(define [^\n]*@{symbol}\((.*)\)) [^\n]*\{{", ir, re.MULTILINE
    )
    machine = re.search(
        rf"^{symbol}:.*?^\.Lfunc_end\d+:", asm, re.MULTILINE | re.DOTALL
    )
    if signature is None or machine is None:
        raise ValueError(f"{folder}: missing compiler lowering for {symbol}")
    params = signature[2].split(", ")
    argument = params[-1]
    body = machine[0]
    slot = prefix.sse_slots
    if prefix.sret and (
        "sret(%struct.Result) align 8 " not in params[0]
        or not re.search(r"\(%rdi\)", body)
    ):
        raise ValueError(
            f"{folder}: {symbol} must use the hidden result pointer in RDI"
        )
    if (
        prefix.integers == 5
        and not prefix.sret
        and (not params[-3].startswith("i64 ") or not params[-2].startswith("double "))
    ):
        raise ValueError(
            f"{folder}: {symbol} mixed prefix must use INTEGER and SSE registers"
        )
    if (
        prefix.integers == 6 or prefix.sret
    ) and "byval(%struct.Mixed) align 8 " not in params[-2]:
        raise ValueError(
            f"{folder}: {symbol} mixed prefix must roll back to byval memory"
        )

    if prefix.pair:
        observed = _pair_carriers(params[-2:], body, slot)
        if observed != argument_carrier(mode, target, prefix):
            raise ValueError(
                f"{folder}: unexpected placements for {symbol}: {observed}\n{body}"
            )
        return {"carrier": observed, "llvm": signature[1], "assembly": body}

    if (
        argument.startswith("ptr ")
        and "byval(%struct.Box) align 32 " in argument
        and re.search(r"\d+\(%r(?:bp|sp)\)", body)
    ):
        observed = "stack"
    elif argument.startswith("<8 x float> ") and f"%ymm{slot}" in body:
        observed = f"ymm{slot}"
    elif argument.startswith("<8 x float> ") and f"%xmm{slot}" in body:
        spill_offset = 24 if prefix.integers else 8
        if slot == 7 and re.search(rf"\bmovaps\s+{spill_offset}\(%rsp\),", body):
            observed = "xmm7+stack"
        elif slot < 7 and f"%xmm{slot + 1}" in body:
            observed = f"xmm{slot}+xmm{slot + 1}"
        else:
            raise ValueError(f"{folder}: missing second half of {symbol} vector")
    else:
        raise ValueError(f"{folder}: no supported carrier for {signature[1]}\n{body}")
    if observed != argument_carrier(mode, target, prefix):
        raise ValueError(
            f"{folder}: unexpected argument placement {observed} for {symbol}"
        )
    return {"carrier": observed, "llvm": signature[1], "assembly": body}


def _pair_carriers(params: list[str], body: str, slot: int) -> str | None:
    byval = ["byval(%struct.Box) align 32 " in p for p in params]
    direct = [p.startswith("<8 x float> ") for p in params]
    if all(byval) and all(f"{offset}(%rbp)" in body for offset in (16, 44, 48, 76)):
        return "stack/stack+32"
    if direct[0] and byval[1] and slot == 7:
        if "%ymm7" in body and all(f"{offset}(%rbp)" in body for offset in (16, 44)):
            return "ymm7/stack"
        if "%xmm7" in body and all(
            f"{offset}(%rbp)" in body for offset in (16, 48, 76)
        ):
            return "xmm7+stack/stack+32"
    if all(direct):
        if all(f"%ymm{i}" in body for i in (slot, slot + 1)):
            return f"ymm{slot}/ymm{slot + 1}"
        if slot == 6 and all(
            x in body for x in ("%xmm6", "%xmm7", "8(%rsp)", "24(%rsp)")
        ):
            return "xmm6+xmm7/split-stack"
        if slot == 0 and all(f"%xmm{i}" in body for i in range(4)):
            return "xmm0+xmm1/xmm2+xmm3"
    return None


def _l2(
    old: Path,
    new: Path,
    output: Path,
    results: tuple[str, str],
    arguments: tuple[tuple[str, str], ...],
) -> dict[str, Any]:
    changed = results[0] != results[1] or any(a != b for a, b in arguments)
    _cli("compare", old, new, "-o", f"json={output}", expected=4 if changed else 0)
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report):
        raise ValueError(f"{output}: no L2 evidence")
    expected = []
    if results[0] != results[1]:
        before, after = map(_TRANSPORT.__getitem__, results)
        expected.append(
            (
                "calling_convention_changed",
                "produce",
                before,
                after,
                f"Wide vector aggregate return changed from {before} to {after}",
            )
        )
    for prefix, (old_arg, new_arg) in zip(PREFIXES, arguments, strict=True):
        if old_arg == new_arg:
            continue
        before, after = map(
            _ARGUMENT_TRANSPORT.__getitem__,
            (old_arg.split("/")[0], new_arg.split("/")[0]),
        )
        expected.append(
            (
                "calling_convention_changed",
                prefix.symbol,
                before,
                after,
                f"Wide vector parameter {prefix.argument_index} changed from {before} to {after}",
            )
        )
    findings = report["changes"]
    actual = [
        (f["kind"], f["symbol"], f["old_value"], f["new_value"], f["description"])
        for f in findings
    ]
    if sorted(actual) != sorted(expected):
        raise ValueError(f"{output}: unexpected L2 findings {findings}")
    return {
        "verdict": report["verdict"],
        "diagnostics": [{k: f.get(k) for k in _KEYS} for f in findings],
    }


def replay(root: Path, *, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    artifacts: dict[str, dict[str, Any]] = {}
    clients = {}
    execute = host_supports_avx2()
    for mode in MODES[:2] if compact else MODES:
        for target in TARGETS:
            old, new = root / f"old-{mode}-{target}", root / f"new-{mode}-{target}"
            baseline = _build(
                old,
                _source(target, control=False),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            replacement = _build(
                new,
                _source(target, control=True),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            if (
                baseline["elf_sha256"] == replacement["elf_sha256"]
                or baseline["header_sha256"] != replacement["header_sha256"]
            ):
                raise ValueError(
                    "expected revised ELF and stable headers in compatible control"
                )
            for folder, artifact in ((old, baseline), (new, replacement)):
                snapshot = _capture(folder, mode)
                data = json.loads(snapshot.read_text(encoding="utf-8"))
                stamp = data["sections"]["provenance"]["payload"]["dump_provenance"][
                    "ast_toolchain"
                ]
                expected = "16" if target == "no-avx" else "32"
                for symbol in ("produce", *(p.symbol for p in PREFIXES)):
                    if stamp.get(CLANG_VECTOR_RETURN_WIDTH_PREFIX + symbol) != expected:
                        raise ValueError(
                            f"{snapshot}: missing target width {expected} for {symbol}"
                        )
                artifacts[folder.name] = {**artifact, **_lowering(folder, mode, target)}
            client = compile_frozen_client(
                old,
                "frozen",
                _CLIENT.replace("ARGUMENT_CALLS", _CALLS).replace("TARGET", target),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            clients[mode, target] = (client, sha256(client.read_bytes()).hexdigest())
            if execute and observe_frozen_client(client, old, "produce") != _COMPATIBLE:
                raise ValueError(
                    f"{client}: caller does not agree with its original provider"
                )

    rows: dict[str, Any] = {}
    for mode, old_target, new_target in REPRESENTATIVES if compact else TRANSITIONS:
        name = case_name(mode, old_target, new_target)
        old, new = root / f"old-{mode}-{old_target}", root / f"new-{mode}-{new_target}"
        old_carrier, new_carrier = (artifacts[p.name]["carrier"] for p in (old, new))
        arguments = tuple(
            (
                artifacts[old.name]["arguments"][prefix.symbol]["carrier"],
                artifacts[new.name]["arguments"][prefix.symbol]["carrier"],
            )
            for prefix in PREFIXES
        )
        compatible = old_carrier == new_carrier and all(a == b for a, b in arguments)
        observed = None
        if execute:
            client, _ = clients[mode, old_target]
            observed = observe_frozen_client(
                client, new, *(("produce",) if compatible else ())
            )
            if observed != (_COMPATIBLE if compatible else _CONTROL):
                raise ValueError(f"{name}: unexpected frozen-client result {observed}")
        rows[name] = {
            "representative": case_name(*representative(mode, old_target, new_target)),
            "carrier": (old_carrier, new_carrier),
            "arguments": arguments,
            "native": observed,
            "L2": _l2(
                old / "snapshot.json",
                new / "snapshot.json",
                root / f"{name}.json",
                (old_carrier, new_carrier),
                arguments,
            ),
        }
    if any(row != rows[row["representative"]] for row in rows.values()):
        raise ValueError("a representative lost measured call evidence")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in clients.values()
    ):
        raise ValueError("a frozen client changed")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "native_executed": execute,
        "artifacts": artifacts,
        "frozen": {f"{m}-{t}": digest for (m, t), (_, digest) in clients.items()},
        "representatives": {
            case_name(*p): case_name(*representative(*p)) for p in TRANSITIONS
        },
        "rows": rows,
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
