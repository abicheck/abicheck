# SPDX-License-Identifier: Apache-2.0
"""Frozen AMD64 calls and source clients for the five ADR-094 edits."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

# Public name -> old declaration, replacement, typed source use and body.
_EDITS = {
    "drop_last": (
        "int drop_last(int a, int b)",
        "int drop_last(int a)",
        "int (*p)(int,int) = drop_last;",
        "return a;",
    ),
    "drop_sse": (
        "int drop_sse(int a, double b, int c)",
        "int drop_sse(int a, int c)",
        "int (*p)(int,double,int) = drop_sse;",
        "return a + c;",
    ),
    "word_arg": (
        "long word_arg(long a)",
        "long word_arg(void *a)",
        "long (*p)(long) = word_arg;",
        "return (long)a;",
    ),
    "new_result": (
        "void new_result(int *p)",
        "int new_result(int *p)",
        "void (*p)(int*) = new_result;",
        "*p = 17;",
    ),
    "word_result": (
        "long word_result(long a)",
        "void *word_result(long a)",
        "long (*p)(long) = word_result;",
        "return a;",
    ),
}
SIGNATURE_FINDINGS = {
    (
        "func_return_changed"
        if name in {"word_result", "new_result"}
        else "func_params_changed",
        name,
    )
    for name in _EDITS
} | {
    ("param_pointer_level_changed", "word_arg"),
    ("return_pointer_level_changed", "word_result"),
}

# Old machine caller. No C call is made through an incompatible prototype.
_CALLS = """
.text
.globl observe
observe:
    subq $24, %rsp
    movl $17, %edi
    movl $3, %esi
    call drop_last@PLT
    cmpl $17, %eax
    jne .Lfailed
    movl $13, %edi
    pxor %xmm0, %xmm0
    movl $4, %esi
    call drop_sse@PLT
    cmpl $17, %eax
    jne .Lfailed
    movq %rsp, %rdi
    call word_arg@PLT
    cmpq %rsp, %rax
    jne .Lfailed
    movq %rsp, %rdi
    call word_result@PLT
    cmpq %rsp, %rax
    jne .Lfailed
    movl $0, (%rsp)
    movq %rsp, %rdi
    call new_result@PLT
    movl (%rsp), %eax
    jmp .Ldone
.Lfailed:
    movl $97, %eax
.Ldone:
    addq $24, %rsp
    ret
"""


def build_preserved(folder: Path, variant: str, cc: str) -> tuple[str, dict[str, str]]:
    header, definitions = [], []
    for name, (old, new, _, body) in _EDITS.items():
        decl = new if variant == "break" else old
        if variant == "control":
            decl = decl.replace("int ", "signed int ")
        if variant == "break" and name == "new_result":
            body += " return 29;"
        if variant == "break" and name == "word_result":
            body = "return (void*)a;"
        header.append(decl + ";")
        definitions.append(decl + " { " + body + " }")
    (folder / "api.h").write_text("\n".join(header) + "\n")
    (folder / "api.c").write_text('#include "api.h"\n' + "\n".join(definitions) + "\n")
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-Werror",
            "-O2",
            "-g0",
            "-s",
            "-shared",
            "-fPIC",
            "api.c",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    for name, (_, _, use, _) in _EDITS.items():
        result = subprocess.run(
            [cc, "-std=c11", "-Werror", "-fsyntax-only", "-x", "c", "-"],
            input='#include "api.h"\n' + use + "\n",
            text=True,
            cwd=folder,
            capture_output=True,
        )
        if variant == "break":
            if (
                not result.returncode
                or "incompatible function pointer" not in result.stderr
            ):
                raise ValueError(
                    f"{folder}: expected rejected declaration for {name}: {result.stderr}"
                )
        else:
            result.check_returncode()
    client = (
        "int observe(void);\n__asm__("
        + json.dumps(_CALLS)
        + ");\nint main(void) { return observe(); }"
    )
    return client, {
        "source_assignments": "rejected" if variant == "break" else "accepted"
    }


def verify_preserved(folder: Path, witness: dict[str, object]) -> dict[str, str]:
    """Verify the public verdict, individual finding gates and both independent witnesses."""
    if (
        witness.get("client_exit") != 17
        or witness.get("source_assignments") != "rejected"
    ):
        raise ValueError(f"{folder}: missing source or binary signature evidence")
    verdicts = {}
    for name in ("report.json", "report-live.json"):
        report = json.loads((folder / name).read_text())
        axes = report["call_axis_shadow"]
        if (
            len(axes) != len(_EDITS)
            or {a["symbol"] for a in axes} != set(_EDITS)
            or not all(
                a["abi"] == "sysv_amd64"
                and a["status"] == "preserved"
                and a["disagreement"] is None
                and a["existing_verdict"] == "API_BREAK"
                for a in axes
            )
            or report["verdict"] != "API_BREAK"
            or report["exit"]["code"] != 2
            or report["exit"]["compatibility_contribution"] != 2
            or {(row["kind"], row["symbol"]) for row in report["changes"]}
            != SIGNATURE_FINDINGS
            or not all(
                row["severity"] == "api_break" and row["gate_contribution"] == 2
                for row in report["changes"]
            )
        ):
            raise ValueError(f"{folder}: unexpected signature assessments {axes}")
        verdicts = {a["symbol"]: a["existing_verdict"] for a in axes}
    return verdicts
