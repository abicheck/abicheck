# SPDX-License-Identifier: Apache-2.0
"""Check an equal-layout union replacement with a frozen ELF client."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.linux_calibration import _build, _scan


def compare_union(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    root.mkdir()
    released, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (released, replacement, control):
        other = "unsigned long" if provider == replacement else "double"
        header = (
            f"union Datum {{ double active; {other} other; }};\n"
            "int receive(union Datum item, unsigned long marker);\n"
        )
        body = (
            "volatile double keep = item.active; return (int)keep;"
            if provider == control
            else "return (int)item.active;"
        )
        code = (
            '#include "api.h"\n'
            '_Static_assert(sizeof(union Datum) == 8, "size");\n'
            '_Static_assert(_Alignof(union Datum) == 8, "alignment");\n'
            f"int receive(union Datum item, unsigned long marker) {{ {body} }}\n"
        )
        _build(provider, Source(header, code), compiler=compiler)
    if (released / "libpilot.so").read_bytes() == (
        control / "libpilot.so"
    ).read_bytes():
        raise ValueError("union control did not change provider bytes")

    (released / "client.c").write_text(
        '#include "api.h"\n'
        "int main(void) { union Datum item = {.active = 11.0};\n"
        "return receive(item, 0x4037000000000000UL); }\n",
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "-std=c17", "-O2", "client.c", "./libpilot.so", "-o", "client"],
        cwd=released,
        check=True,
        timeout=30,
    )
    executable = (released / "client").resolve()
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (released, replacement, control)
    ]
    if exits != [11, 23, 11]:
        raise ValueError(f"unexpected frozen union client outcomes: {exits}")

    l0 = _scan(released, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(released, control, frontend, PROFILES["L0"], False)
    changed = _scan(released, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(released, control, frontend, PROFILES["L2"], False)
    integer_spelling = "long unsigned int" if frontend == "castxml" else "unsigned long"
    field_retyped = any(
        finding.kind == "UNION_FIELD_TYPE_CHANGED"
        and finding.symbol == "Datum"
        and finding.field_name == "other"
        and (finding.old_value, finding.new_value) == ("double", integer_spelling)
        and "receive" in finding.affected_symbols
        for finding in changed.findings
    )
    route_changed = any(
        finding.kind == "VALUE_ABI_TRAIT_CHANGED"
        and finding.symbol == "receive"
        and (finding.old_value, finding.new_value)
        == ("p0:regs(SSE)", "p0:regs(INTEGER)")
        for finding in changed.findings
    )
    if (
        l0 != l0_control
        or l0.findings
        or not field_retyped
        or not route_changed
        or changed.verdict != "BREAKING"
    ):
        raise ValueError(f"unexpected union evidence: {l0}, {l0_control}, {changed}")
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected union control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
        "field_types": ["double", integer_spelling],
        "parameter_transport": ["p0:regs(SSE)", "p0:regs(INTEGER)"],
    }
