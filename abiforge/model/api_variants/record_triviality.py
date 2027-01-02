# SPDX-License-Identifier: Apache-2.0
"""Add an empty user-provided destructor without changing any field.

A non-trivial member already makes its enclosing record indirect for calls.
That operand is a control for a change to the declaration with no new
indirection. The int is a live observation even for a null pointer literal.
"""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.api_variants.core import Instance, Pair
from abiforge.model.api_variants.records import A, Field, fields, record_pair
from abiforge.model.api_variants.shapes import operand


def pair(inst: Instance) -> Pair:
    t = operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias")
    old = fields(A, Field("m", t))
    if t.bind == "&&":
        # [class.copy.ctor]: an rvalue reference deletes copying, and the
        # declared destructor suppresses the implicit move. Keep a defaulted
        # move on BOTH sides so the derived class can initialize its base.
        # The referent is the library's static v_cell, never a temporary.
        old = replace(
            old,
            more=(
                " VRec(int n, int &&x) : a(n), m(static_cast<int &&>(x)) {}"
                " VRec(VRec &&) = default;"
            ),
        )
    # With a stack argument the old caller may leave a valid pointer in
    # %rdi. Distinct following integers reveal the one-register shift even
    # then: the callee reads the caller's second integer as its first.
    new = replace(old, more=old.more + " ~VRec() {}")
    return record_pair(inst, old, new, guarded=True)
