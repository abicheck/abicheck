# SPDX-License-Identifier: Apache-2.0
"""Check C++ upgrade effects using provider files only, independent of the scanner."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from abiforge.model.upgrade_cpp import IMPORTS, LAYOUTS, SOURCES, Import, Layout, Source
from abiforge.run.harness import Built

EDITS = frozenset((*IMPORTS, *LAYOUTS, *SOURCES))


def _compile(
    provider: Built, code: str, executable: Path | None = None, *, reject: bool = False
) -> None:
    cmd = [
        "g++",
        "-std=c++17",
        "-O2",
        "-g0",
        "-fPIC",
        "-include",
        str(provider.header.resolve()),
        "-fdiagnostics-color=never",
        "-x",
        "c++",
        "-",
    ]
    if executable is None:
        cmd.append("-fsyntax-only")
    else:
        cmd += ["-x", "none", str(provider.so), "-pie", "-o", str(executable)]
    result = subprocess.run(
        cmd,
        input=code,
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        capture_output=True,
        timeout=30,
    )
    if reject:
        if result.returncode != 1 or not re.search(
            r"<stdin>:1:\d+: error:", result.stderr
        ):
            raise ValueError(
                f"old client use must fail on the new header: {result.stderr}"
            )
    elif result.returncode:
        raise ValueError(f"client compile failed: {result.stderr}")


def _run(
    exe: Path, provider: Built, *, missing: str | None = None
) -> subprocess.CompletedProcess[str]:
    # Force all imports to resolve before main. Never inherit LD_PRELOAD
    # or a search path pointing to a different copy of the old release.
    result = subprocess.run(
        [exe.resolve()],
        env={
            "LD_LIBRARY_PATH": str(provider.dir.resolve()),
            "LD_BIND_NOW": "1",
            "LC_ALL": "C",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    if missing is None:
        result.check_returncode()
    elif result.returncode <= 0 or not re.search(
        rf"undefined symbol: {re.escape(missing)}(?:\s|$)|: {re.escape(missing)}: symbol not found",
        result.stderr,
    ):
        raise ValueError(f"expected a loader failure on {missing}: {result}")
    return result


def _binding(case: Import, old: Built, new: Built, root: Path) -> dict[str, object]:
    exe = root / "cpp-client"
    _compile(old, "#include <typeinfo>\nint main() { " + case.check + " }\n", exe)
    undefined = subprocess.check_output(
        ["nm", "-D", "-P", "--undefined-only", exe], text=True, timeout=30
    )
    if case.symbol not in {line.split()[0] for line in undefined.splitlines()}:
        raise ValueError(f"client did not import {case.symbol}")
    exports = subprocess.check_output(
        ["nm", "-D", "-P", "--defined-only", new.so], text=True, timeout=30
    )
    defined = {line.split()[0] for line in exports.splitlines()}
    if case.symbol in defined or (case.replacement and case.replacement not in defined):
        raise ValueError(f"unexpected replacement exports for {case.symbol}")
    # Both deletion and the C namesake lose precisely the same mangled import.
    if case.symbol == "_Z8kdl_gonei" and ("kdl_gone" in defined) != bool(
        case.replacement
    ):
        raise ValueError("deletion and replacement by a C namesake differ")
    before = _run(exe, old)
    after = _run(exe, new, missing=case.symbol)
    return {
        "outcome": "binary-break",
        "reason": "The frozen client fails at load time on the expected import.",
        "symbol": case.symbol,
        "replacement": case.replacement,
        "client_exits": [before.returncode, after.returncode],
    }


def _source(case: Source, old: Built, new: Built) -> dict[str, object]:
    _compile(old, case.use)
    _compile(old, case.control)
    _compile(new, case.use, reject=True)
    # Also require the exact replacement signature, so an unrelated
    # incompatible change cannot satisfy the failed-use expectation.
    _compile(new, case.control + "\n" + case.replacement)
    return {
        "outcome": "source-break",
        "reason": "The rebuilt client needs the original type. The deduced or contextual use still compiles.",
        "rejected_use": case.use,
        "accepted_control": case.control,
        "accepted_signature": case.replacement,
    }


def _layout(case: Layout, old: Built, new: Built, root: Path) -> dict[str, object]:
    # Never pass an object across two different definitions of its class.
    # Each measurement uses its matching header, vtable and destructor.
    first, second = (
        "sizeof(value)" if quantity == "sizeof" else f"offset<{quantity}>(value)"
        for quantity in case.quantities
    )
    code = f"""
#include <cstdio>
#include <cstdint>
template<class Base, class Derived>
std::uintptr_t offset(Derived& x) {{
    return reinterpret_cast<std::uintptr_t>(static_cast<Base*>(&x))
         - reinterpret_cast<std::uintptr_t>(&x);
}}
int main() {{
    {case.record} value{{}};
    std::printf("%zu %zu\\n", {first}, {second});
}}
"""
    measurements = {}
    for side, provider, expected in (("old", old, case.old), ("new", new, case.new)):
        exe = root / f"cpp-{side}"
        _compile(provider, code, exe)
        values = tuple(map(int, _run(exe, provider).stdout.split()))
        if values != expected:
            raise ValueError(
                f"{side} {case.record} layout {values} differs from {expected}"
            )
        measurements[side] = dict(zip(case.quantities, values, strict=True))
    return {
        "outcome": "layout-only",
        "reason": "Matching-header probes measure base offsets and extent. No mixed-layout call was attempted.",
        "record": case.record,
        "bytes": measurements,
    }


def witness(edit: str, old: Built, new: Built, root: Path) -> dict[str, object]:
    """Require the designated independent evidence and an unaffected frozen use."""
    if edit not in EDITS:
        raise ValueError(f"no C++ upgrade witness for {edit}")
    control = root / "cpp-control"
    _compile(old, "int main() { return tagf(3) != 21; }", control)
    _run(control, old)
    _run(control, new)
    if edit in IMPORTS:
        observed = _binding(IMPORTS[edit], old, new, root)
    elif edit in SOURCES:
        observed = _source(SOURCES[edit], old, new)
    else:
        observed = _layout(LAYOUTS[edit], old, new, root)
    return {**observed, "control": "frozen tagf(3) == 21 on both providers"}
