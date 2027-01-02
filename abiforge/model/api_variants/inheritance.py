# SPDX-License-Identifier: Apache-2.0
"""An old client reads a live int at a base-dependent displacement.

The leading base carries the operand. Its trailing four words and the derived
class's trailing four words cover every displacement caused by a vptr, even
when the operand needs 16-byte alignment. The consumer never follows a vptr
from an object that may no longer have one.
"""

from __future__ import annotations

from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.shapes import operand

_LEFT = ", VLeft"
_VIRTUAL = ", virtual VLeft"
_BASES = {
    "base_add_nonvirtual": ("", _LEFT),
    "base_add_virtual": ("", _VIRTUAL),
    "base_remove": (_LEFT, ""),
    "base_reorder": (_LEFT + ", VRight", ", VRight" + _LEFT),
    "base_became_virtual": (_LEFT, _VIRTUAL),
    "base_became_nonvirtual": (_VIRTUAL, _LEFT),
    "base_layout_changed": (_LEFT, _LEFT),
}


def pair(inst: Instance) -> Pair:
    t = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    name = inst.scope.path + "VDerived"
    result = f"{name} const *v_get()"
    verify = f"int v_check({name} const *p)"
    # The C linkage cases actually export the free functions by their C names.
    api = f"{result};\n{verify};"
    if inst.context == "extern_c":
        api = inst.scope.wrap(api)

    def header(bases: str, grew: bool) -> str:
        payload = (
            f"struct VPayload {{ {t.declare('value')}; int pad[4]; VPayload(); }};"
        )
        extra = " int extra = 43;" if grew else ""
        derived = (
            f"struct VDerived : VPayload{bases} {{ "
            "int mark = 53; int tail[4] = {61, 62, 63, 64}; };"
        )
        return "\n".join(
            [
                includes(t.header, inst.std),
                payload,
                f"struct VLeft {{ int left = 41;{extra} }};",
                "struct VRight { int right = 47; };",
                inst.scope.wrap(derived),
                api,
            ]
        )

    old, new = _BASES[inst.edit]
    init = t.value if t.value.startswith("{") else f"({t.value})"
    source = (
        f"{t.defs}\n"
        f"VPayload::VPayload() : value{init}, pad{{31, 32, 33, 34}} {{}}\n"
        f"{result} {{ static {name} obj; return &obj; }}\n"
        f"{verify} {{ return {t.test('p->value')}; }}"
    )
    # A base conversion is also a source-level obligation in the removal case.
    read = (
        "VLeft const *b = p; r += (b->left == 41);"
        if inst.edit in ("base_reorder", "base_remove")
        else "r += (p->mark == 53);"
    )
    return Pair(
        (header(old, False), header(new, inst.edit == "base_layout_changed")),
        (source, source),
        f"{name} const *p = v_get(); r += 2 * v_check(p); {read}",
    )
