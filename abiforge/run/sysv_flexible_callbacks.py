# SPDX-License-Identifier: Apache-2.0
"""Observe argument and return registers through a flexible callback slot."""

from __future__ import annotations

import csv
import json
import subprocess
from itertools import product
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.run.mixed_transport import _double
from abiforge.run.sysv_aggregate_return import _GNU_STACK
from abiforge.run.sysv_bit_field_transport import _compare_replacement

WITNESS = "sysv-flexible-array-callback-transport"
EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_flexible_callbacks.csv"
)
_TYPES = {"i": "unsigned long", "s": "double"}
_SIGNATURES = tuple((a, r) for a in _TYPES for r in _TYPES)
_BASELINE = ("i", "i")
_ELF_ASM = """.text
.globl flex_callback
.type flex_callback,@function
flex_callback:
movq %rdi, observed(%rip)
movq %rsi, observed+8(%rip)
movq %xmm0, observed+16(%rip)
movq %xmm1, observed+24(%rip)
movq %rdi, %rax
movabsq $0x403f000000000000, %rdx
movq %rdx, %xmm0
ret
.size flex_callback,.-flex_callback
.globl flex_miss
.type flex_miss,@function
flex_miss:
movl $99,%eax
movabsq $0x4058c00000000000,%rdx
movq %rdx,%xmm0
ret
.size flex_miss,.-flex_miss
"""


def _row(old: tuple[str, str], new: tuple[str, str]) -> list[str]:
    return [
        *old,
        *new,
        "arg" if old[0] != new[0] else "same",
        "result" if old[1] != new[1] else "same",
    ]


def certified_matrix(*, compact: bool = False) -> list[list[str]]:
    full = [_row(old, new) for old, new in product(_SIGNATURES, repeat=2)]
    basis = [_row(_BASELINE, new) for new in _SIGNATURES]
    for path, expected in (
        (EXPORT, full),
        (EXPORT.with_stem(f"{EXPORT.stem}_basis"), basis),
    ):
        with path.open(newline="", encoding="utf-8") as stream:
            if list(csv.reader(stream)) != expected:
                raise ValueError(
                    f"{path}: flexible callback transitions differ from Lean"
                )
    return basis if compact else full


def _parameters(argument: str) -> str:
    return f"{argument}, double, unsigned long"


def _shape(name: str, argument: str, result: str) -> str:
    return f"struct {name} {{ unsigned long count; {result} (*callbacks[])({_parameters(argument)}); }};"


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    if language not in {"c17", "gnu++17"}:
        raise ValueError(f"unsupported language: {language}")
    transitions = certified_matrix()
    root.mkdir()
    header = [
        "#include <stddef.h>",
        "#ifdef __cplusplus",
        "#define CHECK static_assert",
        'extern "C" {',
        "#else",
        "#define CHECK _Static_assert",
        "#endif",
    ]
    providers = ['#include "api.h"']
    driver = [
        '#include "api.h"',
        "#include <stdlib.h>",
        'extern "C" {' if language == "gnu++17" else "",
        "unsigned long observed[4];",
        "void flex_callback(void);",
        "void flex_miss(void);",
        "}" if language == "gnu++17" else "",
        "int main(void) {",
    ]
    for index, (a, r) in enumerate(_SIGNATURES, start=1):
        argument, result = _TYPES[a], _TYPES[r]
        tag = f"Packet_{a}{r}"
        header.extend(
            (
                _shape(tag, argument, result),
                f'CHECK(sizeof(struct {tag}) == 8 && offsetof(struct {tag}, callbacks) == 8, "prefix");',
                f'CHECK(sizeof(((struct {tag} *)0)->callbacks[0]) == 8, "slot stride");',
                f"{result} invoke_{a}{r}(const struct {tag} *p);",
            )
        )
        providers.append(
            f"{result} invoke_{a}{r}(const struct {tag} *p) "
            "{ return p->callbacks[p->count-1](17, 33.0, 29UL); }"
        )
        arguments = (
            f"observed[0] == 17 && observed[1] == 29 && observed[2] == {_double(33.0)}UL"
            if a == "i"
            else f"observed[0] == 29 && observed[2] == {_double(17.0)}UL && observed[3] == {_double(33.0)}UL"
        )
        output = 31 if r == "s" else 17 if a == "i" else 29
        driver.extend(
            (
                f"{{ struct {tag} *p = (struct {tag} *)malloc(sizeof(*p) + 2 * sizeof(p->callbacks[0]));",
                "if (!p) return 90;",
                "p->count = 2; p->callbacks[0] = (__typeof__(p->callbacks[0]))flex_miss;",
                "p->callbacks[1] = (__typeof__(p->callbacks[1]))flex_callback;",
                f"{result} value = invoke_{a}{r}(p); free(p);",
                f"if (value != {output} || !({arguments})) return {index}; }}",
            )
        )
    header.extend(("#ifdef __cplusplus", "}", "#endif", ""))
    (root / "api.h").write_text("\n".join(header), encoding="utf-8")
    suffix = ".cpp" if language == "gnu++17" else ".c"
    source, provider = root / f"observe{suffix}", root / f"provider{suffix}"
    source.write_text("\n".join((*driver, "return 0; }", "")), encoding="utf-8")
    provider.write_text("\n".join((*providers, "")), encoding="utf-8")
    assembly, executable = root / "observe.S", root / "observe"
    assembly.write_text(_ELF_ASM + _GNU_STACK, encoding="utf-8")
    subprocess.run(
        [
            compiler,
            f"-std={language}",
            "-O2",
            source,
            provider,
            assembly,
            "-o",
            executable,
        ],
        check=True,
        timeout=45,
    )
    run = subprocess.run([executable], check=False, timeout=10)
    if run.returncode:
        raise ValueError(
            f"{compiler} {language}: flexible callback probe failed at signature {run.returncode}"
        )
    return {
        "compiler": compiler,
        "language": language,
        "native_signatures": len(_SIGNATURES),
        "certified_transitions": len(transitions),
    }


