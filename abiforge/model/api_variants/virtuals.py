# SPDX-License-Identifier: Apache-2.0
"""One primary table. The object crosses the DSO boundary in either direction.

The client owns the table for an append. Its own virtual occupies exactly
the slot the new library will call, with the same lowered signature and a
distinct result. This avoids relying on a read beyond the end of a table.
"""

from __future__ import annotations

from abiforge.model.api_variants.callables import Param, object_type, sent
from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.shapes import lines, operand
from abiforge.model.api_variants.types import VType, valued_as

_TABLES = {
    "vfunc_appended": (("read",), ("read", "extra")),
    "pure_vfunc_added": (("read",), ("read", "extra")),
    "vfunc_inserted": (("read",), ("extra", "read")),
    "vfunc_removed": (("read", "extra"), ("extra",)),
    "vfunc_reordered": (("read", "extra"), ("extra", "read")),
    "vfunc_signature_changed": (("read",), ("read",)),
}


def pair(inst: Instance) -> Pair:
    a = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    retype = inst.edit == "vfunc_signature_changed"
    b = (
        operand(
            valued_as(inst.new_operand, inst.operand),
            inst.position,
            inst.spelling,
            inst.std,
            "VOther_",
        )
        if retype
        else a
    )
    support = includes(lines(a.header, b.header), inst.std)
    append = inst.edit in ("vfunc_appended", "pure_vfunc_added")
    template = inst.context == "class_template"
    cls = object_type(inst)
    name = "VApiOf" if template else "VApi"
    path = "VApiOf<X>" if template else cls
    prefix = "template <class X> " if template else ""
    linkage = 'extern "C" ' if inst.context == "extern_c" else ""
    made, args = sent((Param("a", a),))

    def signature(owner: str, method: str, t: VType) -> str:
        call = f"{owner}{method}({t.declare('a')})"
        return (
            f"auto {call} -> int"
            if inst.spelling == "trailing_result"
            else f"int {call}"
        )

    def release(table: tuple[str, ...], t: VType) -> tuple[str, str]:
        declarations, definitions = [], [t.defs]
        for method in table:
            pure = inst.edit == "pure_vfunc_added" and method == "extra"
            suffix = " = 0" if pure else ""
            declarations.append(f"virtual {signature('', method, t)}{suffix};")
            if not pure:
                # Both sides verify receipt of the value. For a successful
                # append the newly called slot agrees with the old read().
                tag = 0 if append or method == "read" else 2
                definitions.append(
                    f"{prefix}{signature(path + '::', method, t)} "
                    f"{{ return {tag} + {t.test('a')}; }}"
                )
        record = f"{prefix}struct {name} {{ {' '.join(declarations)} }};"
        if template:
            record += f"\nextern template struct {cls};"
            definitions.append(f"template struct {cls};")
        else:
            record = inst.scope.wrap(record)
        if append:
            helper = f"{linkage}int v_run({cls} *p)"
            definitions.append(f"{helper} {{ {made} return p->{table[-1]}({args}); }}")
        else:
            helper = f"{linkage}{cls} *v_get()"
            definitions.append(f"{helper} {{ static {cls} obj; return &obj; }}")
        return f"{support}\n{record}\n{helper};", "\n".join(definitions)

    before, after = _TABLES[inst.edit]
    old, new = release(before, a), release(after, b)
    if append:
        client = (
            f"struct Mine : {cls} {{ virtual {signature('', 'tail', a)} "
            f"{{ return 4 + {a.test('a')}; }} }} obj; r += v_run(&obj);"
        )
    else:
        client = f"{made} using Base = {cls}; Base *p = v_get();"
        if retype:
            # A qualified call binds the old symbol before an incompatible
            # indirect call can consume unspecified registers.
            client += f" r += p->Base::read({args});"
        client += f" r += p->read({args});"
    return Pair((old[0], new[0]), (old[1], new[1]), client, a.defs)
