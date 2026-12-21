# SPDX-License-Identifier: Apache-2.0
"""Old C clients whose source contract is narrower than a direct call.

An implicit scalar conversion at a call site can hide a change of type.
Registering the same function as a callback requires a compatible prototype.
Taking the address of a public object or member has a similar constraint.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceClient:
    frozen: str
    adapted: str
    reason: str
    diagnostic: str = "incompatible-pointer-types"


CLIENTS = {
    "func_param_type_change": SourceClient(
        "int (*callback)(int, int) = add_ints;",
        "int (*callback)(long long, int) = add_ints;",
        "A callback table requires an int first argument.",
    ),
    "func_return_type_change": SourceClient(
        "int (*callback)(void) = get_count;",
        "long long (*callback)(void) = get_count;",
        "The result of the registered counter must be int.",
    ),
    "typedef_retarget": SourceClient(
        "int (*callback)(int) = handle_of;",
        "long long (*callback)(int) = handle_of;",
        "A client at the int boundary retains the previous handle representation.",
    ),
    "func_became_variadic": SourceClient(
        "int (*callback)(int) = vsum;",
        "int (*callback)(int, ...) = vsum;",
        "A variadic function cannot replace a fixed-arity callback.",
    ),
    "tls_object_grew": SourceClient(
        "int *slot(void) { return &t_slot; }",
        "long long *slot(void) { return &t_slot; }",
        "A per-thread slot accessor retains the old pointee type.",
    ),
    "union_member_retyped": SourceClient(
        "float *view(union num *u) { return &u->f; }",
        "double *view(union num *u) { return &u->f; }",
        "The floating-point member no longer supplies a float pointer.",
    ),
    "union_member_removed": SourceClient(
        "float load(union num *u) { return u->f; }",
        "int load(union num *u) { return u->i; }",
        "Reading the withdrawn floating-point member fails to compile.",
        "has no member named 'f'",
    ),
}

# The client passes initialized, aligned bytes at a foreign ABI boundary.
# No C caller accesses an object through an incompatible struct type. Both
# providers have a 12-byte record, with b in the second word and c at byte 8.
# argc selects one of three inputs. The signed four-bit b now reads 1, -8
# and 7 respectively, where a full-width b originally read 17, 8 and 7.
BITFIELD_CLIENT = """
.data
.p2align 2
records:
    .long 0, 17, 10
    .long 0,  8, 10
    .long 0,  7, 10
.text
.globl main
.type main,@function
main:
    sub $1, %edi
    cmp $2, %edi
    ja .Linvalid
    imul $12, %edi, %edi
    lea records(%rip), %rax
    add %rax, %rdi
    jmp flags_b@PLT
.Linvalid:
    mov $99, %eax
    ret
.size main, .-main
.section .note.GNU-stack,"",@progbits
"""
