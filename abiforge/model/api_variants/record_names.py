# SPDX-License-Identifier: Apache-2.0
"""Name lookup edits with the same representation in both releases."""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.api_variants.core import Instance, Pair
from abiforge.model.api_variants.records import A, B, Body, Field, fields, record_pair
from abiforge.model.api_variants.shapes import lines, operand
from abiforge.model.api_variants.types import VType


def _renamed(inst: Instance, t: VType, *, exported: bool = False) -> Pair:
    """The client names the pointee in its own declaration and reads its field.

    In C a new 'struct VTarget' tag could silently declare an incomplete
    type. Use a typedef name so removal is observable even before the read.
    """
    # GCC can export the implicitly generated destructor of the static
    # target. Isolate the source edit from that separate dynamic symbol
    # removal, exercised by test_target_destructor_export.
    hide = t.category == "non-trivial class" and not exported
    attr = '__attribute__((visibility("hidden"))) ' if hide else ""
    target = f"typedef struct {attr}VTarget {{ " + t.declare("payload") + "; } VTarget;"
    pointer = VType(
        "target",
        "VTarget *{}",
        "&v_target",
        t.test("{}->payload"),
        header=lines(t.header, target),
        defs=lines(t.defs, "static VTarget v_target = {" + t.value + "};"),
        category="pointer",
        size=8,
        align=8,
    )
    body = fields(A, Field("m", pointer), B)
    original = record_pair(inst, body, body)
    return replace(
        original,
        header=(original.header[0], original.header[1].replace("VTarget", "VSubject")),
        source=(original.source[0], original.source[1].replace("VTarget", "VSubject")),
        client_decl=t.defs,
    )


def _access(inst: Instance, t: VType) -> Pair:
    """A public constructor initializes m in either release. Only the old
    client reads m directly. The library uses the same const accessor twice.
    """
    init = t.value if t.value.startswith("{") else "(" + t.value + ")"
    path = inst.scope.inner + "VRec::"
    prefix = ""
    if inst.context == "class_template":
        prefix = "template <class X> "
        path = path.replace("<int>", "<X>")
    ctor = f"{prefix}{path}VRec() : m{init} {{}}"
    # Value-initialize the whole record. The out-of-line definition can
    # refer to TU-local objects, including those bound to reference members.
    member = replace(t, value="", defs="")

    def record(access: str) -> Body:
        return Body(
            (Field("m", member, before=access + ": "),),
            more=" public: VRec(); auto value() const -> decltype((m)) { return m; }",
        )

    original = record_pair(inst, record("public"), record("private"))
    source = original.source[0].replace("->m", "->value()").replace(".m", ".value()")
    library = f"{t.defs}\n{ctor}\n{source}"
    return replace(original, source=(library, library), client_decl=t.defs)


def pair(inst: Instance) -> Pair:
    t = operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias")
    if inst.edit == "pointee_rename":
        return _renamed(inst, t)
    if inst.edit == "member_access_change" and not inst.is_c:
        return _access(inst, t)
    raise ValueError(inst.key)
