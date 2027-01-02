# SPDX-License-Identifier: Apache-2.0
"""Out-of-line C++ conversion functions on a fixed, non-polymorphic class."""

from __future__ import annotations

from abiforge.model.api_variants.callables import object_type
from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.shapes import lines, operand
from abiforge.model.api_variants.types import VType, valued_as

_IDENTITY = "template <class T> struct VIdentity { typedef T type; };"


def _target(t: VType) -> str:
    """[class.conv.fct] permits ptr-operators but no parenthesized declarator.

    Preserve the spelled operand inside a type-id when a pointer to a
    function, a pointer to an array or an array reference needs parentheses.
    A supplied typedef or using declaration already names the whole type.
    """
    if t.decl.partition("{}")[2]:
        return f"VIdentity<{t.unit}>::type"
    return t.unit


def _release(inst: Instance, t: VType | None, explicit: bool) -> tuple[str, str]:
    templated = inst.context == "class_template"
    name = "VApiOf" if templated else "VApi"
    prefix = "template <class X> " if templated else ""
    path = "VApiOf<X>" if templated else object_type(inst)
    members = ["int seed;", "int raw() const;"]
    defs = [f"{prefix}int {path}::raw() const {{ return seed; }}"]
    if t is not None:
        signature = f"operator {_target(t)}() const"
        members.append(("explicit " if explicit else "") + signature + ";")
        defs.insert(0, t.defs)
        # In particular, do not bind a reference result to a temporary.
        body = (
            f"return {t.value};"
            if t.bind
            else f"static {t.declare('out')} = {t.value}; return out;"
        )
        defs.append(f"{prefix}{path}::{signature} {{ {body} }}")
    header = f"{prefix}struct {name} {{ {' '.join(members)} }};"
    if templated:
        header += "\nextern template struct VApiOf<int>;"
        defs.append("template struct VApiOf<int>;")
    else:
        header = inst.scope.wrap(header)
    return header, "\n".join(defs)


def pair(inst: Instance) -> Pair:
    """Only the conversion declaration changes. A retype keeps both type
    names available so the client can still ask for the old type.
    """
    a = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    b = a
    if inst.edit == "conversion_retyped":
        changed = valued_as(inst.new_operand, inst.operand)
        b = operand(changed, inst.position, inst.spelling, inst.std, "VOther_")
    support = includes(lines(a.header, b.header, _IDENTITY), inst.std)
    added = inst.edit == "conversion_added"
    removed = inst.edit == "conversion_removed"
    old = _release(inst, None if added else a, False)
    new = _release(
        inst, None if removed else b, inst.edit == "conversion_explicit_added"
    )
    client = f"const {object_type(inst)} obj{{5}}; r += obj.raw();"
    if not added:
        # Copy-initialization excludes explicit operators, including bool.
        client += f" {a.declare('got')} = obj; r += {a.test('got')};"
    return Pair(
        (f"{support}\n{old[0]}", f"{support}\n{new[0]}"),
        (old[1], new[1]),
        client,
        a.defs if not added else "",
    )