def compare_callback(
    root: Path, compiler: str, frontend: str, new: tuple[str, str]
) -> dict[str, object]:
    def provider(signature: tuple[str, str], *, control: bool = False) -> Source:
        argument, result = (_TYPES[key] for key in signature)
        action = "(int)p->callbacks[p->count-1](17, 33.0, 29UL)"
        body = (
            f"volatile int value = {action}; return value;"
            if control
            else f"return {action};"
        )
        return Source(
            _shape("Packet", argument, result)
            + "\nint receive(const struct Packet *);\n",
            '#include "api.h"\n#include <stddef.h>\n'
            '_Static_assert(sizeof(struct Packet) == 8 && offsetof(struct Packet, callbacks) == 8, "prefix");\n'
            f"int receive(const struct Packet *p) {{ {body} }}\n",
        )

    if new == _BASELINE or new not in _SIGNATURES:
        raise ValueError(f"expected an incompatible callback signature, got {new}")
    client = (
        "#include <stdlib.h>\nunsigned long observed[4];\n"
        "extern __typeof__(*((struct Packet *)0)->callbacks[0]) flex_callback, flex_miss;\n"
        f"__asm__({json.dumps(_ELF_ASM)});\n"
        "int main(void) { struct Packet *p = malloc(sizeof(*p) + 2 * sizeof(p->callbacks[0])); "
        "if (!p) return 90; p->count = 2; p->callbacks[0] = flex_miss; "
        "p->callbacks[1] = flex_callback; int result = receive(p); free(p); return result; }\n"
    )
    replacement_result = 31 if new[1] == "s" else 29
    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider(_BASELINE),
        provider(new),
        provider(_BASELINE, control=True),
        client,
        [17, replacement_result, 17],
        expected_recompiled=replacement_result,
    )
    types = {**_TYPES}
    if frontend == "castxml":
        types["i"] = "long unsigned int"

    def spelling(s: tuple[str, str]) -> str:
        a, r = s
        return f"{types[r]} (*[])({types[a]}, double, {types['i']})"

    expected = {
        ("FLEXIBLE_ARRAY_MEMBER_CHANGED", None, spelling(_BASELINE), spelling(new)),
        ("TYPE_FIELD_TYPE_CHANGED", "callbacks", spelling(_BASELINE), spelling(new)),
    }
    evidence = {
        (f.kind, f.field_name, f.old_value, f.new_value)
        for f in changed.findings
        if f.symbol == "Packet" and "receive" in f.affected_symbols
    }
    if evidence != expected:
        raise ValueError(f"unexpected flexible callback evidence: {changed}")
    return {
        **receipt,
        "argument_carrier_changed": new[0] != "i",
        "result_carrier_changed": new[1] != "i",
    }
