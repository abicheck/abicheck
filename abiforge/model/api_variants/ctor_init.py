# SPDX-License-Identifier: Apache-2.0
"""Defaulting a constructor and adding a list constructor, with a typed item.

The operand is the data member of a VItem. This gives list-initialization
an object type even when the member is a reference or an array. In both edits
the client observes the initialized value, including through callbacks.
"""

from __future__ import annotations

from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.shapes import operand


def pair(inst: Instance) -> Pair:
    t = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    defaulting = inst.edit == "ctor_defaulted"
    if not defaulting and inst.edit != "initializer_list_ctor_added":
        raise ValueError(inst.edit)
    scope = inst.scope
    template = inst.context == "class_template"
    prefix = "template <class X> " if template else ""
    owner = "VInit<X>" if template else "VInit"
    path = "" if scope.reopen or template else scope.path
    client_type = "VInit<int>" if template else scope.path + "VInit"
    item = f"VItem{{{t.value}}}"
    common = includes(t.header, inst.std) + f"\nstruct VItem {{ {t.declare('m')}; }};"
    if defaulting:
        # The object's referents live in the library on both sides, also
        # when the member initializer is executed in the rebuilt client.
        common += "\nVItem v_input();"
        storage = "VItem held = v_input();"
        provider = f"VItem v_input() {{ return {item}; }}"
        client = f"{client_type} o; r += {t.test('o.held.m')};"
    else:
        common = "#include <initializer_list>\n" + common
        storage = "int seed;"
        provider = ""
        client = f"{client_type} o{{{item}, {item}}}; r += o.seed;"

    def side(new: bool) -> tuple[str, str]:
        declarations: list[str] = []
        definitions: list[str] = []

        def ctor(args: str, body: str) -> None:
            declarations.append(f"VInit({args});")
            definitions.append(f"{prefix}{path}{owner}::VInit({args}) {body}")
            if template:
                # Instantiate this out-of-line constructor only. Explicitly
                # instantiating the class would emit its inline members too.
                definitions.append(f"template VInit<int>::VInit({args});")

        if defaulting:
            if new:
                declarations.append("VInit() = default;")
            else:
                ctor("", "{}")
        else:
            ctor(
                "const VItem &a, const VItem &b",
                f": seed({t.test('a.m')} + {t.test('b.m')}) {{}}",
            )
            if new:
                ctor(
                    "std::initializer_list<VItem> values",
                    ": seed(4) { for (const VItem &v : values) "
                    f"seed += {t.test('v.m')}; }}",
                )
        text = f"{prefix}struct VInit {{ {storage} {' '.join(declarations)} }};"
        header = text if template else scope.wrap(text)
        # The support names (v_input and the operand's storage) are global.
        code = "\n".join(definitions)
        if scope.reopen:
            code = scope.wrap(code)
        return f"{common}\n{header}", f"{t.defs}\n{provider}\n{code}"

    old, new = side(False), side(True)
    return Pair((old[0], new[0]), (old[1], new[1]), client, t.defs)
