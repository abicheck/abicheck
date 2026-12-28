# SPDX-License-Identifier: Apache-2.0
"""Compare compiler-emitted %al and cross-file va_list cursors with Lean."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_call_allocation import GP_LIMIT
from abiforge.model.sysv_variadic_cursor import Fixture, Payload, certified_fixtures
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.sysv_aggregate_return import _GNU_STACK

_TYPES = """\
#include <stdarg.h>
#include <stdint.h>
struct Mixed { unsigned long integer; double floating; };
#ifdef __cplusplus
extern "C" {
#endif
extern unsigned char observed_al;
uintptr_t record_cursor(va_list *ap, uintptr_t initial);
int integer_arg(va_list *ap, unsigned long expected);
int double_arg(va_list *ap, double expected);
int mixed_arg(va_list *ap);
int extended_arg(va_list *ap);
#ifdef __cplusplus
}
#endif
"""
_OBSERVE = """\
#include "probe.h"
#include <stdio.h>
#include <string.h>

unsigned char observed_al;

uintptr_t record_cursor(va_list *ap, uintptr_t initial) {
    struct { unsigned gp, fp; void *overflow; } cursor;
    memcpy(&cursor, *ap, sizeof(cursor));
    uintptr_t overflow = (uintptr_t)cursor.overflow;
    if (initial == 0) initial = overflow;
    printf("%u %u %lu ", cursor.gp, cursor.fp, (unsigned long)(overflow - initial));
    return initial;
}

int integer_arg(va_list *ap, unsigned long expected) {
    return va_arg(*ap, unsigned long) == expected;
}
int double_arg(va_list *ap, double expected) {
    return va_arg(*ap, double) == expected;
}
int mixed_arg(va_list *ap) {
    struct Mixed value = va_arg(*ap, struct Mixed);
    return value.integer == 13 && value.floating == 17.5;
}
int extended_arg(va_list *ap) {
    return va_arg(*ap, long double) == 19.5L;
}
"""
_PAYLOAD = {
    Payload.INTEGER: ("13UL", "integer_arg(&{}, 13)"),
    Payload.DOUBLE: ("17.5", "double_arg(&{}, 17.5)"),
    Payload.MIXED: ("mixed", "mixed_arg(&{})"),
    Payload.EXTENDED: ("19.5L", "extended_arg(&{})"),
}


def _case(f: Fixture, i: int) -> tuple[str, str, str, str]:
    gp, fp, stack = f.initial.gp, f.initial.sse, f.initial.stack
    named_gp = gp + (stack if gp == GP_LIMIT else 0)
    named_fp = fp + (stack if gp < GP_LIMIT else 0)
    name = f"read_{i}"
    capture = f"capture_{i}"
    named = [f"unsigned long g{n}" for n in range(named_gp)] + [
        f"double f{n}" for n in range(named_fp)
    ]
    anchor = f"f{named_fp - 1}" if named_fp else f"g{named_gp - 1}"
    signature = ", ".join((*named, "..."))
    payload, consume = _PAYLOAD[f.payload]
    args = ", ".join(
        ("0UL",) * named_gp + ("0.0",) * named_fp + (payload, "37UL", "41.5")
    )
    declaration = f"void {capture}({signature});"
    reader = (
        f"LINKAGE void {name}({signature}) {{\n"
        f"    va_list ap, copy; va_start(ap, {anchor}); va_copy(copy, ap);\n"
        '    printf("%u ", (unsigned)observed_al);\n'
        "    uintptr_t origin = record_cursor(&ap, 0);\n"
        f"    if (!{consume.format('ap')}) abort();\n"
        "    record_cursor(&copy, origin);\n"
        "    record_cursor(&ap, origin);\n"
        f"    if (!{consume.format('copy')}) abort();\n"
        "    record_cursor(&copy, origin);\n"
        "    va_end(copy);\n"
        "    if (!integer_arg(&ap, 37)) abort();\n"
        "    record_cursor(&ap, origin);\n"
        "    if (!double_arg(&ap, 41.5)) abort();\n"
        "    record_cursor(&ap, origin);\n"
        '    va_end(ap); puts("");\n'
        "}\n"
    )
    assembly = (
        f".globl {capture}\n.type {capture}, @function\n{capture}:\n"
        f"movb %al, observed_al(%rip)\njmp {name}\n.size {capture}, .-{capture}\n"
    )
    return declaration, reader, f"{capture}({args});", assembly


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    fixtures = certified_fixtures()
    root.mkdir()
    declarations, readers, calls, assembly = zip(
        *(_case(f, i) for i, f in enumerate(fixtures)), strict=True
    )
    (root / "probe.h").write_text(_TYPES, encoding="utf-8")
    suffix = "cpp" if language == "c++17" else "c"
    reader, observer, client = (
        root / f"{name}.{suffix}" for name in ("reader", "observe", "client")
    )
    reader.write_text(
        '#include "probe.h"\n#include <stdio.h>\n#include <stdlib.h>\n'
        '#ifdef __cplusplus\n#define LINKAGE extern "C"\n#else\n#define LINKAGE\n#endif\n'
        + "\n".join(readers),
        encoding="utf-8",
    )
    observer.write_text(_OBSERVE, encoding="utf-8")
    client.write_text(
        '#include "probe.h"\n#ifdef __cplusplus\nextern "C" {\n#endif\n'
        + "\n".join(declarations)
        + "\n#ifdef __cplusplus\n}\n#endif\nint main(void) {\n"
        "    struct Mixed mixed = {13UL, 17.5};\n"
        + "\n".join(calls)
        + "\n    return 0;\n}\n",
        encoding="utf-8",
    )
    wrapper = root / "capture.S"
    wrapper.write_text(".text\n" + "".join(assembly) + _GNU_STACK, encoding="utf-8")
    executable = root / "observe"
    subprocess.run(
        [
            compiler,
            f"-std={language}",
            "-O1",
            reader,
            observer,
            client,
            wrapper,
            "-o",
            executable,
        ],
        check=True,
        timeout=120,
    )
    output = subprocess.check_output([executable], text=True, timeout=20).splitlines()
    exact_al = 0
    for f, line in zip(fixtures, output, strict=True):
        al, *states = f.trace()
        expected = [
            *states[:3],
            *states[:3],
            *states[3:6],
            *states[3:6],
            *states[6:],
        ]
        observed_al, *actual = (int(field) for field in line.split())
        if actual != expected or not al <= observed_al <= 8:
            raise ValueError(
                f"{compiler} {language} {f}: expected {expected} with %al in [{al}, 8], "
                f"observed {actual} with %al={observed_al}"
            )
        exact_al += int(observed_al == al)
    return {
        "compiler": compiler,
        "language": language,
        "checks": len(fixtures),
        "exact_al": exact_al,
    }


def compare_variadic(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    """Move the first double from the ellipsis into the public named prefix."""
    root.mkdir()
    old, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (old, replacement, control):
        prefix = (
            "unsigned key, double head" if provider == replacement else "unsigned key"
        )
        anchor = "head" if provider == replacement else "key"
        signature = f"int receive({prefix}, ...)"
        storage = "volatile int" if provider == control else "int"
        _build(
            provider,
            Source(
                signature + ";\n",
                '#include "api.h"\n#include <stdarg.h>\n'
                f"{signature} {{ va_list ap; va_start(ap, {anchor}); "
                f"{storage} value = (int)va_arg(ap, double); va_end(ap); return value; }}\n",
            ),
            compiler=compiler,
        )
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("variadic control did not change provider bytes")

    (old / "client.c").write_text(
        '#include "api.h"\nint main(void) { return receive(1, 11.0, 23.0); }\n',
        encoding="utf-8",
    )
    executable = (old / "client").resolve()
    subprocess.run(
        [compiler, "-std=c17", "-O2", "client.c", "./libpilot.so", "-o", executable],
        cwd=old,
        check=True,
        timeout=30,
    )
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (old, replacement, control)
    ]
    if exits != [11, 23, 11]:
        raise ValueError(f"unexpected frozen variadic client outcomes: {exits}")
    l0 = _scan(old, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(old, control, frontend, PROFILES["L0"], False)
    changed = _scan(old, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    named_change = any(
        f.kind == "FUNC_PARAMS_CHANGED"
        and f.symbol == "receive"
        and (f.old_value, f.new_value) == ("unsigned int", "unsigned int, double")
        for f in changed.findings
    )
    if (
        l0 != l0_control
        or l0.findings
        or changed.verdict != "BREAKING"
        or not named_change
    ):
        raise ValueError(f"unexpected variadic evidence: {l0}, {l0_control}, {changed}")
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected variadic control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
    }
